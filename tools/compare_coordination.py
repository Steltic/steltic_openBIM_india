"""Compare opened member pairs between two immutable India building issues."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

from package_examples import file_sha, record
from verify_release import member_pairs


def issue(path):
    cases = record(path/"acceptance.json")["cases"]
    return {c["id"]:c for c in cases}


def certificate(path, case):
    source = path/case["archive"]
    if file_sha(source) != case["archive_sha256"]:
        raise ValueError(f"{case['id']}: changed delivery archive")
    with ZipFile(source) as archive:
        cert = json.loads(archive.read("certificate.json"))
    if cert["sha256"] != case["sha256"]:
        raise ValueError(f"{case['id']}: certificate and index revisions differ")
    return cert


def outstanding_groups(current, case, pairs):
    handoff = current/case["handoff"]
    with (gzip.open(handoff,"rb") if handoff.suffix == ".gz" else handoff.open("rb")) as stream:
        raw = stream.read()
    if hashlib.sha256(raw).hexdigest() != case["sha256"]["handoff.json"]:
        raise ValueError(f"{case['id']}: handoff changed while classifying intersections")
    members = {m["id"]:(m["role"].casefold(),tuple(sorted((tuple(m["start"]),tuple(m["end"]))))) for m in json.loads(raw)["members"]}
    groups = {}
    for (a,b), volume in pairs.items():
        left, right = members[a], members[b]
        key = tuple(sorted((left[0],right[0])))
        group = groups.setdefault(key,dict(roles=key,pairs=0,example=None,coincident_worklines=0))
        group["pairs"] += 1
        if group["example"] is None or group["example"]["overlap_mm3"] < volume:
            group["example"] = dict(members=[a,b],overlap_mm3=volume)
        if left[1] == right[1]:
            group["coincident_worklines"] += 1
            length = math.dist(*left[1])
            if length > group.get("longest_coincident",{}).get("workline_mm",0):
                group["longest_coincident"] = dict(members=[a,b],workline_mm=length,overlap_mm3=volume)
    return sorted(groups.values(),key=lambda group:(-group["pairs"],group["roles"]))


def compare(previous, current):
    old, new = issue(previous), issue(current)
    if old.keys() != new.keys():
        raise ValueError("The two issues must cover the same buildings")
    rows = []
    for key, case in new.items():
        prior = certificate(previous, old[key])
        saved = certificate(current, case)
        before, after = member_pairs(prior), member_pairs(saved)
        common = before.keys() & after.keys()
        delta = Counter()
        for pair in common:
            # Mirrors the verification allowances for different CAD kernels on the same steel.
            tolerance = max(.5, .001*max(before[pair],after[pair]))
            difference = after[pair]-before[pair]
            if difference < -tolerance:
                delta["smaller"] += 1
            elif difference > tolerance:
                delta["larger"] += 1
        solids = saved["readback"]["ifc"]
        rows.append(dict(id=key, module=case["module"], before=len(before), after=len(after),
                         cleared=len(before.keys()-after.keys()), added=len(after.keys()-before.keys()),
                         smaller=delta["smaller"], larger=delta["larger"],
                         before_ifc_sha256=old[key]["sha256"]["model.ifc"], after_ifc_sha256=case["sha256"]["model.ifc"],
                         member_status=case["member_coordination"], design_status=case["coordination"],
                         outstanding_role_pairs=outstanding_groups(current,case,after),
                         held_for_bearing=len(solids["end_fits_held_for_bearings"]),
                         held_for_fin_support=len(solids["end_fits_held_for_fin_support"])))
    return rows


def report(rows, revision):
    def total(field):return sum(r[field] for r in rows)
    lines = ["# India member coordination reissue", "",
             f"The starting issue is `{revision}`. Each count comes from the saved IFC solid-intersection certificate in that building’s delivery. The tolerance is 1 mm³ of shared steel. Bearing and end-fin support holds also require a design decision.","",
             f"The previous issue had {total('before'):,} intersecting member pairs. The reissue has {total('after'):,}. "
             f"{total('cleared'):,} previous pairs cleared and {total('added'):,} new pairs appeared. Of the pairs present in both issues, "
             f"{total('smaller'):,} lost overlap volume and {total('larger'):,} gained it. Every remaining pair keeps its two member marks and measured overlap in the building certificate.","",
             "| Building | Previous | Current | Cleared | Added | Smaller | Larger | Bearing holds | Fin support holds | Member fit |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for r in rows:
        case = r["id"]
        cells = [f"[{case}](deliveries/{case}.zip)"] + [f"{r[k]:,}" for k in ("before","after","cleared","added","smaller","larger","held_for_bearing","held_for_fin_support")] + [r["member_status"]]
        lines.append("| "+" | ".join(cells)+" |")
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("previous","current","out"):
        cli.add_argument("--"+key,required=True,type=Path)
    cli.add_argument("--previous-revision",required=True)
    cli.add_argument("--require-no-new-pairs",action="store_true")
    args = cli.parse_args()
    rows = compare(args.previous,args.current)
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"coordination-reissue.json").write_text(json.dumps({"previous_revision":args.previous_revision,"cases":rows},indent=2)+"\n",encoding="utf8")
    (args.out/"coordination-reissue.md").write_text(report(rows,args.previous_revision),encoding="utf8")
    print(f"Compared {len(rows)} buildings, {sum(r['before'] for r in rows):,} to {sum(r['after'] for r in rows):,} solid intersections")
    raise SystemExit(1 if args.require_no_new_pairs and any(r["added"] for r in rows) else 0)
