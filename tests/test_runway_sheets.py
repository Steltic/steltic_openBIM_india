import csv
import json
from pathlib import Path

import pymupdf

from steltic_openbim_india.delivery import deliver
from steltic_openbim_india.design_sheets import representatives


def test_runway_running_surface_is_measured_on_placed_steel(tmp_path):
    data = json.loads((Path(__file__).parent / "fixtures/metric_frame.json").read_bytes())
    data["profiles"]["Head"] = {"family": "PLATE", "dimensions_mm": {"b": 45, "d": 30}}
    for side, x in enumerate((350, 5650)):
        for bay in range(2):
            start, end = (bay * 2000, (bay + 1) * 2000)
            if side:
                start, end = end, start
            data["members"].append(
                dict(
                    id=f"G{side}-{bay}",
                    role="gantry girder",
                    profile="I300",
                    material="E250",
                    start=[x, start, 2450],
                    end=[x, end, 2450],
                )
            )
        data["members"].append(
            dict(
                id=f"R{side}",
                role="crane rail",
                profile="Head",
                material="E250",
                start=[x, 100, 2620],
                end=[x, 3900, 2620],
            )
        )
        data["members"].append(
            dict(
                id=f"B{side}",
                role="crane bracket",
                profile="I300",
                material="E250",
                start=[x - 300, 2000, 2150],
                end=[x + 100, 2000, 2150],
            )
        )
    note = "Review the wheel spectrum with the crane supplier."
    data["connections"].append(
        dict(
            id="SUPPORT",
            type="runway bracket",
            members=["B0", "G0-0"],
            at=[350, 2000, 2150],
            parameters={"engineering_review": note},
        )
    )
    source = tmp_path / "source.json"
    source.write_text(json.dumps(data))
    out = tmp_path / "review"
    cert = deliver(source, out, compact=True)
    assert cert["artifact_status"] == "pass", cert["findings"]
    details = json.loads((out / "drawing_register.json").read_bytes())["runway_views"]
    assert len(details) == 1
    r = details[0]
    assert len(r["girders"]) == 4 and len(r["brackets"]) == len(r["rails"]) == 2
    assert r["rail_head_el_mm"] == [2635.0]
    assert r["stations_mm"] == [0, 2000, 4000]
    assert [line["steel_length_mm"] for line in r["running_surfaces"]] == [3800, 3800]
    assert [line["head_center_mm"] for line in r["running_surfaces"]] == [-5650, -350]
    assert r["span_cut_areas_mm2"][r["span_member"]] > 0 and r["support_cut_areas_mm2"][r["support_member"]] > 0
    assert set(r["rails"]).intersection(r["span_cut_areas_mm2"])
    with pymupdf.open(out / "drawings.pdf") as pdf:
        page = next(p for p in pdf if "Runway girder and rail set-out" in p.get_text())
        text = " ".join(page.get_text().split())
        assert "Rail head centre spacing 5,300 mm" in text and "3,800 / 3,800 mm" in text
        assert note in text


def test_primary_bearings_separate_end_restraints_and_share_translated_repeats():
    joints = []
    for mark, x, modes in (
        ("E1", 100, ["guided"]),
        ("E2", 200, ["guided"]),
        ("I1", 100, ["guided", "fixed"]),
        ("I2", 100, ["fixed", "fixed"]),
    ):
        joints.append(
            dict(
                id=mark,
                type="runway bracket and bearing",
                parameters={
                    "rail_centre_x_mm": x,
                    "connections": [dict(end=i, fixing=mode) for i, mode in enumerate(modes)],
                },
            )
        )
    groups = representatives(dict(connections=joints))
    assert sorted(sorted(r["id"] for r in group) for _, group in groups) == [["E1", "E2"], ["I1"], ["I2"]]


def test_explicit_root_and_buried_key_receive_physical_sections(tmp_path):
    data = json.loads((Path(__file__).parent / "fixtures/metric_frame.json").read_bytes())
    base = data["connections"][0]
    base["parameters"] = dict(shear_key_penetration_mm=70)
    base["parts"].append(
        dict(
            id="K1-KEY",
            kind="plate",
            material="E250",
            thickness_mm=12,
            outline=[[-65, -6, -86], [-65, -6, -16], [65, -6, -16], [65, -6, -86]],
        )
    )
    data["members"].append(
        dict(
            id="BR",
            role="crane bracket",
            profile="I300",
            material="E250",
            start=[154, 0, 1800],
            end=[600, 0, 1800],
        )
    )
    welds = []
    for name, a, b, throat in [
        ("HIGH", [152, -75, 1945], [152, 75, 1945], 10),
        ("LOW", [152, -75, 1655], [152, 75, 1655], 10),
        ("WEB", [152, 0, 1660], [152, 0, 1940], 7),
    ]:
        welds.append(
            dict(
                id="ROOT-" + name,
                kind="weld",
                weld_type="cjp",
                material="E250",
                throat_mm=throat,
                width_mm=4.0,
                start=a,
                end=b,
            )
        )
    extra = dict(
        id="ROOT-LONG",
        kind="weld",
        weld_type="cjp",
        material="E250",
        throat_mm=5.0,
        width_mm=3.0,
        start=[154, 60, 1900],
        end=[600, 60, 1900],
    )
    side = dict(
        id="ROOT-CLOSURE",
        kind="plate",
        material="E250",
        thickness_mm=6,
        outline=[[154, 60, 1660], [154, 60, 1940], [600, 60, 1940], [600, 60, 1660]],
    )
    data["connections"].append(
        dict(
            id="ROOT",
            type="bracket root",
            at=[150, 0, 1800],
            members=["BR", "COL-1"],
            parameters=dict(
                root_opening_mm=4,
                closure_plate_ids=["ROOT-CLOSURE"],
                engineering_review="The supplied operating spectrum is under review.",
            ),
            parts=[*welds, extra, side],
        )
    )
    src = tmp_path / "root.json"
    src.write_text(json.dumps(data))
    out = tmp_path / "review"
    cert = deliver(src, out, compact=True)
    assert cert["artifact_status"] == "pass", cert["findings"]
    assert cert["readback"]["pdf"]["interface_sections"] == 2
    reg = json.loads((out / "drawing_register.json").read_bytes())
    interfaces = {r["kind"]: r for r in reg["interface_details"]}
    root = interfaces["weld_interface"]
    key = interfaces["key_interface"]
    assert root["section_areas_mm2"]["ROOT-HIGH"] == 1500
    assert root["closeup_width_depth_mm"] == [4.0, 10.0]
    assert "ROOT-LONG" not in root["part_ids"]
    assert root["bracket_section_areas_mm2"]["ROOT-CLOSURE"] == 1680.0
    assert key["section_areas_mm2"]["K1-KEY"] == 1560
    assert key["physical_xyz_min_mm"][2] == -86 and key["physical_xyz_max_mm"][2] == -16
    with (out / "connection_locations.csv").open(newline="", encoding="utf8") as stream:
        indexed = {r["connection_id"]: r["interface_sheets"] for r in csv.DictReader(stream)}
    assert indexed["K1"] == key["sheet"] and indexed["ROOT"] == root["sheet"]
