import copy
import gzip
import hashlib
import json
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.placement
import ifcopenshell.validate
import pytest

from steltic_openbim_india.composite import clearances, plate_clashes
from steltic_openbim_india.delivery import deliver
from steltic_openbim_india.model import load, validate, verify_source_files
from steltic_openbim_india.profiles import section_polygons


FIXTURE=Path(__file__).parent/"fixtures"/"metric_frame.json"


def fixture():
    return load(FIXTURE)[0]


def test_declared_roof_and_floor_decks_keep_supports_and_ifc_function(tmp_path):
    data = fixture()
    member = data["members"][0]["id"]
    plate = data["connections"][0]["parts"][0]["id"]
    template = data["panels"][0]
    for usage, support in (("roof", member), ("floor", plate)):
        data["panels"].append({**template, "id": usage, "role": usage + " deck",
                               "slab_usage": usage, "deck_span_direction": "Y", "bearing_members": [support]})
    source = tmp_path / "building.json"
    source.write_text(json.dumps(data), encoding="utf8")
    result = deliver(source, tmp_path / "issued")
    assert result["artifact_status"] == "pass", result["findings"]
    model = ifcopenshell.open(str(tmp_path / "issued/model.ifc"))
    slabs = {s.Tag: s for s in model.by_type("IfcSlab")}
    for usage, support in (("roof", member), ("floor", plate)):
        slab = slabs[usage]
        assert slab.PredefinedType == usage.upper()
        assert [r.RelatingElement.Tag for r in slab.ConnectedFrom] == [support]
        props = ifcopenshell.util.element.get_psets(slab)["Steltic_India_Source"]
        assert props["SpanDirection"] == "Y" and json.loads(props["BearingMembers"]) == [support]
    data["panels"][-1]["bearing_members"] = ["no-such-member"]
    with pytest.raises(ValueError, match="invalid bearing_members"):
        validate(data)


def test_photovoltaic_equipment_and_existing_roof_keep_phases_and_host_links(tmp_path):
    data = fixture()
    host = data["panels"][0]
    host["construction_status"] = "EXISTING"
    for tag, role, receiver in (("PV1", "PV module", None), ("Rail1", "PV mounting rail", "PV1"),
                                 ("Clamp1", "PV rib clamp", "Rail1")):
        equipment = {**host, "id": tag, "role": role, "construction_status": "PROPOSED"}
        if receiver:
            equipment["connected_panels"] = [receiver]
        data["panels"].append(equipment)
    source = tmp_path / "retrofit.json"
    source.write_text(json.dumps(data), encoding="utf8")
    result = deliver(source, tmp_path / "issued")
    assert result["artifact_status"] == "pass", result["findings"]
    model = ifcopenshell.open(str(tmp_path / "issued/model.ifc"))
    module, = model.by_type("IfcSolarDevice")
    assert (module.Tag, module.PredefinedType) == ("PV1", "SOLARPANEL")
    rail, clamp = sorted(model.by_type("IfcDiscreteAccessory"), key=lambda p: p.Tag, reverse=True)
    assert (rail.PredefinedType, clamp.PredefinedType) == ("USERDEFINED", "USERDEFINED")
    assert rail.ConnectedFrom[0].RelatingElement == module
    assert clamp.ConnectedFrom[0].RelatingElement == rail
    wall, = model.by_type("IfcWall")
    for obj, status in ((wall, "EXISTING"), (module, "PROPOSED"), (rail, "PROPOSED"), (clamp, "PROPOSED")):
        assert ifcopenshell.util.element.get_psets(obj)["Steltic_India_Source"]["ConstructionStatus"] == status
    data["panels"][-1]["connected_panels"] = ["Clamp1"]
    with pytest.raises(ValueError, match="cannot connect to itself"):
        validate(data)
    data["panels"][-1]["connected_panels"] = ["absent"]
    with pytest.raises(ValueError, match="invalid connected_panels"):
        validate(data)


