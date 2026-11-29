"""Native IS 800 local receiving-beam sensitivity for wall clips outside the perimeter UDL."""
from pathlib import Path
import argparse
import sys

from wall_weight import digest, dump, read


def check(engine,job,target):
    loads=read(target/'wall-weight-loads.json.gz')
    unfitted=set(loads['unverified_local_span_hosts'])
    results=[];ids=[]
    if unfitted:
        sys.path.insert(0,str(engine.resolve()/'steel_engine/hr_vendor'))
        import engine3d
        engine3d.activate_si_units()
        from design_pipeline import _member_input_record,member_checks_is800
        folder=job/'lateral'/(loads['case']+'_lateral')/'design'
        original=read(folder/'calc_package.json')
        combos=original['load_combinations']
        # Include vertical earthquake with permanent gravity. A factor of two
        # forms the minimum sensitivity, and the native factors can increase it.
        factor=max(2.,*(abs(c.get('fD') or 0)+abs(c.get('fEv') or 0) for c in combos))
        cfg=read(folder/'cfg_snapshot.json');forces=read(folder/'member_combo_forces.json')
        fields=forces['fields']
        for host in loads['receivers']:
            if host['id'] not in unfitted:continue
            tag=host['native_element'];e=forces['elements'][str(tag)]
            a,b=host['native_nodes'];P=host['gross_kg']*9.81;L=e['L_mm']
            member=_member_input_record(cfg,tag,e['kind'],e['section'],a,b,L,e['role'])
            # Budget P*L/4 each for local simple-span response and possible
            # end-fixity moments, and P each for local and end-fixity shears.
            dM=factor*P*L/2;dV=factor*2*P
            records=e['records']
            def solve(recs):
                x=member_checks_is800(cfg,dict(member=member,kind=e['kind'],records=recs))
                if x.get('dc') is None:raise ValueError(f'No native member result for {tag}: '+str(x.get('reason')))
                return dict(ratio=x['dc'],ok=x['ok'],combination=x.get('governing_combo'),check=x.get('governing_check'))
            base=solve(records)
            checked=[]
            for sign in (-1.,1.):
                perturbed={}
                for label,record in records.items():
                    row=dict(zip(fields,record))
                    # Envelope absolute major-axis moment in either bending
                    # sense, with uniform end moments to avoid gradient credit.
                    envelope=max(abs(row.get(key) or 0) for key in ('Mmaj','Mmaj_i','Mmaj_j','Mmaj_sag_max','Mmaj_span','Mmaj_free','Mmaj_hog_min'))+dM
                    for key in ('Mmaj','Mmaj_i','Mmaj_j','Mmaj_span','Mmaj_free'):
                        row[key]=sign*envelope
                    row['Mmaj_sag_max']=envelope if sign>0 else 0.
                    row['Mmaj_hog_min']=-envelope if sign<0 else 0.
                    for key in ('V','Vmaj'):row[key]=(abs(row.get(key) or 0)+dV)
                    perturbed[label]=[row.get(key) for key in fields]
                checked.append(solve(perturbed))
            worst=max(c['ratio'] for c in checked)
            results.append(dict(host=host['id'],native_element=tag,native_role=e['role'],section=e['section'],
                       native_combinations=len(records),gross_vertical_N=P,span_mm=L,gravity_factor=factor,
                       added_major_moment_Nmm=dM,added_shear_N=dV,baseline=base,negative_envelope=checked[0],
                       positive_envelope=checked[1],governing_ratio=worst,passed=all(c['ok'] for c in checked)))
        ids=[dict(file=f,sha256=digest(folder/f)) for f in ('cfg_snapshot.json','calc_package.json','member_combo_forces.json')]
    return dict(case=loads['case'],native_sources=ids,applied_load_file_sha256=digest(target/'wall-weight-loads.json.gz'),
                receiving_beams=len(results),passed=all(r['passed'] for r in results),
                maximum_ratio=max((r['governing_ratio'] for r in results),default=None),checks=results)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('engine','job','target'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();r=check(a.engine,a.job,a.target);dump(a.target/'wall-weight-span-checks.json.gz',r)
    print(r['case'],r['receiving_beams'],r['maximum_ratio'],r['passed'])
