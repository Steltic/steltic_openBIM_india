"""Independent release checks on the three-stage Bengaluru PV replacement."""
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path

import pytest

CASE = Path(__file__).resolve().parents[1] / 'validation' / 'hr' / 'IN_Ex5'


def test_hr5_preserves_original_failure_and_binds_replacement_geometry():
    summary=json.loads((CASE/'solar-capacity.json').read_bytes())
    original=summary['as_built']
    new=summary['retrofit']
    archive=gzip.decompress((CASE/'solar-as-built-handoff.json.gz').read_bytes())
    assert hashlib.sha256(archive).hexdigest()==original['native']['sha256']['design/openbim_handoff.json']
    assert json.loads(archive)['project']['design_status']=='fail'
    assert original['failing_purlins']==160 and original['max_purlin_dc']>1
    assert original['as_modelled_70mm_with_pv_dc']>original['max_purlin_dc']
    assert original['last_passing_kNm2']==.11 and original['first_failing_kNm2']==.12
    assert new['native_status']=='complete' and all(new['native_gates'].values())
    assert new['failing_purlins']==0 and new['max_purlin_dc']<1 and new['support_check_max_dc']<1
    model=json.loads((CASE/'handoff.json').read_bytes())
    purlins=[m for m in model['members'] if m['role']=='purlin']
    joints=[j for j in model['connections'] if j['type']=='purlin bearing']
    assert len(purlins)==180 and len(joints)==198
    assert {m['profile'] for m in purlins}=={new['section']}
    assert {m['material'] for m in purlins}=={'IS277-GP350-Z275'}
    assert sum('Main-Z-CLEAR' in m['checks'] for m in purlins)==20
    assert sum(len(j['members'])-1 for j in joints)==360
    assert all(j['parameters']['bearing_width_mm']>40 for j in joints)
    assert sum(sum(p['kind']=='bolt' for p in j['parts']) for j in joints)==720
    attachment=json.loads((CASE/'bearing-proof.json').read_bytes())['pv_purlin_attachments']
    assert attachment['status']=='pass' and attachment['bolts_checked']==720 and attachment['host_openings_checked']==2160
    assert all(sum(v['kind']=='bore' and v['diameter_mm']==18 for v in m['member_voids'])>=4 for m in purlins)
    with (CASE/'solar-before-after.csv').open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    pieces=[v for v in rows if v['category']=='IS 801 purlin occurrence']
    assert len(pieces)==180 and sum(float(v['as_built_pv_dc'])>1 for v in pieces)==160
    assert all(float(v['retrofit_dc'])<=1 for v in pieces)
    assert len([v for v in rows if v['category']=='purlin end attachment'])==360


def test_hr5_applied_loads_and_independent_simple_span_solution():
    summary=json.loads((CASE/'solar-capacity.json').read_bytes())
    native=json.loads((CASE/'evidence.json').read_bytes())['units'][0]['loads_kN_per_m2']
    new=summary['retrofit']
    checked=new['covered']
    p=checked['section_properties']
    array=sum((x1-x0)*(y1-y0)/1e6 for x0,x1,y0,y1 in summary['fields_mm'])
    assert array==pytest.approx(1687.5)
    assert native['D_roof_pv']==pytest.approx(array*.15/2250)
    assert native['D_roof']-.16==pytest.approx(new['applied_increment_kPa'])
    assert new['added_weight_kN']<new['applied_weight_kN']==pytest.approx(new['applied_increment_kPa']*2250)
    assert new['max_piece_weight_increment_kN']<new['per_piece_allowance_kN']
    span=7500.
    w=(native['D_roof']+native['D_roof_collateral']+native['Lr']+.15+checked['positive_wind_in_gravity_kPa'])*1.5+p['mass_kg_m']*9.81/1000
    assert w*span/2000==pytest.approx(checked['gravity_reaction_kN'])
    assert w*span**2/(8e6*checked['gravity_moment_capacity_kNm'])==pytest.approx(checked['checks']['IS 801 gravity bending'])
    # Integrate the midpoint unit-load curvature for four rail reactions. This
    # is independent of the closed-form point-load deflection in the producer.
    count=10000
    dx=span/count
    rail=.15*1.5*span/4
    deflection=0.
    for i in range(count):
        x=(i+.5)*dx
        moment=w*span*x/2-(w-.15*1.5)*x*x/2-sum(rail*max(0,x-span*j/8) for j in (1,3,5,7))
        unit_moment=min(x,span-x)/2
        deflection+=moment*unit_moment*dx/(200000*p['Ix'])
    assert deflection==pytest.approx(checked['gravity_deflection_mm'],rel=1e-6)
    assert checked['gravity_deflection_mm']<span/150 and checked['uplift_deflection_mm']<span/150
    assert math.isclose(max(checked['checks'].values()),new['max_purlin_dc'])
    assets=new['native_schedule_verification']
    assert assets['status']=='pass' and assets['covered_bill_quantity']+assets['clear_bill_quantity']==180
    assert assets['actual_cut_length_mass_kg']==pytest.approx(180*7.5*p['mass_kg_m'],abs=.001)
    assert assets['incremental_load_checks']['replacement']['seismic_weight_delta_kN']==pytest.approx(78.75)
    assert assets['incremental_load_checks']['pv']['unrounded_resultant_kN']==pytest.approx(253.125)