def test_thermal_infill_is_a_covering_with_its_own_opening(tmp_path):
    data = fixture()
    panel = copy.deepcopy(data["panels"][0])
    panel.update(id="INS-1", role="Roof insulation infill", material="Wool", thickness_mm=50)
    data["materials"]["Wool"] = {"grade": "Mineral wool", "standard": "Synthetic fixture",
                                 "density_kg_m3": 40, "density_basis": "Design upper limit"}
    data["panels"].append(panel)
    source = tmp_path / "infill.json"
    source.write_text(json.dumps(data), encoding="utf8")
    folder = tmp_path / "delivery"
    status = deliver(source, folder)
    assert status["artifact_status"] == "pass", status["findings"]
    model = ifcopenshell.open(str(folder / "model.ifc"))
    covering, = model.by_type("IfcCovering")
    assert (covering.Tag, covering.PredefinedType) == ("INS-1", "INSULATION")
    assert covering.HasOpenings[0].RelatedOpeningElement.Tag == "INS-1/opening/1"
    assert covering.Representation.Representations[0].Items[0].Depth == 50
    assert ifcopenshell.util.element.get_material(covering).Name == "Wool"
    source_properties = ifcopenshell.util.element.get_psets(covering)["Steltic_India_Source"]
    assert source_properties["SourceDensityKgM3"] == 40
    assert source_properties["SourceDensityBasis"] == "Design upper limit"
    wall, = model.by_type("IfcWall")
    assert wall.Tag == "W1"


