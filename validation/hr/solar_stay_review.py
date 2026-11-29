"""Reconcile the two saved HR5 IFC certificates with the native rafter-restraint check.

Run after issuing the replacement IFC. Supply the original and replacement issue
directories or delivery ZIPs, the native HR5 job and the India CFS checkout.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from solar_retrofit import COVERED_PV_KPA, ORIGINAL, SECTION, STAY_HOLD_ID, STAY_INSTALLER_NOTE, held_stay_pairs, section_checks, section_data


REGISTER = 'solar-fly-stay-hold.csv'
REVIEW = 'solar-fly-stay-review.json'
DISPOSITION = 'Hold removal, alteration and installation at this stay and its receiving purlin pending an engineered toe and temporary restraint.'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def held_release():
    return dict(status='installation_hold', register=REGISTER, assessment=REVIEW, disposition=DISPOSITION)


def saved_issue(path,handoff):
    if path.is_dir():
        raw=(path/'certificate.json').read_bytes()
        model=(path/'model.ifc').read_bytes()
    else:
        with ZipFile(path) as package:
            raw=package.read('certificate.json')
            model=package.read('model.ifc')
    certificate=json.loads(raw)
    sources=dict(certificate_sha256=sha(raw),ifc_sha256=sha(model),handoff_sha256=sha(handoff))
    if (certificate['sha256']['model.ifc']!=sources['ifc_sha256'] or
        certificate['sha256']['handoff.json']!=sources['handoff_sha256']):
        raise ValueError(f'IFC or handoff differs from certificate in {path}')
    pairs=certificate['readback']['ifc']['member_intersections']['pairs']
    return sources,{tuple(sorted((a,b))):volume for a,b,volume in pairs},model


def measure_saved_toes(model_bytes,rows,volume_column):
    """Retessellate the selected occurrences at their world placements and intersect each pair directly."""
    import ifcopenshell
    import ifcopenshell.geom as geom
    import manifold3d
    import numpy as np

    stays={r['rafter_stay_id'] for r in rows}
    wanted=stays|{r['receiving_purlin_id'] for r in rows}
    model=ifcopenshell.file.from_string(model_bytes.decode('ascii'))
    release={}
    if volume_column=='replacement_overlap_mm3':
        from ifcopenshell.util.element import get_psets
        project=get_psets(model.by_type('IfcProject')[0])['Steltic_India_Source']
        checks=[c for c in json.loads(project['Checks']) if c['id']==STAY_HOLD_ID]
        if len(checks)!=1 or checks[0]['status']!='review' or checks[0]['description']!=STAY_INSTALLER_NOTE or 'utilization' in checks[0]:
            raise ValueError('The saved IFC is missing the specific field hold or has merged it with a capacity check.')
        if not any(s.startswith('HR5 INSTALLATION HOLD.') for s in json.loads(project['Assumptions'])):
            raise ValueError('The saved IFC omits the site hold from the general notes')
        linked=set()
        for rel in model.by_type('IfcRelDefinesByProperties'):
            pset=rel.RelatingPropertyDefinition
            if not pset.is_a('IfcPropertySet') or pset.Name!='Steltic_India_Source':continue
            check_ids=next((p.NominalValue.wrappedValue for p in pset.HasProperties if p.Name=='CheckIds'),None)
            if check_ids and STAY_HOLD_ID in json.loads(check_ids):
                linked.update(x.Tag for x in rel.RelatedObjects)
        if linked!=wanted:raise ValueError('The saved IFC hold is not linked to precisely the registered stays and purlins.')
        release=dict(installation_hold_check_id=STAY_HOLD_ID,linked_stays=len(stays),linked_purlins=len(wanted-stays))
    for connection in model.by_type('IfcRelConnectsElements'):
        if any(getattr(end,'Tag',None) in stays for end in (connection.RelatingElement,connection.RelatedElement)):
            raise ValueError('A saved stay has a physical joint. Reassess the receiver before issuing the hold.')
    settings=geom.settings()
    settings.set('use-world-coords',True)
    settings.set('weld-vertices',True)
    solids={}
    for product in model.by_type('IfcElement'):
        tag=getattr(product,'Tag',None)
        if tag not in wanted:continue
        if tag in stays and product.HasOpenings:
            raise ValueError(f'{tag} now contains a drilled stay hole. Reassess the reported detail.')
        shape=geom.create_shape(settings,product)
        vertices=np.asarray(shape.geometry.verts).reshape(-1,3)*1000
        faces=np.asarray(shape.geometry.faces,dtype=np.uint64).reshape(-1,3)
        mesh=manifold3d.Mesh64(vertices,faces)
        mesh.merge()
        solid=manifold3d.Manifold(mesh)
        if solid.status()!=manifold3d.Error.NoError or solid.volume()<=0:
            raise ValueError(f'Invalid saved stay or purlin body: {tag}')
        solids[tag]=solid
    if set(solids)!=wanted:raise ValueError('Saved IFC is missing an affected stay or purlin')
    errors=[]
    for row in rows:
        cut=solids[row['rafter_stay_id']] ^ solids[row['receiving_purlin_id']]
        volume=cut.volume()
        if cut.status()!=manifold3d.Error.NoError or not math.isfinite(volume):
            raise ValueError(f"Invalid saved toe intersection at {row['rafter_stay_id']}")
        error=abs(volume-row[volume_column])
        if error>.002:raise ValueError(f"Saved toe intersection differs from its certificate at {row['rafter_stay_id']}: {error} mm³")
        errors.append(error)
    return dict(pairs_remeasured=len(errors),stay_connection_relationships=0,stay_bores=0,**release,
                maximum_difference_from_rounded_certificate_mm3=round(max(errors),6),
                acceptance_tolerance_mm3=.002)


def properties_at_toe(stay,purlin,seat,force):
    root,toe=stay['start'],stay['end']
    direction=[b-a for a,b in zip(root,toe)]
    length=math.dist(root,toe)
    axial=force*length/abs(direction[1])
    vector=[axial*component/length for component in direction]
    # The model's purlin section workline is parallel to global Y.
    start,end=purlin['start'],purlin['end']
    if abs(end[0]-start[0])+abs(end[2]-start[2])>1.e-4 or end[1]<=start[1]:
        raise ValueError(f"New section axes needed for {purlin['id']}")
    offset_x=toe[0]-start[0]
    offset_z=toe[2]-start[2]
    torque=(offset_z*vector[0]-offset_x*vector[2])/1000
    row=dict(rafter_stay_id=stay['id'],receiving_purlin_id=purlin['id'],
             adjacent_rafter_at_seat=seat['members'][0],adjacent_purlin_end_seat=seat['id'],
             array_tributary='clear' if 'Main-Z-CLEAR' in purlin['checks'] else 'covered',
             stay_section=stay['profile'],receiving_section=purlin['profile'])
    for prefix,point in [('rafter_workpoint',root),('purlin_toe_workpoint',toe)]:
        for axis,v in zip('xyz',point):
            row[f'{prefix}_{axis}_mm']=v
    row.update(stay_axis_length_mm=round(length,3),toe_from_adjacent_end_mm=round(abs(toe[1]-seat['at'][1]),3),
               lateral_restraint_kN=round(force,6),stay_axial_kN=round(axial,6))
    for axis,v in zip('xyz',vector):
        row[f'toe_compression_F{axis}_kN']=round(v,6)
    row['toe_compression_My_about_purlin_workline_kNm']=round(torque,6)
    return row


def register_rows(old,final,model,original_model,force):
    members={m['id']:m for m in model['members']}
    previous={m['id']:m for m in original_model['members']}
    joints_by_member={}
    for joint in model['connections']:
        for member in joint['members']:
            joints_by_member.setdefault(member,[]).append(joint)
    rows=[]
    for (one,two),volume in sorted(final.items()):
        prior=old.get((one,two))
        if prior is None or volume-prior<=max(.5,prior*.001):
            continue
        stay,purlin=members[one],members[two]
        if (stay['role'],purlin['role'])!=('rafter flange brace','purlin') or purlin['id'] not in stay['basis'].split(';')[0]:
            raise ValueError(f'Increased overlap in a different joint family: {one}, {two}')
        if joints_by_member.get(one) or stay.get('member_voids'):
            raise ValueError(f'{one} has physical connection evidence. Reassess it before retaining the hold.')
        bearings=joints_by_member.get(two,[])
        if len(bearings)!=2 or any(j['type']!='purlin bearing' for j in bearings):
            raise ValueError(f'A new receiver or support exists on {two}. Reassess the local design.')
        if any(v.get('connection') not in {j['id'] for j in bearings} for v in purlin.get('member_voids',[])):
            raise ValueError(f'{two} contains extra member holes. Reassess the toe.')
        near=min(bearings,key=lambda j:abs(j['at'][1]-stay['start'][1]))
        if abs(near['at'][1]-stay['start'][1])>.01:
            raise ValueError(f'{one} has a different grid datum from the adjacent seat')
        row=properties_at_toe(stay,purlin,near,force)
        row.update(previous_overlap_mm3=prior,replacement_overlap_mm3=volume,increase_mm3=round(volume-prior,3),
                   original_to_final_toe_shift_mm=round(math.dist(previous[one]['end'],stay['end']),4),
                   status='INSTALLATION HOLD')
        rows.append(row)
    rows.sort(key=lambda r:tuple(int(x) for x in r['rafter_stay_id'].split('-')[3:]))
    return rows


def section_screen(cfs,cfg):
    _,original=section_data(cfs)
    import cfs_generic_sections as generic
    old=dict(original,Fy=240,label=ORIGINAL)
    candidate=generic.props('Z280X75X20X2.55-G350')
    as_built_cfg=dict(cfg,D_roof=cfg['D_roof']-cfg['pv_purlin_retrofit']['added_permanent_kNm2'])
    cases=[('as_built_with_end_detail_only',old,as_built_cfg),
           ('original_dimensions_with_GP350',candidate,cfg),
           ('issued_replacement',generic.props(SECTION),cfg)]
    options={}
    for ident,section,loads in cases:
        result=section_checks(cfs,loads,COVERED_PV_KPA,profile=section)
        options[ident]=dict(section=result['section'],base_metal_mm=section['t'],Fy_MPa=section['Fy'],
            roof_dead_kPa=loads['D_roof'],covered_PV_kPa=COVERED_PV_KPA,
            net_outward_wind_kPa=result['local_net_uplift_kPa'],end_bearing_mm=70,
            checks=result['checks'],gravity_deflection_mm=result['gravity_deflection_mm'],
            wind_deflection_mm=result['uplift_deflection_mm'],allowable_deflection_mm=result['allowable_deflection_mm'])
    light=section_checks(cfs,as_built_cfg,COVERED_PV_KPA,profile=candidate)
    options['original_dimensions_with_GP350'].update(required_lip_mm=candidate['is801_geometry'][-1]['value'],
        gravity_bending_dc_without_added_dead_allowance=light['checks']['IS 801 gravity bending'],
        supplied_lip_mm=candidate['c'],coil_availability='POSCO India lists GP350 Class 2 coil from the Gwangyang mill in 0.2 to 3.2 mm. The published coil range does not establish stock or tooling for this finished section.',
        mill_range_source='https://www.poscoipc.com/products/hot-dip-galvanized-steel-gi-crcg/',
        grade_basis='IS 801:1975 clauses 2.2, 5.2.2.1 and 6.2(c). The native IS 277 GP350 family uses the 36 kgf/mm² Table 2 row and checks the 20 mm lip as unstiffened. Material certification is required.')
    return options


def review(args):
    case=args.case_dir
    current=(case/'handoff.json').read_bytes()
    old=gzip.decompress((case/'solar-as-built-handoff.json.gz').read_bytes())
    prior,first,original_ifc=saved_issue(args.as_built_issue,old)
    final,last,replacement_ifc=saved_issue(args.replacement_issue,current)
    physical=json.loads((case/'bearing-proof.json').read_bytes())
    if (physical['ifc_sha256']!=final['ifc_sha256'] or physical['handoff_sha256']!=final['handoff_sha256'] or
        physical['status']!='pass' or physical['pv_purlin_attachments']['status']!='pass'):
        raise ValueError('Run verify_peb_bearings.py on the actual replacement IFC and save its passing bearing-proof.json')
    model=json.loads(current)
    native=(args.job/'design/calc_package.json').read_bytes()
    cfg_raw=(args.job/'design/cfg_snapshot.json').read_bytes()
    summary=json.loads((case/'solar-capacity.json').read_bytes())
    expected=summary['retrofit']['sha256']
    if (expected['design/calc_package.json']!=sha(native) or expected['design/cfg_snapshot.json']!=sha(cfg_raw) or
        expected['design/openbim_handoff.json']!=sha(current)):
        raise ValueError('The native restraint analysis and portable replacement have different source hashes')
    proof=next(c for c in json.loads(native)['connections'] if c['id']=='conn-peb-flange-brace-rafter')
    force=next(c['value'] for c in proof['checks'] if c['name'].startswith('restraint force per point'))/1000
    cfg=json.loads(cfg_raw)
    detail=cfg['flange_braces']['members']['default']
    rows=register_rows(first,last,model,json.loads(old),force)
    if {(row['rafter_stay_id'],row['receiving_purlin_id']) for row in rows}!=set(held_stay_pairs()):
        raise ValueError('The measured pairs differ from the declared physical installation hold. Reassess each changed toe.')
    added=set(last)-set(first)
    if added or not rows:
        raise ValueError('The joint inventory changed. Reassess and replace the saved joint disposition.')
    field_csv=io.StringIO(newline='')
    writer=csv.DictWriter(field_csv,fieldnames=rows[0],lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    register_bytes=field_csv.getvalue().encode('utf-8')
    scopes=section_screen(args.cfs,cfg)
    if scopes['original_dimensions_with_GP350']['checks']['IS 801 gravity bending']<=1:
        raise ValueError('The original-envelope grade now passes gravity bending. Reassess its design.')
    affected={r['rafter_stay_id'] for r in rows}
    worst=max(r['increase_mm3'] for r in rows)
    ranges={key:[min(r[key] for r in rows),max(r[key] for r in rows)] for key in
            ('increase_mm3','previous_overlap_mm3','replacement_overlap_mm3','toe_from_adjacent_end_mm','stay_axis_length_mm',
             'stay_axial_kN','toe_compression_Fz_kN','toe_compression_My_about_purlin_workline_kNm')}
    result=dict(case='IN_Ex5',**held_release(),as_built=prior,replacement=final,
        native_calc_package_sha256=sha(native),native_cfg_snapshot_sha256=sha(cfg_raw),
        previous_pair_count=len(first),replacement_pair_count=len(last),new_pair_count=len(added),
        increased_pairs=len(rows),affected_stays=len(affected),affected_purlins=len({r['receiving_purlin_id'] for r in rows}),
        total_rafter_stays=sum(m['role']=='rafter flange brace' for m in model['members']),
        physical_joints_attached_to_affected_stays=0,register_sha256=sha(register_bytes),
        independent_solid_comparison=dict(as_built=measure_saved_toes(original_ifc,rows,'previous_overlap_mm3'),
                                          replacement=measure_saved_toes(replacement_ifc,rows,'replacement_overlap_mm3')),
        replacement_end_readback=dict(record='bearing-proof.json',status=physical['status'],**physical['counts'],
            purlin_ends=physical['pv_purlin_attachments']['purlin_ends'],bolts=physical['pv_purlin_attachments']['bolts_checked'],
            host_openings=physical['pv_purlin_attachments']['host_openings_checked']),
        delta_threshold='Replacement overlap exceeds previous overlap by more than the larger of 0.5 mm³ or 0.1% of the previous volume.',
        ranges=ranges,worst_example=next(r for r in rows if r['increase_mm3']==worst),
        tied_worst_count=sum(r['increase_mm3']==worst for r in rows),
        native_rafter_restraint=dict(id=proof['id'],compression_flange_force_kN=proof['demand']['Ff_max_N']/1000,
            point_force_kN=force,point_stations_from_eave_mm=proof['inputs']['positions_mm'],angle_section=detail['section'],
            installation_length_limit_mm=detail['L_mm'],bolt_count=detail['n_bolts'],bolt=detail['bolt'],
            angle_design_compression_kN=next(c['limit'] for c in proof['checks'] if ' in compression' in c['name'])/1000,
            single_bolt_design_shear_or_bearing_kN=next(c['limit'] for c in proof['checks'] if 'shear / bearing' in c['name'])/1000),
        load_convention='The native IS 800 design restraint is parallel to global Y. Resolve its magnitude along the actual stay axis. Listed toe force is the compression thrust from rafter to purlin in global XYZ. Tension reverses these signs. My is the transfer moment about the modelled purlin longitudinal workline, calculated from the modelled toe eccentricity. Obtain signed load combinations and compatible service actions before combining with IS 801 checks.',
        toe_detail='The rafter angles end at nominal points inside the Z bottom flange. No joint, receiver plate, gauge, bolts, drilled holes or weld group at these stay toes is present in the frozen handoff. The native M20 check uses an 8 mm receiver with Fu 410 MPa, 22 mm holes, 40 mm edge and 65 mm pitch. The actual Z is 3.0 mm thick. The M16 end fins connect purlin ends to the rafters at a different station.',
        consequences='The numerical replacement purlin and end-bearing checks cover roof and PV actions. They do not verify the concentrated stay reaction, torsion, flange transfer or rafter stability with the restraint removed. The modelled intersection does not establish a load path. Retain the selected section, support both flanges during removal and obtain the erection engineer’s temporary-restraint design before disturbing an affected stay.',
        required_for_release=[
            'Survey both stay ends, angle orientation, true face planes, existing holes and bolt gauge, receiver and rafter flange thickness and grade, clearances, coating and site weldability. Record measurements against each register ID.',
            'Detail the connected leg, receiving plate or bracket, fit and grip, hole and bolt positions, edge distances, pitch, welds or fasteners and a load path from the receiver to the roof bracing or primary steel.',
            'Check both load signs in compatible combinations, angle compression and tension, net section and block shear, bolt shear, bearing and tension, pull-through, prying, local Z-flange and web bending, eccentric torsion, purlin biaxial bending/axial interaction and restraint stiffness.',
            'Verify transfer through adjacent purlin supports, bracing, diaphragm or independent receiver, and the rafter lower-flange unbraced length and restraint stiffness. Review the fastening, bridging and temporary erection sequence.',
            'Obtain engineer-of-record and supplier sign-off, model the approved physical parts and bores, reissue, and reopen the saved IFC to verify both load-bearing interfaces, clearance and the registered pair.'],
        original_envelope_options=scopes)
    json_bytes=lambda value:(json.dumps(value,indent=2,ensure_ascii=False)+'\n').encode('utf-8')
    review_bytes=json_bytes(result)
    summary['fly_stay_release']=dict(held_release(),increased_pairs=len(rows),affected_stays=len(affected),
        affected_purlins=result['affected_purlins'],maximum_increase_mm3=worst,
        previous_ifc_sha256=prior['ifc_sha256'],replacement_ifc_sha256=final['ifc_sha256'],
        assessment_sha256=sha(review_bytes),register_sha256=result['register_sha256'])
    from solar_installer import write_note
    with TemporaryDirectory(dir=case) as out:
        stage=Path(out)
        (stage/REGISTER).write_bytes(register_bytes)
        (stage/REVIEW).write_bytes(review_bytes)
        (stage/'solar-capacity.json').write_bytes(json_bytes(summary))
        write_note(stage/'solar-installer-note.pdf',summary,result)
        for name in (REGISTER,REVIEW,'solar-installer-note.pdf','solar-capacity.json'):
            (stage/name).replace(case/name)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('as-built-issue','replacement-issue','case-dir','job','cfs'):
        parser.add_argument('--'+name,required=True,type=Path)
    receipt=review(parser.parse_args())
    print(f"{receipt['increased_pairs']} brace-to-purlin pairs on installation hold")
