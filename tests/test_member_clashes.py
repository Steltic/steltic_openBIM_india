import json
from pathlib import Path

import ifcopenshell
import pytest

from steltic_openbim_india.audit import audit
from steltic_openbim_india.delivery import deliver
from steltic_openbim_india.end_fits import connection_fits
from steltic_openbim_india.ifc import write_ifc
from steltic_openbim_india.member_clashes import measure_members


def frame():
    data = json.loads((Path(__file__).parent/"fixtures/metric_frame.json").read_bytes())
    data.update(members=[], panels=[], connections=[])
    data["profiles"].update(bar={"family":"PLATE","dimensions_mm":{"b":100,"t":100}},
                            box={"family":"RHS","dimensions_mm":{"b":100,"d":100,"t":5}})
    return data


def member(tag, role, a, b, profile="bar"):
    return dict(id=tag, role=role, start=a, end=b, profile=profile, material="E250")


def test_saved_concave_opening_removes_steel_and_a_void_in_air_fails(tmp_path):
    from steltic_openbim_india.audit_ifc import audit_ifc

    data=frame()
    beam=member('B','beam',[0,0,500],[1000,0,500])
    ring=[(100,-30),(200,-30),(200,-20),(110,-20),(110,20),(100,20)]
    beam['member_voids']=[dict(id='relief',kind='slot',connection='J',
        outline=[[x,y,449] for x,y in ring],thickness_mm=102)]
    data['members']=[beam]
    data['connections']=[dict(id='J',type='Prepared end',members=['B'],at=[100,0,500],parts=[])]
    digest='a'*64
    path=tmp_path/'concave.ifc'
    write_ifc(data,digest,path)

    def failed():
        findings=[]
        def expect(ok,check,subject):
            if not ok:
                findings.append((check,subject))
        audit_ifc(data,path,digest,expect)
        return findings

    assert not [f for f in failed() if 'cut removes' in f[0] or 'member slot' in f[0]]
    saved=ifcopenshell.open(str(path))
    opening=saved.by_type('IfcOpeningElement')[0]
    origin=opening.ObjectPlacement.RelativePlacement.Location
    # Keep the saved slot profile and its IfcRelVoidsElement, but move the tool
    # off the parent. The underlying stock then still occupies the intended cut.
    origin.Coordinates=tuple(x+2000 for x in origin.Coordinates)
    saved.write(str(path))
    assert ('specified cut removes actual parent steel','B/void/relief') in failed()


def test_contacts_hollow_sections_containment_and_coincident_steel(tmp_path):
    data = frame()
    data["members"] = [
        member("A","column",[0,0,0],[0,0,1000]),
        member("B","column",[0,0,1000],[0,0,2000]),
        member("C","column",[0,0,0],[0,0,1000]),
        member("D","column",[400,0,0],[400,0,1000],"box"),
        member("E","brace",[400,0,100],[400,0,900],"Rod16"),
        member("F","brace",[0,0,100],[0,0,900],"Rod16"),
    ]
    path = tmp_path/"contact.ifc"
    write_ifc(data,"0"*64,path)
    model = ifcopenshell.open(str(path))
    report = measure_members(model,{m["id"] for m in data["members"]})
    pairs = {(a,b): v for a,b,v,_ in report["pairs"]}
    assert pairs.keys() == {("A","C"), ("A","F"), ("C","F")}
    assert pairs["A","C"] == pytest.approx(10_000_000)
    assert pairs["A","F"] == pairs["C","F"] > 0
    assert report["status"] == "hold" and report["members_checked"] == 6


def stacked_posts(tmp_path, overlap_mm):
    """A 100 x 100 post bearing on another; the upper one starts overlap_mm inside the lower."""
    data = frame()
    data["members"] = [member("A","column",[0,0,0],[0,0,1000]),
                       member("B","column",[0,0,1000-overlap_mm],[0,0,2000])]
    path = tmp_path/"stacked.ifc"
    write_ifc(data,"0"*64,path)
    return ifcopenshell.open(str(path)), {"A","B"}


