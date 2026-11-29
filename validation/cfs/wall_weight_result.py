"""Bind a fully recalculated supplemental native result to its frozen issue and exact added loads."""
import argparse
from pathlib import Path
import math

from wall_weight import G, TYPES, digest, dump, geometry, read
from steltic_openbim_india.geometry import cross, dot, frame, sub


def rows(records):
    output=[]
    for r in records or []:
        selected={k:r[k] for k in ('id','role','section','n_ply','type','DC','dc','ok','all_checks_ok','not_evaluated',
                    'value','limit','governing_check','governing_clause','governing_combo','strength_dc','strength_combo','limit_state') if k in r}
        output.append(selected)
    return output


def peak(rs):
    valid=[r for r in rs if isinstance(r.get('DC',r.get('dc')),(int,float))]
    if not valid:return None
    row=max(valid,key=lambda r:r.get('DC',r.get('dc')))
    return dict(id=row['id'],ratio=row.get('DC',row.get('dc')),check=row.get('governing_check') or row.get('limit_state'),
                combination=row.get('governing_combo') or row.get('strength_combo'))


def extract(pkg):
    lf=pkg['lateral_frame']; portal=pkg.get('portal')
    seismic=portal['seismic_summary'] if portal else lf['seismic_summary']
    if portal:
        weight=seismic['W_portal_total_kN'];shears={'transverse_per_frame_kN':seismic['VB_frame_kN'],'longitudinal_total_kN':seismic['VB_portal_total_kN']}
    else:
        weight=seismic['W_kN'];shears={'X_kN':seismic['VB_x_kN'],'Y_kN':seismic['VB_y_kN']}
    cats=dict(cfs_members=rows(pkg.get('cfs_members')),cfs_connections=rows(pkg.get('cfs_connections')),
              primary_members=rows(lf.get('members')),primary_connections=rows(lf.get('connections')))
    return dict(gate=pkg['design_status'],weight_kN=weight,base_shear=shears,drift_ratio_max=lf.get('drift_max'),
                weight_by_level_kN=seismic.get('W_by_floor_kN'),weight_components_kN=seismic.get('W_components_kN'),
                governing={k:peak(v) for k,v in cats.items()},groups=cats)


def check_clips(model,specs):
    ms={m['id']:m for m in model['members']};cache={}
    worst=0.; rows=[]
    for j in model['connections']:
        if j['type'] not in TYPES:continue
        typ=j['checks'][0];m=ms[j['members'][0]];a,b=m['start'],m['end'];u,v,w=frame(a,b,m.get('ref_direction'))
        end=math.dist(a,j['at'])>math.dist(b,j['at'])
        if end:w=tuple(-x for x in w)
        key=(typ,u,v,w)
        if key in cache:continue
        s=specs[typ];mkg,off=geometry(j);force=(0.,0.,-mkg*G)
        t=s['t'];b=s['y2']-s['y1'];xc=(s['x1']+s['x2'])/2;yc=(s['y1']+s['y2'])/2
        lever=[off[k]-xc*u[k]-yc*v[k] for k in range(3)]
        moment=cross(lever,force)
        fu,fv,fw=[abs(dot(force,ax)) for ax in (u,v,w)]
        mu,mv,mw=[abs(dot(moment,ax)) for ax in (u,v,w)]
        lw=b-12.;lt=max(0.,t-12.);throat=4.2
        area=2*throat*(lw+lt)
        iu=2*throat*(lw**3/12+lt*(b/2)**2);iv=2*throat*(lt**3/12+lw*(t/2)**2)
        # Linear addition of separate absolute normal, direct shear and
        # polar shear stress components upper-bounds the vector response.
        weld=1.5*((fw+math.hypot(fu,fv))/area+mu*b/(2*iu)+mv*t/(2*iv)+mw*math.hypot(t/2,b/2)/(iu+iv))/(410/(math.sqrt(3)*1.5))
        # A rectangular section has torsional section coefficient >=0.208
        # for long/short side >=1. Use 0.20 and the actual centroidal moment.
        torsion=mw/(.20*max(t,b)*min(t,b)**2)
        plate=1.5*((fw/(t*b)+mu/(t*b*b/6)+mv/(b*t*t/6))/(250/1.10)
                   +((fu+fv)/(t*b)+torsion)/(250/(math.sqrt(3)*1.10)))
        dcs=s['dcs'];base_p=dcs.get('biaxial_plate_flexure',dcs['plate_flexure']);base_w=dcs.get('biaxial_root_weld',dcs['root_weld_group'])
        checks=dict(plate_original=base_p,added_plate_ratio=plate,plate_combined=base_p+plate,
                    weld_original=base_w,added_weld_ratio=weld,weld_combined=base_w+weld)
        row=dict(detail=typ,example_joint=j['id'],assembly_kg=mkg,resultant_N=list(force),moment_about_clip_root_Nmm=moment,**checks)
        rows.append(row);cache[key]=True;worst=max(worst,base_p+plate,base_w+weld)
    return dict(passed=worst<=1,max_ratio=worst,max_force_N=max((G*r['assembly_kg'] for r in rows),default=0),
                max_root_moment_Nmm=max((math.hypot(*r['moment_about_clip_root_Nmm']) for r in rows),default=0),types=rows)


