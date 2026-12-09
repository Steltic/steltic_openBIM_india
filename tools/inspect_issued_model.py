
"""Reopen a downloaded IFC and remeasure every member pair against its detached certificate."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import ifcopenshell
from ifcopenshell.util.element import get_psets
from steltic_openbim_india.member_clashes import THICKNESS_TOLERANCE_MM, measure_members
from steltic_openbim_india.model import load



def file_sha(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def member_pairs(cert):
    fit = cert["readback"]["ifc"]["member_intersections"]
    pairs = {(a, b): v for a, b, v, *_ in fit["pairs"]}
    thick = fit.get("thickness_tolerance_mm")
    if (fit["volume_tolerance_mm3"] != 1.0 or thick not in (None, THICKNESS_TOLERANCE_MM)
            or len(pairs) != len(fit["pairs"]) or len(pairs) != fit["pair_count"]
            or any(a >= b or not math.isfinite(v) or v < 1.0 for (a, b), v in pairs.items())
            or (thick is not None and any(len(row) != 4 or not row[3] > thick for row in fit["pairs"]))
            or fit["members_checked"] != cert["readback"]["ifc"]["members"]
            or fit["status"] != ("hold" if pairs else "clear")
            or cert["member_coordination"] != ("hold" if pairs or cert["readback"]["ifc"].get("end_fits_held_for_bearings")
                                              or cert["readback"]["ifc"].get("end_fits_held_for_fin_support") else "clear")
            or cert["member_issue_hold"] != (cert["member_coordination"] == "hold" or cert["artifact_status"] != "pass")):
        raise ValueError(f"{cert['project']}: inconsistent saved member clash register")
    return pairs


def inspect(handoff, model_path, certificate):
    cert = json.loads(certificate.read_bytes())
    source, handoff_sha = load(handoff)
    case = source["project"]["id"]
    ids = {member["id"] for member in source["members"]}
    del source
    model_sha = file_sha(model_path)
    if cert["sha256"]["model.ifc"] != model_sha or cert["sha256"]["handoff.json"] != handoff_sha:
        raise ValueError(f"{case}: IFC or handoff differs from the certificate")
    model = ifcopenshell.open(str(model_path))
    project, = model.by_type("IfcProject")
    properties = get_psets(project)["Steltic_India_Source"]
    if model.schema != "IFC4" or properties["SourceSHA256"] != handoff_sha or properties["ProjectId"] != case:
        raise ValueError(f"{case}: IFC project source differs from the handoff")
    fit = measure_members(model, ids)
    prior = member_pairs(cert)
    after = {(a,b):volume for a,b,volume,_ in fit["pairs"]}
    if after.keys() != prior.keys():
        raise ValueError(f"{case}: {len(after.keys()-prior.keys())} added and {len(prior.keys()-after.keys())} missing pairs")
    for key, volume in after.items():
        if not math.isclose(volume,prior[key],rel_tol=.001,abs_tol=.5):
            raise ValueError(f"{case}: {key} overlap {volume} mm³ differs from {prior[key]} mm³")
    saved = {(r[0],r[1]):r[3] for r in cert["readback"]["ifc"]["member_intersections"]["pairs"] if len(r) == 4}
    for a,b,_,thickness in fit["pairs"]:
        if (a,b) in saved and not math.isclose(thickness,saved[a,b],rel_tol=.01,abs_tol=.001):
            raise ValueError(f"{case}: {(a,b)} overlap thickness {thickness} mm differs from {saved[a,b]} mm")
    return {"project":case, "ifc_sha256":model_sha, "handoff_sha256":handoff_sha,
            "members":len(ids), "member_pairs":len(after), "member_status":fit["status"],
            "maximum_volume_difference_mm3":max((abs(v-prior[k]) for k,v in after.items()),default=0),
            "ifcopenshell":ifcopenshell.version}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("handoff","model","certificate"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--out",type=Path)
    args = cli.parse_args()
    receipt = inspect(args.handoff,args.model,args.certificate)
    result = json.dumps(receipt,indent=2)
    if args.out:
        args.out.write_text(result+"\n",encoding="utf8")
    print(result)
