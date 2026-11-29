import json
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from steltic_openbim_india.ifc import write_ifc

WEBSITE = Path(__file__).resolve().parents[1] / "tools/website"
sys.path.insert(0, str(WEBSITE))
from scene import digest, export
from stage_pages import archive_url, release_revision, report_header, solar_decision, validate_route
from upload_package import verify_links
from verify_analysis import verify_analysis
from verify_scenes import verify


def test_staged_report_links_reviewed_revision_and_exposes_member_hold():
    validation = WEBSITE.parents[1] / "validation"
    case = dict(json.loads((validation / "acceptance.json").read_bytes())["cases"][0],
                member_coordination="hold", member_pairs=321)
    sha = release_revision(validation, "a" * 40)
    section = report_header(case, {"unit": "Main"}, Path("unit"), Path("unit"), validation, False, sha)
    assert archive_url(case, sha) in section and f"/blob/{sha}/validation/" in section
    assert "coordination hold with 321 intersecting member pairs" in section
    bundled = report_header(case, {"unit":"Main"}, Path("unit"), Path("unit"), validation, False, sha, True)
    assert "downloads/IN_Ex1/drawings-and-ifc.zip" in bundled and "downloads/IN_Ex1/design.zip" in bundled
    assert archive_url(case,sha) not in bundled


def test_solar_retrofit_title_requires_member_and_support_checks():
    checked = dict(max_purlin_dc=.7, failing_purlins=0, native_status="complete", support_check_max_dc=.92)
    assert solar_decision({"retrofit":checked}) == "Retrofit PV purlin check passes · D/C 0.700"
    assert "requires review" in solar_decision({"retrofit":dict(checked,support_check_max_dc=1.01)})


def test_analytical_view_rejects_zeroed_member_forces_even_with_current_source_hashes(tmp_path):
    (tmp_path/"design").mkdir()
    native = tmp_path/"viewer_3d.html"
    native.write_text("checked native geometry")
    schedule = tmp_path/"design/member_schedule.csv"
    schedule.write_text("ele_tag,section,P_comp_kN,M_major_kNm,governing_combo\n1,ISMB300,120,35,DL+LL\n")
    calculation = tmp_path/"design/calc_package.json"
    calculation.write_text('{"members":[]}')
    bindings = {"geometry_viewer":digest(native),"design/member_schedule.csv":digest(schedule),
                "design/calc_package.json":digest(calculation)}
    element = {"tag":1,"sec":"ISMB300","combo":"DL+LL","f":{"Pc":120,"Mx":35}}
    payload = {"meta":{"source_sha256":bindings},"elements":[element],"strength_groups":{}}
    page = tmp_path/"analysis.html"
    page.write_text("<script>const DATA = "+json.dumps(payload)+";</script>")
    assert verify_analysis(page,tmp_path)["scheduled_members"] == 1
    element["f"]["Mx"] = 0
    page.write_text("<script>const DATA = "+json.dumps(payload)+";</script>")
    with pytest.raises(ValueError,match="Mx differs from the native schedule on element 1"):
        verify_analysis(page,tmp_path)


def test_upload_reports_must_link_to_an_included_case_download(tmp_path):
    home = tmp_path/"india.html"
    home.write_text('<a href="solutions_india/hr/ex1/report.html">HR 1</a>')
    report = tmp_path/"solutions_india/hr/ex1/report.html"
    report.parent.mkdir(parents=True)
    report.write_text('<a href="../../openbim/downloads/IN_Ex1/design.zip">Design</a>')
    paths = {report.relative_to(tmp_path).as_posix()}
    with pytest.raises(ValueError,match="missing local link"):
        verify_links(tmp_path,home,paths)
    paths.add("solutions_india/openbim/downloads/IN_Ex1/design.zip")
    verify_links(tmp_path,home,paths)