def test_locked_rebuild_hashes_the_actual_model(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
    from validate_examples import pipeline_fingerprint
    from verify_release import verify_rebuild

    fingerprint = pipeline_fingerprint()
    expected = hashlib.sha256(b"issued model").hexdigest()
    (tmp_path/"acceptance.json").write_text(json.dumps({
        "pipeline_sha256":fingerprint, "cases":[{"id":"test", "sha256":{"model.ifc":expected}}]
    }))
    (tmp_path/"certificate.json").write_text(json.dumps({"sha256":{"model.ifc":expected}}))
    manifest = tmp_path/"validation.json"
    manifest.write_text(json.dumps({
        "pipeline_sha256":fingerprint, "expected_cases":1, "cases":[{"id":"test", "delivery":"."}]
    }))
    (tmp_path/"model.ifc").write_bytes(b"changed model with an otherwise unchanged certificate")
    with pytest.raises(ValueError, match="rebuilt IFC bytes differ"):
        verify_rebuild(tmp_path, manifest, require_ifc_bytes=True)

    issued = tmp_path/"old-generator"
    old_package = issued/"src/steltic_openbim_india"
    old_package.mkdir(parents=True)
    (old_package/"handoff.schema.json").write_text("{}")
    acceptance = tmp_path/"acceptance.json"
    locked = json.loads(acceptance.read_text())
    locked["pipeline_sha256"] = pipeline_fingerprint(issued)
    acceptance.write_text(json.dumps(locked))
    with pytest.raises(ValueError, match="different openBIM implementation"):
        verify_rebuild(tmp_path, manifest, require_ifc_bytes=True)
    with pytest.raises(ValueError, match="byte-for-byte"):
        verify_rebuild(tmp_path, manifest, issued_source=issued)
    with pytest.raises(ValueError, match="rebuilt IFC bytes differ"):
        verify_rebuild(tmp_path, manifest, require_ifc_bytes=True, issued_source=issued)
    (old_package/"handoff.schema.json").write_text('{"changed":true}')
    with pytest.raises(ValueError, match="different openBIM implementation"):
        verify_rebuild(tmp_path, manifest, require_ifc_bytes=True, issued_source=issued)


def test_complete_penetration_groove_on_paper_and_in_step(tmp_path):
    import pymupdf
    from shapely.geometry import Polygon
    from steltic_openbim_india.audit import audit

    data=fixture()
    joint=data["connections"][0]
    weld=dict(kind="weld",weld_type="cjp",start=[0,-10,0],end=[0,-10,150],
              ref_direction=[1,0,0],material="E250",throat_mm=10)
    joint["parts"].extend([dict(weld,id="G1",width_mm=16),dict(weld,id="G2")])
    handoff=tmp_path/"groove.json"
    handoff.write_text(json.dumps(data),encoding="utf-8")
    folder=tmp_path/"issued"
    cert=deliver(handoff,folder)
    assert cert["artifact_status"]=="pass",cert["findings"]
    model=ifcopenshell.open(str(folder/"model.ifc"))
    welds={p.Tag:p for p in model.by_type("IfcFastener") if p.PredefinedType=="WELD"}
    def section(tag):
        return welds[tag].Representation.Representations[0].Items[0].SweptArea.OuterCurve
    def area(tag):
        return Polygon([p.Coordinates for p in section(tag).Points])
    assert area("G1").bounds==(-8,-5,8,5) and area("G1").area==160
    assert area("G2").bounds==(-5,-5,5,5) and area("G2").area==100
    assert area("WELD1").area==18
    with pymupdf.open(folder/"drawings.pdf") as doc:
        paper=" ".join(" ".join(p.get_text().split()) for p in doc)
    assert "CJP throat 10 x width 16 mm" in paper
    assert "CJP throat 10 x width 10 mm" in paper
    assert "leg 6 mm" in paper
    # Replace the saved body with a real fillet, preserving the declared source and IFC properties.
    welds["G1"].Representation.Representations[0].Items[0].SweptArea=(
        welds["WELD1"].Representation.Representations[0].Items[0].SweptArea)
    model.write(str(folder/"model.ifc"))
    result=audit(handoff,folder)
    assert result["artifact_status"]=="fail" and "CJP effective groove section" in result["finding_counts"]
    for bad in (dict(throat_mm=0),dict(width_mm=-1),dict(leg_mm=5),dict(weld_type="unknown")):
        invalid=copy.deepcopy(data)
        invalid["connections"][0]["parts"][-1].update(bad)
        with pytest.raises(ValueError):
            validate(invalid)


def test_flange_stays_keep_their_bracing_class_in_ifc(tmp_path):
    data=fixture()
    first=dict(data["members"][0], id="COLUMN-STAY",role="column flange brace",start=[-150,0,100],end=[0,300,300])
    second=dict(first,id="RAFTER-STAY",role="rafter flange brace",start=[0,300,300],end=[450,300,200])
    data["members"].extend([first,second])
    path=tmp_path/"braced.json"
    path.write_text(json.dumps(data),encoding="utf-8")
    cert=deliver(path,tmp_path/"building")
    assert cert["artifact_status"]=="pass",cert["findings"]
    model=ifcopenshell.open(str(tmp_path/"building/model.ifc"))
    assert {"COLUMN-STAY","RAFTER-STAY"}<={r.Tag for r in model.by_type("IfcMember")}


def test_member_body_ends_bores_and_slots_are_cut_and_printed(tmp_path):
    data=fixture()
    member=next(r for r in data["members"] if r["id"]=="COL-2")
    member["end_cutbacks_mm"]=[35,50]
    member["member_voids"]=[
        dict(id="WEB-HOLE",kind="bore",start=[5990,0,250],end=[6010,0,250],diameter_mm=22),
        dict(id="WEB-SLOT",kind="slot",outline=[[5990,-9,3685],[5990,9,3685],[5990,9,3760],[5990,-9,3760]],thickness_mm=20)]
    source=tmp_path/"features.json"
    source.write_text(json.dumps(data),encoding="utf-8")
    delivered=deliver(source,tmp_path/"steel")
    assert delivered["artifact_status"]=="pass",delivered["findings"]
    assert delivered["readback"]["ifc"]["member_voids"]==2
    assert delivered["readback"]["ifc"]["cutback_members"]==1
    assert delivered["readback"]["pdf"]["sheet_types"]["machining"]==1
    member["member_voids"][0].update(start=[6090,0,250],end=[6110,0,250])
    source.write_text(json.dumps(data),encoding="utf-8")
    bad=deliver(source,tmp_path/"missed-web")
    assert bad["artifact_status"]=="fail"
    assert "specified cut removes actual parent steel" in bad["finding_counts"]


def test_metric_delivery_with_native_taper_and_opening(tmp_path):
    output=tmp_path/"delivery"
    result=deliver(FIXTURE,output)
    assert result["artifact_status"]=="pass",result["findings"]
    assert result["design_status"]=="review"
    m=ifcopenshell.open(str(output/"model.ifc"))
    log=ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(m,log,express_rules=True)
    assert log.statements==[]
    rs=m.by_type("IfcExtrudedAreaSolidTapered")
    assert len(rs)==1
    assert (rs[0].SweptArea.OverallDepth,rs[0].EndSweptArea.OverallDepth)==(450.,300.)
    assert len(m.by_type("IfcRelVoidsElement"))==2
    assert result["readback"]["ifc"]["bolt_plate_fit"]["clear_pairs"]==1
    assert len(m.by_type("IfcRelConnectsElements"))==3
    register=json.loads((output/"drawing_register.json").read_text(encoding="utf8"))
    assert register["design_status"]=="review"
    assert register["source_sha256"]==hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    assert len(register["sheets"])==len({s["number"] for s in register["sheets"]})
    with pytest.raises(ValueError,match="new or empty"):
        deliver(FIXTURE,output,candidate_only=True)


def test_invalid_handoffs_preserve_output(tmp_path):
    bad=fixture()
    bad["members"][0]["profile"]="unknown"
    f=tmp_path/"bad.json"
    f.write_text(json.dumps(bad),encoding="utf8")
    with pytest.raises(ValueError,match="unknown profile"):
        deliver(f,tmp_path/"delivery")
    assert not (tmp_path/"delivery").exists()
    bad=fixture()
    bad["members"][0]["ref_direction"]=[0,0,1]
    with pytest.raises(ValueError,match="parallel"):
        validate(bad)
    bad=fixture()
    bad["panels"][0]["openings"][0][0][1]=20
    with pytest.raises(ValueError,match="plane"):
        validate(bad)


def test_undrilled_anchor_fails_on_paper_and_in_reopened_ifc(tmp_path):
    data=fixture()
    data["connections"][0]["parts"][0].pop("openings")
    handoff=tmp_path/"undrilled.json"
    handoff.write_text(json.dumps(data),encoding="utf-8")
    folder=tmp_path/"drawing-set"
    cert=deliver(handoff,folder)
    assert cert["artifact_status"]=="pass" and cert["design_status"]=="fail"
    fit=cert["readback"]["ifc"]["bolt_plate_fit"]
    assert fit["interferences"][0]["plate"]=="P1" and fit["interferences"][0]["bolt"]=="A1"
    sheets=json.loads((folder/"drawing_register.json").read_bytes())["sheets"]
    assert any(s["kind"]=="bolt_fit" for s in sheets)


def test_saved_fillet_profiles_preserve_weld_preparation(tmp_path):
    from shapely.geometry import Polygon
    from steltic_openbim_india.audit_ifc import audit_ifc
    from steltic_openbim_india.delivery import coordination_inputs
    from steltic_openbim_india.ifc import write_ifc

    data=fixture()
    parts=data["connections"][0]["parts"]
    fillet=next(p for p in parts if p["id"]=="WELD1")
    parts.append(dict(fillet,id="WELD-SKEW",second_leg_x_mm=2.,second_leg_y_mm=5.))
    parts.append(dict(fillet,id="WELD-FITTED",section_outline_mm=[[0.,0.],[6.,0.],[0.1,5.9],[0.,5.8]]))
    validate(data)
    target=tmp_path/"fillets.ifc"
    write_ifc(data,"1"*64,target,*coordination_inputs(data))
    model=ifcopenshell.open(str(target))
    def outline(mark):
        element=next(e for e in model.by_type("IfcFastener") if e.Tag==mark)
        curve=element.Representation.Representations[0].Items[0].SweptArea.OuterCurve
        return Polygon([p.Coordinates for p in curve.Points])
    assert outline("WELD1").area==pytest.approx(18.)
    assert outline("WELD-SKEW").area==pytest.approx(15.)
    assert outline("WELD-FITTED").equals(Polygon(parts[-1]["section_outline_mm"]))
    findings=[]
    audit_ifc(data,target,"1"*64,lambda good,label,detail: None if good else findings.append((label,detail)))
    assert not any(label=="fillet weld size" for label,detail in findings)


def test_fingerprint_verification(tmp_path):
    (tmp_path/"report.html").write_bytes(b"native report")
    data={"source_evidence":{"files":{"report.html":hashlib.sha256(b"native report").hexdigest()}}}
    assert verify_source_files(data,tmp_path)==data["source_evidence"]["files"]
    (tmp_path/"report.html").write_bytes(b"changed report")
    with pytest.raises(ValueError,match="mismatch"):
        verify_source_files(data,tmp_path)
    data["source_evidence"]["files"]={"../escape.txt":"0"*64}
    with pytest.raises(ValueError,match="relative"):
        verify_source_files(data,tmp_path)
    compressed=tmp_path/"handoff.json.gz"
    compressed.write_bytes(gzip.compress(FIXTURE.read_bytes()))
    assert load(compressed)==load(FIXTURE)


def test_composite_placements_and_physical_clearance(tmp_path):
    data=fixture()
    data["units"]=[{"id":"A","name":"West","origin_mm":[-100,0,-100],"levels":["Ground","Eaves"]},
                   {"id":"B","name":"East","origin_mm":[500,0,200],"levels":["Ground","Eaves"]}]
    data["members"]=[dict(data["members"][0],unit="A",id="C1"),
                     dict(data["members"][0],unit="B",id="C2",start=[500,0,0],end=[500,0,3800])]
    plate={"kind":"plate","material":"E250","thickness_mm":20}
    data["connections"]=[]
    for unit,centre,col in (("A",0,"C1"),("B",500,"C2")):
        outline=[[centre-300,-100,-20],[centre+300,-100,-20],[centre+300,100,-20],[centre-300,100,-20]]
        data["connections"].append(dict(id="J"+unit,type="base",unit=unit,members=[col],at=[centre,0,0],
                                        parts=[dict(plate,id="P"+unit,outline=outline)]))
    data["panels"]=[]
    data["separation_joints"]=[dict(id="GAP",units=["A","B"],axis="x",declared_gap_mm=500,declared_basis="workline")]
    validate(data)
    clashes=plate_clashes(data)
    assert len(clashes)==1 and clashes[0]["overlap_volume_mm3"]==pytest.approx(100*200*20)
    gap=clearances(data,clashes)[0]
    assert gap["status"]=="fail" and gap["measured_gap_mm"]==pytest.approx(-100)
    path=tmp_path/"job.json"; path.write_text(json.dumps(data),encoding="utf8")
    output=tmp_path/"delivery"
    deliver(path,output,candidate_only=True)
    m=ifcopenshell.open(str(output/"model.ifc"))
    buildings={b.Name:b for b in m.by_type("IfcBuilding")}
    assert set(buildings)=={"A","B"}
    matrix=ifcopenshell.util.placement.get_local_placement
    for u in data["units"]:
        assert list(matrix(buildings[u["id"]].ObjectPlacement)[:3,3])==u["origin_mm"]
    for original in data["members"]:
        obj=next(c for c in m.by_type("IfcColumn") if c.Name==original["id"])
        assert list(matrix(obj.ObjectPlacement)[:3,3])==original["start"]
    register=json.loads((output/"drawing_register.json").read_text(encoding="utf8"))
    assert register["design_status"]=="fail"
    assert "plate_clashes" in {s["kind"] for s in register["sheets"]}
    joints=copy.deepcopy(data)
    joints["connections"][1]["parts"][0]["outline"]=[[x,y+250,z] for x,y,z in joints["connections"][1]["parts"][0]["outline"]]
    assert plate_clashes(joints)==[]
    assert clearances(joints)[0]["status"]=="review"


@pytest.mark.parametrize(("family","dims","width","depth"),[
    ("C",{"d":150,"b":60,"t":2,"lip":15,"r":3},60,150),
    ("C",{"d":150,"b":60,"t":2,"r":3},60,150),
    ("Z",{"d":150,"b":60,"t":2,"lip":15,"r":3},118,150),
    ("C",{"d":175,"b":75,"tw":7,"tf":11,"r":7,"slope_deg":5},75,175),
    ("RHS",{"d":220,"b":140,"tw":8,"tf":12},140,220),
])
def test_section_outside_dimensions(family,dims,width,depth):
    shape=section_polygons({"family":family,"dimensions_mm":dims})[0]
    x0,y0,x1,y1=shape.bounds
    assert (x1-x0,y1-y0)==pytest.approx((width,depth))


def test_annular_shop_weld_has_a_clear_bore_in_ifc_and_on_paper(tmp_path):
    from steltic_openbim_india.audit_ifc import audit_ifc
    from steltic_openbim_india.audit_details import ends
    from steltic_openbim_india.ifc import write_ifc
    from steltic_openbim_india.member_clashes import read_members
    import numpy as np

    data=fixture()
    ring=dict(id="RING",kind="weld",weld_type="annular_cjp",start=[500,0,100],end=[500,13,100],
              ref_direction=[1,0,0],material=data["members"][0]["material"],
              inner_diameter_mm=48.,outer_diameter_mm=56.,throat_mm=13.)
    data["connections"].append(dict(id="J-ring",type="Through-sleeve weld",at=ring["start"],
                                    members=[data["members"][0]["id"]],parts=[ring]))
    validate(data)
    sha="1"*64
    path=tmp_path/"ring.ifc"
    write_ifc(data,sha,path)
    saved=ifcopenshell.open(str(path))
    weld=next(x for x in saved.by_type("IfcFastener") if x.Tag=="RING")
    assert weld.PredefinedType=="WELD"
    steel,=read_members(saved,[weld])
    volume=96*np.sin(2*np.pi/96)*(56**2-48**2)/8*13
    assert steel.solid.volume()==pytest.approx(volume,rel=1e-7)
    contours=list(ends(ring))
    assert len(contours)==2
    vs=[np.linalg.norm(a[0]-ring["start"]) for a,b in contours]
    assert vs==pytest.approx([28.,24.])

    readback=[]
    audit_ifc(data,path,sha,lambda ok,check,subject: readback.append(bool(ok)) if subject=="RING" else None)
    assert len(readback)>1 and all(readback)
    area=weld.Representation.Representations[0].Items[0].SweptArea
    # Change the actual hole in the written profile while retaining its nominal dimensions.
    for point in {p.id():p for p in area.InnerCurves[0].Points}.values():
        point.Coordinates=tuple(float(v)*.8 for v in point.Coordinates)
    saved.write(str(path))
    failed=[]
    audit_ifc(data,path,sha,lambda ok,check,subject: failed.append(check) if not ok and subject=="RING" else None)
    assert "annular groove includes the clear central opening" in failed


def test_blind_counterbores_leave_the_specified_bearing_land(tmp_path):
    import math
    from steltic_openbim_india.audit_details import ends
    from steltic_openbim_india.audit_ifc import audit_ifc
    from steltic_openbim_india.geometry import counterbore_tools
    from steltic_openbim_india.ifc import write_ifc
    from steltic_openbim_india.member_clashes import read_members

    data=fixture()
    def ring(r):
        return [[500+r*math.cos(i*math.tau/96),r*math.sin(i*math.tau/96),100.] for i in range(96)]
    part=dict(id='MACHINED-SLEEVE',kind='plate',material=data['members'][0]['material'],
              outline=ring(40),openings=[ring(20)],thickness_mm=120.,
              counterbores=[dict(opening=1,diameter_mm=48.,near_depth_mm=43.,far_depth_mm=52.)])
    data['connections'].append(dict(id='J-machined-sleeve',type='Machined sleeve',at=[500,0,160],
                                   members=[data['members'][0]['id']],parts=[part]))
    validate(data);path=tmp_path/'machined.ifc';source='d'*64;write_ifc(data,source,path)
    model=ifcopenshell.open(str(path));host=next(x for x in model.by_type('IfcPlate') if x.Tag==part['id'])
    m,=read_members(model,[host]);solid=m.solid.transform(m.matrix[:3])
    hits=solid.ray_cast([522.,0.,90.],[522.,0.,230.]);assert [v.position[2] for v in hits]==pytest.approx([143.,168.],abs=.01)
    boundaries=list(ends(part));assert len(boundaries)==4
    expected_elevations = [(100., 220.), (143., 168.), (100., 143.), (220., 168.)]
    for (start, end), expected in zip(boundaries, expected_elevations, strict=True):
        assert (start[0][2], end[0][2]) == pytest.approx(expected)
    failures=[]
    audit_ifc(data,path,source,lambda ok,msg,mark:failures.append(msg) if not ok and mark.startswith(part['id']) else None)
    assert not failures
    cut=next(r.RelatedOpeningElement for r in host.HasOpenings if r.RelatedOpeningElement.Name.endswith('-far'))
    cut.Representation.Representations[0].Items[0].Depth=25.;model.write(str(path))
    audit_ifc(data,path,source,lambda ok,msg,mark:failures.append(msg) if not ok and mark.startswith(part['id']) else None)
    assert 'member bore size and position' in failures
    part['counterbores'][0]['far_depth_mm']=80.
    with pytest.raises(ValueError,match='positive uncut land'):
        counterbore_tools(part)