def collect(issued,job,supplement,target):
    q=read(target/'wall-weight-loads.json.gz')
    original=read(job/'design/calc_package_cfs.json');native=read(supplement/'design/calc_package_cfs.json')
    if digest(supplement/'supplemental-input.json')!=q['supplemental_input_sha256']:raise ValueError('Supplemental input changed after loading')
    # Explicitly prove the workpoints, sections, floor build-ups, site, wind,
    # gravity factors and other native inputs are identical outside this delta.
    expected=read(job/'independent-input.json')
    requested=q['application']
    expected['loads']['clad']+=requested['clad_increment_kNm2']
    if 'nodal_dead_loads' in requested:
        hr=expected['lateral_frame'].setdefault('hr_cfg_extra',{})
        hr['nodal_dead_loads']=[*hr.get('nodal_dead_loads',[]),*requested['nodal_dead_loads']]
    if read(supplement/'supplemental-input.json')!=expected:raise ValueError('Unspecified native input change in supplementary run')
    baseline=extract(original);current=extract(native)
    diffs={}
    for group in ('cfs_members','primary_members'):
        def schedule(data):return {r['id']:(r.get('section'),r.get('n_ply',1)) for r in data['groups'][group]}
        x,y=schedule(baseline),schedule(current)
        diffs[group]=[dict(id=k,issued=x.get(k),sensitivity=y.get(k)) for k in sorted(set(x)|set(y)) if x.get(k)!=y.get(k)]
    specs={}
    for file in ('wall-guides.json','girt-clips.json'):specs.update(read(issued/file).get('types',{}))
    local=check_clips(read(issued/'handoff.json.gz'),specs)
    gain=current['weight_kN']-baseline['weight_kN'];gross=q['actual_gross_weight_kN']
    perlevel=[]
    if current['weight_by_level_kN'] is not None:
        for k,(a,b) in enumerate(zip(baseline['weight_by_level_kN'],current['weight_by_level_kN']),1):
            added=q['upper_level_gross_kN'].get(str(k),0.)
            perlevel.append(dict(level=k,baseline_kN=a,supplemental_kN=b,increment_kN=b-a,actual_gross_kN=added,covered=b-a+.002>=added))
    unapplied=[r for r in q['receivers'] if r['id'] in set(q['unverified_local_span_hosts'])]
    spans=read(target/'wall-weight-span-checks.json.gz')
    if (spans['applied_load_file_sha256']!=digest(target/'wall-weight-loads.json.gz') or
            set(q['unverified_local_span_hosts'])!={r['host'] for r in spans['checks']}):
        raise ValueError('Interior-span native check differs from the frozen set of receivers')
    native_ok=current['gate']['status']=='complete' and current['gate']['n_reasons']==0
    local_action=('Verify the actual receiving flange or web, restraint, bearing, installed pin hardware and site weld procedure. '
                  f"The largest added weight at one clip is {local['max_force_N']:.3f} N and the largest incremental moment at its root is {local['max_root_moment_Nmm']:.1f} N·mm.")
    if original.get('portal'):
        portal_ecc=max((r.get('max_local_eccentric_moment_Nmm',0) for r in q['receivers']),default=0)
        local_action+=f" The two-dimensional portal requires an out-of-plane receiver check. The absolute added gravity moment about a single column workline is bounded by {portal_ecc:.1f} N·mm."
    elif spans['receiving_beams']:
        local_action+=f" The {spans['receiving_beams']} interior receiver beams also passed separate native IS 800 span checks with maximum D/C {spans['maximum_ratio']:.3f}."
    summary=dict(case=q['case'],issued_handoff_sha256=q['issued_handoff_sha256'],
        applied_load_file_sha256=digest(target/'wall-weight-loads.json.gz'),supplemental_input_sha256=q['supplemental_input_sha256'],
        issued_native_package_sha256=digest(job/'design/calc_package_cfs.json'),
        supplemental_native_package_sha256=digest(supplement/'design/calc_package_cfs.json'),
        original_native_status=baseline['gate']['status'],supplemental_native_status=current['gate']['status'],
        supplemental_gate_reasons=current['gate']['reasons'],frozen_schedule_changes=diffs,steel_mass_kg=q['steel_mass_kg'],
        assigned_native_nodal_kN=q['nodal_total_kN'],gross_added_kN=gross,cladding_input_increment_kNm2=q['application']['clad_increment_kNm2'],
        original_seismic_weight_kN=baseline['weight_kN'],supplemental_seismic_weight_kN=current['weight_kN'],seismic_increment_kN=gain,
        whole_building_weight_covers_hardware=gain+.002>=gross,weight_by_level=perlevel,
        original_base_shear=baseline['base_shear'],supplemental_base_shear=current['base_shear'],
        drift_ratio_limits=dict(original=baseline['drift_ratio_max'],supplemental=current['drift_ratio_max'],project_limit=read(job/'independent-input.json')['drift_limit']),
        original_governing=baseline['governing'],supplemental_governing=current['governing'],
        additional_span_checks=dict(receivers=spans['receiving_beams'],maximum_ratio=spans['maximum_ratio'],passed=spans['passed'],
                                    source_sha256=digest(target/'wall-weight-span-checks.json.gz')),
        clip_root_gravity=local,local_span_receivers_outside_perimeter_load=[dict(id=r['id'],gross_kg=r['gross_kg'],
                  local_added_shear_bound_N=r['local_added_shear_bound_N'],
                  local_added_simple_span_moment_bound_Nmm=r['local_added_simple_span_moment_bound_Nmm']) for r in unapplied],
        local_external_action=local_action,
        passed_native_and_frozen_section_gates=native_ok and not any(diffs.values()) and local['passed'] and spans['passed'] and gain+.002>=gross and all(r['covered'] for r in perlevel))
    native_evidence=dict(case=q['case'],native_package_sha256=summary['supplemental_native_package_sha256'],
          groups=current['groups'],seismic_weight_components_kN=current['weight_components_kN'],gate=current['gate'])
    dump(target/'wall-weight-native.json.gz',native_evidence)
    summary['native_evidence_sha256']=digest(target/'wall-weight-native.json.gz')
    dump(target/'wall-weight-result.json',summary)
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('issued','job','supplement','target'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();result=collect(a.issued,a.job,a.supplement,a.target)
    print(result['case'],result['supplemental_native_status'],result['passed_native_and_frozen_section_gates'])
