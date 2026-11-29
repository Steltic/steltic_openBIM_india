
"""Reopen a downloaded IFC and remeasure every member pair against its detached certificate."""
import argparse
import json
import math
from pathlib import Path

import ifcopenshell
from ifcopenshell.util.element import get_psets
from steltic_openbim_india.member_clashes import measure_members
from steltic_openbim_india.model import load

from package_examples import file_sha
from verify_release import member_pairs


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
    after = {(a,b):volume for a,b,volume in fit["pairs"]}
    if after.keys() != prior.keys():
        raise ValueError(f"{case}: {len(after.keys()-prior.keys())} added and {len(prior.keys()-after.keys())} missing pairs")
    for key, volume in after.items():
        if not math.isclose(volume,prior[key],rel_tol=.001,abs_tol=.5):
            raise ValueError(f"{case}: {key} overlap {volume} mm³ differs from {prior[key]} mm³")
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
