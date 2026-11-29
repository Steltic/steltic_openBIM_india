"""Three-stage HR5 engineering comparison and issue note."""
import hashlib
import gzip
import json
from pathlib import Path

from solar_capacity import before_after,fields,read,reaction_changes,write_csv
from solar_retrofit import ORIGINAL,SECTION


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def native(job):
    cp=job/'design/calc_package.json'
    pkg=read(cp)
    source=['model.std','report.html','viewer_3d.html','design/calc_package.json','design/cfg_snapshot.json',
            'design/openbim_handoff.json','design/bom.csv','design/member_schedule.csv']
    if (job/'inputs/solar-secondary.json').is_file():source.append('inputs/solar-secondary.json')
    return dict(native_status=pkg['design_status']['status'],native_gates=pkg['gates'],
                native_member_max_dc=max(m['DC'] for m in pkg['members'] if m.get('DC') is not None),
                native_connection_max_dc=max(m['DC'] for m in pkg['connections'] if m.get('DC') is not None),
                sha256={name:digest(job/name) for name in source})


def occurrences(args,cfg,retrofit):
    historical=before_after(args.baseline,args.existing_pv,args.cfs,cfg)
    old_tags=read(args.existing_pv/'design/peb_element_inputs.json')
    tags=read(args.proposed/'design/peb_element_inputs.json')
    if old_tags.keys()!=tags.keys():raise ValueError('The retrofit must preserve the frozen primary analysis tags')
    for tag,row in tags.items():
        if any(row[k]!=old_tags[tag][k] for k in ('member','stations')):
            raise ValueError(f'Primary member geometry, material or restraints changed at e{tag}')
    elements={'e'+k:(v['dc'],v['governing_check']) for k,v in tags.items()}
    native_con={v['id']:(v.get('DC'),v.get('limit_state')) for v in read(args.proposed/'design/calc_package.json')['connections']}
    h=read(args.proposed/'design/openbim_handoff.json')
    old=read(args.existing_pv/'design/openbim_handoff.json')
    model={m['id']:m for m in h['members']}
    if set(model)!={m['id'] for m in old['members']}:raise ValueError('Unexpected physical member inventory change in HR5')
    checks={c['id']:c for c in h['checks']}
    rows=[]
    for row in historical:
        key=row['id']
        current_sec=row['section']
        ratio,governing=None,'Local component resistance requires separate confirmation.'
        if key in elements:ratio,governing=elements[key]
        elif key in native_con:ratio,governing=native_con[key]
        elif key=='Main-Z-WALL':
            ratio,governing=row['retrofit_dc'],row['retrofit_check']
        elif key in model:
            m=model[key]
            current_sec=m['profile']
            if m['role']=='purlin':
                if m['profile']!=SECTION:raise ValueError(f'{key} has unstrengthened profile')
                scope='clear' if 'Main-Z-CLEAR' in m['checks'] else 'covered'
                ratio,governing=retrofit[scope]['dc'],retrofit[scope]['governing']
            elif m['role']=='girt':
                ratio,governing=checks['Main-Z-WALL']['utilization'],'IS 801 wall girt'
            elif m['role']=='gable girt':
                ratio,governing=checks['Main-Z-GABLE']['utilization'],'IS 801 gable girt'
            elif m['role'] in ('rafter flange brace','column flange brace'):
                ratio,governing=native_con['conn-peb-flange-brace-'+m['role'].split()[0]]
            else:
                refs=m.get('source_elements') or ([m['source_element']] if m.get('source_element') else [])
                demands=[elements['e'+str(r['tag'])] for r in refs if elements['e'+str(r['tag'])][0] is not None]
                if demands:ratio,governing=max(demands,key=lambda a:a[0])
        action='Verify local component resistance and anchorage before installation.' if ratio is None else ''
        if key in model and model[key]['role']=='purlin':
            action='Replace both end attachments and the purlin. Check the fly-stay hold register before removal.'
        if key in model and model[key]['role']=='rafter flange brace':
            action='Check both stay attachments and the local purlin load path. Observe the solar-fly-stay-hold.csv installation holds.'
        rows.append(dict(id=key,category=row['category'],baseline_section=row['section'],as_built_pv_section=row['section'],
            retrofit_section=current_sec,baseline_dc=row['baseline_dc'],baseline_check=row['baseline_check'],
            as_built_pv_dc=row['retrofit_dc'],as_built_pv_check=row['retrofit_check'],retrofit_dc=ratio,retrofit_check=governing,
            action=action))
    for joint in h['connections']:
        if joint['type']=='purlin bearing':
            for member in joint['members'][1:]:
                rows.append(dict(id=joint['id']+'/'+member,category='purlin end attachment',baseline_section='existing bearing',
                     as_built_pv_section='existing bearing',retrofit_section='25 mm fin, 10 mm stiffener, two M16 class 4.6',
                     baseline_dc=None,baseline_check='Installed fixing requires survey.',as_built_pv_dc=None,
                     as_built_pv_check='Installed fixing requires survey.',retrofit_dc=retrofit['support_check_max_dc'],
                     retrofit_check=retrofit['support']['governing'],action='Install the scheduled connection.'))
    return rows


