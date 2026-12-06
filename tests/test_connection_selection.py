"""Typed connection selections, delegated joints and producer-required parts."""
import copy
import json
from pathlib import Path

import pytest

from steltic_openbim_india.delivery import deliver
from steltic_openbim_india.drawing_queries import register
from steltic_openbim_india.model import design_status, load, selection_findings, validate

FIXTURE = Path(__file__).parent / "fixtures" / "metric_frame.json"
SNAPSHOT = "/connections/column_base/default"


def fixture():
    data = load(FIXTURE)[0]
    data["connections"][0]["selection"] = [
        {"role": "base plate", "field": "thickness_mm", "value": 16, "unit": "mm", "source": SNAPSHOT + "/t_plate_mm",
         "parts": ["P1"]},
        {"role": "base plate", "field": "length_mm", "value": 360, "unit": "mm", "source": SNAPSHOT + "/L_mm",
         "parts": ["P1"]},
        {"role": "base plate", "field": "grade", "value": "E250", "unit": "enum", "source": SNAPSHOT + "/plate_grade",
         "parts": ["P1"]},
        {"role": "anchor", "field": "count", "value": 1, "unit": "count", "source": SNAPSHOT + "/anchors/n_total",
         "derivation": "one anchor in the regression fixture", "parts": ["A1"]},
        {"role": "anchor", "field": "diameter_mm", "value": 16, "unit": "mm", "source": SNAPSHOT + "/anchors/d_mm",
         "parts": ["A1"]},
        {"role": "anchor", "field": "embedment_mm", "value": 600, "unit": "mm", "source": SNAPSHOT + "/anchors/L_mm"}]
    data["connections"][0]["detailing"] = "parts"
    return data


def test_selection_rows_are_checked_against_their_parts():
    data = fixture()
    validate(data)
    assert selection_findings(data) == (6, 5, [])
    wrong = copy.deepcopy(data)
    wrong["connections"][0]["selection"][0]["value"] = 20
    wrong["connections"][0]["selection"][3]["value"] = 4
    _, _, mismatches = selection_findings(wrong)
    assert [(m["field"], m["selected"], m["found"]) for m in mismatches] == [("thickness_mm", 20, [16]), ("count", 4, [1])]


def test_delegated_joint_is_not_outstanding_and_required_parts_are_enforced():
    data = fixture()
    assert design_status(data) == "review"                       # K2 still awaits parts
    data["connections"][1]["detailing"] = "delegated"
    validate(data)
    assert design_status(data) == "pass"
    requests = {r["id"]: r["status"] for r in register(data, [])["requests"]}
    assert requests["connection/K2"] == "delegated to fabricator"
    open_ = copy.deepcopy(data)
    open_["project"]["require_connection_parts"] = True
    del open_["connections"][1]["detailing"]
    with pytest.raises(ValueError, match="requires connection parts"):
        validate(open_)
    for joint, bad, message in ((1, {"detailing": "parts"}, "requires connection parts"),
                                (0, {"detailing": "delegated"}, "carries its selection"),
                                (0, {"detailing": "drawn"}, "must be 'parts' or 'delegated'")):
        invalid = copy.deepcopy(data)
        invalid["connections"][joint].update(bad)
        with pytest.raises(ValueError, match=message):
            validate(invalid)
    for bad in ({"source": "connections/x"}, {"parts": ["NOPE"]}, {"value": True}, {"role": ""}):
        invalid = copy.deepcopy(data)
        invalid["connections"][0]["selection"][0].update(bad)
        with pytest.raises(ValueError):
            validate(invalid)


def test_delivery_prints_selection_and_certifies_it(tmp_path):
    import pymupdf

    data = fixture()
    data["connections"][1]["detailing"] = "delegated"
    data["connections"][1]["selection"] = [
        {"role": "shear plate", "field": "thickness_mm", "value": 10, "unit": "mm",
         "source": "/connections/beam_shear/default/t_plate_mm"}]
    handoff = tmp_path / "selected.json"
    handoff.write_text(json.dumps(data), encoding="utf-8")
    cert = deliver(handoff, tmp_path / "issued")
    assert cert["artifact_status"] == "pass", cert["findings"]
    assert cert["design_status"] == "pass"
    assert cert["located_joints_without_parts"] == 0 and cert["delegated_joints"] == 1
    assert cert["connection_selections"] == {"status": "pass", "rows": 7, "part_bound_rows": 5, "mismatches": []}
    with pymupdf.open(tmp_path / "issued" / "drawings.pdf") as doc:
        paper = " ".join(" ".join(p.get_text().split()) for p in doc)
    assert "base plate thickness 16 mm (/connections/column_base/default/t_plate_mm)" in paper
    assert "Delegated connection." in paper and "shear plate thickness 10 mm" in paper
    assert "1 connections are delegated to the fabricator" in paper

    data["connections"][0]["selection"][0]["value"] = 20
    handoff.write_text(json.dumps(data), encoding="utf-8")
    cert = deliver(handoff, tmp_path / "mismatch")
    assert cert["artifact_status"] == "fail"
    assert cert["finding_counts"] == {"connection parts agree with the typed selection": 1}
    assert cert["connection_selections"]["status"] == "fail"