def test_hr5_rejects_a_frozen_native_run_for_the_replacement(monkeypatch):
    monkeypatch.syspath_prepend(str(CASE.parent))
    from solar_retrofit import ADDED_PERMANENT_KPA,SECTION,require_native_retrofit
    applied={'D_roof':.195,'D_roof_pv':.1125,'D_roof_collateral':.15,'Lr':.75}
    selected={'section':SECTION,'added_permanent_kNm2':ADDED_PERMANENT_KPA}
    schedule=[dict(kind='roof purlin',section=SECTION,quantity=n,span_mm=7500.) for n in (20,160)]
    require_native_retrofit(applied,dict(applied,pv_purlin_retrofit=selected,peb_secondary=schedule))
    with pytest.raises(ValueError,match='additional permanent'):
        require_native_retrofit(applied,dict(applied,D_roof=.16))


def test_hr5_stay_register_binds_each_toe_force_and_the_issued_ifc():
    summary=json.loads((CASE/'solar-capacity.json').read_bytes())
    hold=summary['fly_stay_release']
    data=(CASE/hold['assessment']).read_bytes()
    register=(CASE/hold['register']).read_bytes()
    assert hashlib.sha256(data).hexdigest()==hold['assessment_sha256']
    assert hashlib.sha256(register).hexdigest()==hold['register_sha256']
    review=json.loads(data)
    proof=json.loads((CASE/'bearing-proof.json').read_bytes())
    original=gzip.decompress((CASE/'solar-as-built-handoff.json.gz').read_bytes())
    handoff=(CASE/'handoff.json').read_bytes()
    assert review['as_built']['handoff_sha256']==hashlib.sha256(original).hexdigest()
    assert review['replacement']['handoff_sha256']==hashlib.sha256(handoff).hexdigest()
    assert review['replacement']['ifc_sha256']==proof['ifc_sha256']==hold['replacement_ifc_sha256']
    assert review['native_calc_package_sha256']==summary['retrofit']['sha256']['design/calc_package.json']
    assert review['previous_pair_count']==review['replacement_pair_count']==554 and review['new_pair_count']==0
    assert review['physical_joints_attached_to_affected_stays']==0
    rows=list(csv.DictReader(register.decode('utf-8').splitlines()))
    assert len(rows)==review['increased_pairs']==review['affected_stays']==review['affected_purlins']==66
    assert len({r['rafter_stay_id'] for r in rows})==len({r['receiving_purlin_id'] for r in rows})==66
    model=json.loads(handoff)
    hold_id='Main-RAFTER-FLY-TOE-HOLD'
    named=[c for c in model['checks'] if c['id']==hold_id]
    assert len(named)==1 and named[0]['status']=='review' and 'utilization' not in named[0]
    assert 'Keep this rafter stay and its receiving purlin in place' in named[0]['description']
    assert model['assumptions'][0].startswith('HR5 INSTALLATION HOLD.')
    affected={r[k] for r in rows for k in ('rafter_stay_id','receiving_purlin_id')}
    assert {m['id'] for m in model['members'] if hold_id in m.get('checks',[])}==affected
    saved=review['independent_solid_comparison']['replacement']
    assert saved['installation_hold_check_id']==hold_id and saved['linked_stays']==saved['linked_purlins']==66
    for target in review['independent_solid_comparison'].values():
        assert target['pairs_remeasured']==66 and target['stay_connection_relationships']==target['stay_bores']==0
        assert target['maximum_difference_from_rounded_certificate_mm3']<=target['acceptance_tolerance_mm3']
    ms={r['id']:r for r in model['members']}
    for r in rows:
        a,b=ms[r['rafter_stay_id']]['start'],ms[r['rafter_stay_id']]['end']
        assert [float(r['purlin_toe_workpoint_'+k+'_mm']) for k in 'xyz']==b
        f=[float(r['toe_compression_F'+k+'_kN']) for k in 'xyz']
        length=math.dist(a,b)
        assert math.dist((0,0,0),f)==pytest.approx(float(r['stay_axial_kN']),abs=2e-6)
        assert abs(f[1])==pytest.approx(review['native_rafter_restraint']['point_force_kN'],abs=1e-6)
        for axis,component in enumerate(f):
            assert component==pytest.approx(float(r['stay_axial_kN'])*(b[axis]-a[axis])/length,abs=2e-6)
        p=ms[r['receiving_purlin_id']]['start']
        torque=((b[2]-p[2])*f[0]-(b[0]-p[0])*f[2])/1000
        assert torque==pytest.approx(float(r['toe_compression_My_about_purlin_workline_kNm']),abs=1e-6)
        assert float(r['replacement_overlap_mm3'])-float(r['previous_overlap_mm3'])==pytest.approx(float(r['increase_mm3']))
        assert r['status']=='INSTALLATION HOLD'
    assert max(float(r['increase_mm3']) for r in rows)==pytest.approx(748.408)
    options=review['original_envelope_options']
    grade=options['original_dimensions_with_GP350']
    assert grade['required_lip_mm']>grade['supplied_lip_mm'] and grade['gravity_bending_dc_without_added_dead_allowance']>1
    assert grade['checks']['IS 801 wind reversal bending']>1 and grade['checks']['IS 801 end web crippling at 70 mm']<1
    original_check=options['as_built_with_end_detail_only']['checks']
    assert original_check['IS 801 gravity bending']>1 and original_check['IS 801 end web crippling at 70 mm']>1
    assert max(options['issued_replacement']['checks'].values())==pytest.approx(summary['retrofit']['max_purlin_dc'])
