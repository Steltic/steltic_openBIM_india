import csv
import json
from pathlib import Path

import ifcopenshell
import pymupdf

from steltic_openbim_india.audit import audit
from steltic_openbim_india.delivery import deliver
from steltic_openbim_india.design_sheets import base_assemblies, representatives


FIXTURE = Path(__file__).parent / "fixtures" / "metric_frame.json"


def test_compact_details_follow_saved_material_and_open_locations(tmp_path):
    data = json.loads(FIXTURE.read_bytes())
    data["panels"] += [
        {
            "id": tag,
            "role": role,
            "material": "E250",
            "outline": [[-200, -200, z], [200, -200, z], [200, 200, z], [-200, 200, z]],
            "thickness_mm": thickness,
        }
        for tag, role, z, thickness in (
            ("G", "bearing grout", -26, 10),
            ("P", "foundation pedestal", -226, 200),
        )
    ]
    handoff = tmp_path / "source.json"
    handoff.write_text(json.dumps(data), encoding="utf8")
    out = tmp_path / "compact"
    result = deliver(handoff, out, compact=True)
    assert result["artifact_status"] == "pass", result["findings"]
    assert result["design_status"] == "review"
    assert result["readback"]["pdf"]["matched_plate_edges"] >= 8
    reg = json.loads((out / "drawing_register.json").read_bytes())
    base = next(g for g in reg["connection_details"] if g["representative"] == "K1")
    assert set(base["support_ids"]) == {"G", "P"}
    assert base["cut_plate"] == "P1" and 129000 < base["section_areas_mm2"]["P1"] < 129600
    model = ifcopenshell.open(str(out / "model.ifc"))
    assert model.by_type("IfcFooting")[0].Tag == "P" and model.by_type("IfcBuildingElementPart")[0].Tag == "G"
    with pymupdf.open(out / "drawings.pdf") as pdf:
        assert len(pdf) == len(reg["sheets"])
        b = next(p for p in pdf if "column base" in p.get_text().lower())
        assert all(v in b.get_text() for v in ("Section A-A", "P1", "A1", "360", "WELD1"))
    index = out / "connection_locations.csv"
    rows = list(csv.DictReader(index.read_text(encoding="utf8").splitlines()))
    assert {r["connection_id"] for r in rows} == {"K1", "K2"}
    index.write_text(index.read_text(encoding="utf8").replace("K1", "unknown"), encoding="utf8")
    errors = audit(handoff, out)["finding_counts"]
    assert "revision binding" in errors and "located connection index inventory" in errors


def test_same_family_different_anchor_sizes_retains_both_representatives():
    import copy

    data = json.loads(FIXTURE.read_bytes())
    base = data["connections"][0]
    alternate = copy.deepcopy(base)
    alternate["id"] = "K3"
    next(p for p in alternate["parts"] if p["kind"] == "bolt")["diameter_mm"] = 24
    data["connections"].append(alternate)
    assert {row["id"] for row, _ in representatives(data)} == {"K1", "K2", "K3"}


def test_base_plan_counts_the_anchored_support_once():
    base = {"id": "SUPPORT", "type": "base plate", "at": [0, 0, 0], "parameters": {"anchor_count": 8}}
    assert base_assemblies(
        [
            {"id": "GUSSET", "type": "braced frame base gusset", "at": [0, 0, 0]},
            {"id": "CAP", "type": "column base", "at": [0, 0, 0]},
            base,
        ]
    ) == [base]


def test_reference_node_links_to_the_physical_joint_at_its_workpoint(tmp_path):
    data = json.loads(FIXTURE.read_bytes())
    # A retained analysis node and the separately detailed anchor group share
    # the column endpoint. The node's sheet must identify who owns the hardware.
    data["connections"].append(dict(id="BASE-NODE", type="workpoint", members=["COL-1"], at=[0, 0, 0]))
    source = tmp_path / "workpoint.json"
    source.write_text(json.dumps(data), encoding="utf8")
    folder = tmp_path / "drawings"
    cert = deliver(source, folder, compact=True)
    assert cert["artifact_status"] == "pass", cert["findings"]
    reg = json.loads((folder / "drawing_register.json").read_bytes())
    entry = next(g for g in reg["connection_details"] if g["representative"] == "BASE-NODE")
    assert [o["id"] for o in entry["related_at_workpoint"]] == ["K1"]
    with pymupdf.open(folder / "drawings.pdf") as doc:
        page = next(p for p in doc if "Workpoint   /   BASE-NODE" in p.get_text())
        assert "No parts are assigned to this record" in page.get_text() and "K1" in page.get_text()


def test_declared_tapered_end_fit_preserves_workline_and_distinguishes_contact_from_gap(tmp_path):
    data = json.loads(FIXTURE.read_bytes())
    rafter = next(r for r in data["members"] if r["id"] == "RF-1")
    for pos, expected in ((150, "contact"), (166, "open")):
        rafter["end_fits"] = [
            dict(end=0, connection="K2", point_mm=[pos, 0, 3800], inward=[1, 0, 0], receivers=["COL-1"])
        ]
        src = tmp_path / f"fit-{pos}.json"
        src.write_text(json.dumps(data), encoding="utf8")
        result = deliver(src, tmp_path / f"issue-{pos}", compact=pos == 150)
        assert result["artifact_status"] == "pass", result["findings"]
        rows = result["readback"]["ifc"]["declared_fit_contacts"]
        assert len(rows) == 1 and rows[0]["status"] == expected
        assert abs(rows[0]["receiver_gap_mm"]["COL-1"] - (pos - 150)) < 0.02
        if expected == "open":
            assert result["member_coordination"] == "hold"


def test_coplanar_two_seat_receivers_remain_identified_in_exhaustive_set(tmp_path):
    data = json.loads(FIXTURE.read_bytes())
    joint = data["connections"][1]
    joint["parts"] = [
        dict(
            id="SEAT",
            kind="plate",
            material="E250",
            outline=[[150, 25, 3720], [150, 25, 3780], [150, 50, 3780], [150, 50, 3720]],
            thickness_mm=10,
        )
    ]
    rafter = next(m for m in data["members"] if m["id"] == "RF-1")
    rafter["end_fits"] = [
        dict(end=0, connection="K2", point_mm=[150, 0, 3800], inward=[1, 0, 0], receivers=[key])
        for key in ("COL-1", "SEAT")
    ]
    handoff = tmp_path / "double-seat.json"
    handoff.write_text(json.dumps(data), encoding="utf8")
    result = deliver(handoff, tmp_path / "issue")
    assert result["artifact_status"] == "pass", result["findings"]
    contacts = result["readback"]["ifc"]["declared_fit_contacts"]
    assert [list(r["receiver_gap_mm"]) for r in contacts] == [["COL-1"], ["SEAT"]]