def test_planar_contact_sliver_on_a_wide_face_is_not_a_clash(tmp_path, monkeypatch):
    import steltic_openbim_india.member_clashes as clashes

    # 0.0004 mm over a 100 x 100 face: 4 mm3, over the volume tolerance, as on the R5 Ex2
    # CHS columns cut by a half-space under a sloped rafter.
    model, ids = stacked_posts(tmp_path, 0.0004)
    report = measure_members(model, ids)
    assert report["status"] == "clear" and report["pairs"] == []
    assert report["thickness_tolerance_mm"] == clashes.THICKNESS_TOLERANCE_MM
    monkeypatch.setattr(clashes, "THICKNESS_TOLERANCE_MM", 0.0)
    (a, b, volume, thickness), = measure_members(model, ids)["pairs"]
    assert volume > clashes.VOLUME_TOLERANCE_MM3 and volume == pytest.approx(4, rel=.05)
    assert thickness == pytest.approx(0.0004, rel=.05)


@pytest.mark.parametrize("overlap", [1.0, 2.0])
def test_real_millimetre_interpenetration_still_holds(tmp_path, overlap):
    model, ids = stacked_posts(tmp_path, overlap)
    report = measure_members(model, ids)
    (a, b, volume, thickness), = report["pairs"]
    assert (a, b) == ("A", "B") and report["status"] == "hold"
    assert volume == pytest.approx(10_000*overlap, rel=1e-6)
    assert thickness == pytest.approx(2*10_000*overlap/(20_000+400*overlap), abs=1e-4)
    assert report["columns"][-1] == "overlap_thickness_mm"


def test_wide_saw_cut_through_hollow_stock_with_no_sampled_wall(tmp_path):
    from steltic_openbim_india.audit_ifc import audit_ifc

    data=frame()
    post=member("B","column",[0,0,0],[0,0,1000],"box")
    post["member_voids"]=[dict(id="saw",kind="slot",connection="J",
        outline=[[-150,-150,490],[150,-150,490],[150,150,490],[-150,150,490]],thickness_mm=20)]
    data["members"]=[post]
    data["connections"]=[dict(id="J",type="Saw preparation",members=["B"],at=[0,0,500],parts=[])]
    path=tmp_path/"hollow.ifc"
    digest="b"*64
    write_ifc(data,digest,path)

    def actual_removal():
        results=[]
        def record(ok,check,subject):
            if check=="specified cut removes actual parent steel":
                results.append((subject,bool(ok)))
        audit_ifc(data,path,digest,record)
        return results

    assert actual_removal()==[("B/void/saw",True)]
    saved=ifcopenshell.open(str(path))
    position=saved.by_type("IfcOpeningElement")[0].ObjectPlacement.RelativePlacement.Location
    x,y,z=position.Coordinates
    position.Coordinates=(x+2000,y,z)
    saved.write(str(path))
    assert actual_removal()==[("B/void/saw",False)]


def fin_joint():
    data = frame()
    data["members"] = [member("C","column",[0,0,0],[0,0,1000]),
                       member("B","beam",[0,0,500],[1000,0,500])]
    def fin(tag,y):
        outline = [[50,y,460],[50,y,540],[150,y,540],[150,y,460]]
        hole = [[90,y,495],[100,y,495],[100,y,505],[90,y,505]]
        return dict(id=tag, kind="plate",material="E250",outline=outline, thickness_mm=5, openings=[hole])
    data["connections"] = [dict(id="J",type="Beam shear connection",members=["B","C"], at=[0,0,500],
                                description="Twin fins at the support face.",parts=[fin("P1",8),fin("P2",-13)])]
    return data