def reactions(args):
    frozen=reaction_changes(args.baseline,args.existing_pv)
    final=reaction_changes(args.baseline,args.proposed)
    existing={(r['case'],r['node']):r for r in frozen}
    out=[]
    for a in final:
        b=existing[a['case'],a['node']]
        row={k:a[k] for k in ('case','node','x_m','y_m')}
        for axis in ('Fx_kN','Fy_kN','Fz_kN','Mx_kNm','My_kNm','Mz_kNm'):
            row['baseline_'+axis]=a['baseline_'+axis]
            row['as_built_pv_'+axis]=b['PV_'+axis]
            row['retrofit_'+axis]=a['PV_'+axis]
            row['delta_retrofit_vs_baseline_'+axis]=a['delta_'+axis]
            row['delta_retrofit_vs_existing_pv_'+axis]=round(float(a['PV_'+axis])-float(b['PV_'+axis]),4)
        out.append(row)
    return out


def publish(args,cfg,bracket):
    calc=read(args.proposed/'design/solar-retrofit.json')
    rows=occurrences(args,cfg,calc)
    series=[r for r in rows if r['category']=='IS 801 purlin occurrence']
    failures=sum(r['as_built_pv_dc']>1 for r in series)
    new_failed=sum(isinstance(r['retrofit_dc'],(float,int)) and r['retrofit_dc']>1 for r in rows)
    if failures!=160 or len(series)!=180 or new_failed or calc['added_weight_dc']>1 or calc['support_check_max_dc']>1:
        raise ValueError(f'HR5 issue gate failed: {failures=}, {new_failed=}, pieces={len(series)}')
    calc.update(native(args.proposed))
    from solar_native import verify_outputs
    calc['native_schedule_verification']=verify_outputs(args.proposed,args.existing_pv,args.baseline)
    calc['native_schedule_verification'].update(added_detail_takeoff_kN=calc['added_weight_kN'],increment_applied_to_frame_kN=calc['applied_weight_kN'])
    if calc['native_status']!='complete' or not all(calc['native_gates'].values()):
        raise ValueError('The replacement primary-frame analysis has an open gate')
    calc['missing_field_inputs']=['Survey existing frame and packing, corrosion, rafter flange/web thickness and weldability.',
        'Certify GP350 coil properties, positive sheet fastener restraint and two lines of torsional bridging per bay.',
        'Hold work at the registered rafter fly stays until survey, toe hardware, restraint stiffness, force transfer into the receiving steel and temporary restraint have engineer-of-record release.',
        'PV supplier to check array-specific wind, clamps, rail reactions, roof-sheet fastening and watertightness.',
        'Engineer of record and foundation engineer to review support reactions, anchors, cast-in embedment and installation sequence.']
    as_built=dict(section=ORIGINAL,max_purlin_dc=max(r['as_built_pv_dc'] for r in series),
                  zero_pv_max_purlin_dc=max(r['baseline_dc'] for r in series),failing_purlins=failures,
                  last_passing_kNm2=bracket['last_passing_kNm2'],first_failing_kNm2=bracket['first_failing_kNm2'],
                  support_basis='The historical native sensitivity used 100 mm end bearing. Interior joints in the physical handoff share a 140 mm pack, giving 70 mm per end. The historic bracket alone cannot authorise use of the unstrengthened roof.',
                  native=native(args.existing_pv),baseline_native=native(args.baseline))
    from solar_retrofit import section_data
    import is801_members as cold
    _,old=section_data(args.cfs)
    for key,pv in (('no_pv',0),('with_pv',.15)):
        gravity=cfg['D_roof']+cfg['D_roof_collateral']+cfg['Lr']+pv
        reaction=(gravity*1.5+old['A']*7.85e-5)*7500/2
        as_built['as_modelled_70mm_'+key+'_dc']=cold.web_crippling_65(old,240,reaction,70)['dc']
    result=dict(**bracket,as_built=as_built,retrofit=calc,covered_area_m2=1687.5,covered_load_kNm2=.15,
                average_frame_load_kNm2=.1125,fields_mm=fields(),proposed_failure_count=new_failed,physical_member_count=658,
                unquantified_physical_roles=sorted({r['category'][9:] for r in rows if r['category'].startswith('physical ') and r['retrofit_dc'] is None}),
                assessment='Three stages: the frozen HR1 as built, the original steel with the full proposed PV load, and the replacement with the same PV array. Every purlin with any array tributary carries the full local PV load.')
    from solar_stay_review import held_release
    result['fly_stay_release']=held_release()
    (args.out/'solar-capacity.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    frozen_source=(args.existing_pv/'design/openbim_handoff.json').read_bytes()
    (args.out/'solar-as-built-handoff.json.gz').write_bytes(gzip.compress(frozen_source,mtime=0))
    write_csv(args.out/'solar-before-after.csv',rows)
    write_csv(args.out/'solar-reaction-changes.csv',reactions(args))
    from solar_installer import write_note
    write_note(args.out/'solar-installer-note.pdf',result)
    print(f"Existing purlin D/C {as_built['max_purlin_dc']:.4f}; replacement {calc['max_purlin_dc']:.4f}, {new_failed} failing numerical occurrences.")