def test_issued_solid_instances_keep_panel_voids_and_source_identity(tmp_path):
    source = json.loads((Path(__file__).parent / "fixtures/metric_frame.json").read_bytes())
    wall = source["panels"][0]
    source["panels"].append(
        dict(wall, id="W2", outline=[[x, y + 1000, z] for x, y, z in wall["outline"]], openings=[])
    )
    handoff = tmp_path / "handoff.json"
    handoff.write_text(json.dumps(source), encoding="utf8")
    model = tmp_path / "model.ifc"
    write_ifc(source, digest(handoff), model)
    archive = tmp_path / "delivery.zip"
    with ZipFile(archive, "w") as z:
        z.write(model, "model.ifc")
    case = dict(
        id=source["project"]["id"],
        handoff=handoff.name,
        archive=archive.name,
        archive_sha256=digest(archive),
        native={"Main": "complete"},
        sha256={"model.ifc": digest(model), "handoff.json": digest(handoff)},
    )
    (tmp_path / "acceptance.json").write_text(json.dumps({"cases": [case]}), encoding="utf8")
    export(tmp_path, case, tmp_path)
    assert verify(tmp_path, tmp_path) == {"units": 1, "members": 6, "panels": 2}
    glb = (tmp_path / f"{case['id']}-Main.glb").read_bytes()
    n = struct.unpack_from("<I", glb, 12)[0]
    doc = json.loads(glb[20 : 20 + n])
    bin_offset = 28 + n
    volumes = {}
    for o in doc["nodes"][1:]:
        if o["name"] not in ("W1", "W2"):
            continue
        p = doc["meshes"][o["mesh"]]["primitives"][0]

        def array(index, dtype, count):
            a = doc["accessors"][index]
            view = doc["bufferViews"][a["bufferView"]]
            return np.frombuffer(
                glb, dtype=dtype, count=a["count"] * count, offset=bin_offset + view["byteOffset"]
            )

        positions = array(p["attributes"]["POSITION"], "<f4", 3).reshape(-1, 3).astype(float)
        tri = positions[array(p["indices"], "<u2", 1).reshape(-1, 3)]
        volumes[o["name"]] = abs(np.sum(tri[:, 0] * np.cross(tri[:, 1], tri[:, 2])) / 6)
    assert volumes["W2"] == pytest.approx(6 * 3.8 * 0.004, rel=1e-5)
    assert volumes["W1"] == pytest.approx((6 * 3.8 - 1.2 * 1.95) * 0.004, rel=1e-5)
    assert glb.count(b'"checks":["T1"]') == 1
    (tmp_path / f"{case['id']}-Main.glb").write_bytes(glb.replace(b'"checks":["T1"]', b'"checks":["T2"]'))
    with pytest.raises(AssertionError, match="viewer check links"):
        verify(tmp_path, tmp_path)
    # Reversing one triangle preserves the bounding box, profile and recorded IFC hash.
    prim = doc["meshes"][0]["primitives"][0]
    faces = doc["accessors"][prim["indices"]]
    fmt = {5123: "<HH", 5125: "<II"}[faces["componentType"]]
    offset = bin_offset + doc["bufferViews"][faces["bufferView"]]["byteOffset"]
    tampered = bytearray(glb)
    first, second = struct.unpack_from(fmt, glb, offset)
    struct.pack_into(fmt, tampered, offset, second, first)
    (tmp_path / f"{case['id']}-Main.glb").write_bytes(tampered)
    with pytest.raises(AssertionError, match="viewer surface differs from the saved IFC Body"):
        verify(tmp_path, tmp_path)
    case["archive_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        export(tmp_path, case, tmp_path)


def test_route_must_stay_in_published_example():
    route = {
        "id": "IN_Ex1",
        "unit": "Main",
        "native_folder": "HR/IN_Ex1",
        "public_folder": "solutions_india/hr/Example1",
        "report": "solutions_india/hr/Example1/report.html",
        "viewer": "solutions_india/hr/Example1/viewer_3d.html",
    }
    validate_route(route, "HR")
    with pytest.raises(ValueError):
        validate_route(dict(route, public_folder="solutions_india/hr/../Example1"), "HR")