def test_saved_body_fits_twin_fins_and_audit_catches_replaced_body(tmp_path):
    data = fin_joint()
    source = tmp_path/"source.json"
    source.write_text(json.dumps(data))
    folder = tmp_path/"review"
    cert = deliver(source,folder)
    assert cert["artifact_status"] == "pass", cert["findings"]
    assert cert["member_coordination"] == "clear"
    assert cert["readback"]["ifc"]["plate_fitted_ends"] == 1
    register = json.loads((folder/"drawing_register.json").read_bytes())
    end, = register["fitted_end_planes"]
    assert (end["member"], end["end"], end["plates"]) == ("B", 0, ["P1", "P2"])
    assert end["station_mm"] == pytest.approx(50) and end["fitted_axis_mm"] == pytest.approx(950)
    path = folder/"model.ifc"
    model = ifcopenshell.open(str(path))
    beam, = model.by_type("IfcBeam")
    assert all(rep.OfProductRepresentation or rep.RepresentationMap or rep.OfShapeAspect
               for rep in model.by_type("IfcShapeRepresentation"))
    axis, body = beam.Representation.Representations
    assert axis.Items[0].Points[-1].Coordinates[-1] == 1000
    body.Items = [body.Items[0].FirstOperand]
    body.RepresentationType = "SweptSolid"
    model.write(str(path))
    result = audit(source,folder)
    assert result["member_issue_hold"] and result["artifact_status"] == "fail"
    assert result["readback"]["ifc"]["member_intersections"]["pairs"] == [["B","C",500000,25.0]]


def test_incomplete_fins_and_conflicting_bearing_stay_open():
    data = fin_joint()
    fin = data["connections"][0]["parts"].pop()
    assert not connection_fits(data)
    data["connections"][0]["parts"].append(fin)
    bearing = dict(fin, id="seat", outline=[[5,0,500],[25,0,500],[25,20,500],[5,20,500]], openings=[])
    data["connections"].append(dict(id="seat-joint",type="purlin bearing",members=["B"],parts=[bearing]))
    held = []
    assert not connection_fits(data,held)
    assert held[0]["bearing_parts"] == ["seat"] and held[0]["member"] == "B"


def test_fin_roots_require_actual_full_height_receiving_steel():
    data = fin_joint()
    data["members"][0]["profile"] = "I300"
    held = []
    assert not connection_fits(data,unsupported_fins=held)
    assert [f["supported_mm"] for f in held[0]["fin_roots"]] == [0,0]
    data["members"][0].update(profile="bar",end=[0,0,500])
    held = []
    assert not connection_fits(data,unsupported_fins=held)
    assert [f["supported_mm"] for f in held[0]["fin_roots"]] == [40,40]


def test_beam_stop_preserves_a_direct_joist_bearing():
    data = fin_joint()
    joist = member("F","joist",[10,0,600],[10,1000,600])
    data["members"].append(joist)
    held = []
    assert not connection_fits(data,held)
    assert held[0]["bearing_parts"] == ["F"]
    joist.update(start=[110,0,600],end=[110,1000,600])
    assert len(connection_fits(data)["B"]) == 1


def test_delivery_exit_signals_unresolved_pairs_and_preserves_review_evidence(tmp_path, monkeypatch):
    from steltic_openbim_india.__main__ import main

    data = fin_joint()
    data["connections"] = []
    source = tmp_path/"clash.json"
    source.write_text(json.dumps(data))
    assert main(["deliver",str(source),"--output",str(tmp_path/"issue")]) == 1
    assert main(["deliver",str(source),"--output",str(tmp_path/"review"),"--for-review"]) == 0
    report = json.loads((tmp_path/"review/certificate.json").read_bytes())
    assert report["member_issue_hold"] and report["member_coordination"] == "hold"
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"tools"))
    from inspect_issued_model import inspect
    model = tmp_path/"review/model.ifc"
    cert = tmp_path/"review/certificate.json"
    assert inspect(source,model,cert)["member_pairs"] == 1
    row = report["readback"]["ifc"]["member_intersections"]["pairs"][0]
    row[3] *= .5
    cert.write_text(json.dumps(report))
    with pytest.raises(ValueError,match="overlap thickness .* differs"):
        inspect(source,model,cert)
    row[3] *= 2
    row[2] *= .5
    cert.write_text(json.dumps(report))
    with pytest.raises(ValueError,match="overlap .* mm³ differs"):
        inspect(source,model,cert)
