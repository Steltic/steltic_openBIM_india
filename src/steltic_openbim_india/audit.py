"""Detached certificate for a saved design handoff, PDF, sheet register and IFC4."""
import argparse
from collections import Counter
import gzip
import csv
import hashlib
import json
from pathlib import Path

from .audit_ifc import audit_ifc
from .audit_pdf import audit_pdf
from .model import delegated, open_joint, selection_findings


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def audit(handoff, delivery):
    handoff, folder = Path(handoff), Path(delivery)
    raw = gzip.decompress(handoff.read_bytes()) if handoff.suffix.lower()==".gz" else handoff.read_bytes()
    source = json.loads(raw)
    hashes = {"handoff.json": hashlib.sha256(raw).hexdigest()}
    del raw
    counts, findings = Counter(), []
    def expect(passed, check, subject):
        if not passed:
            counts[check] += 1
            if len(findings)<100:
                findings.append({"check":check, "subject":str(subject)})
    paths = {name:folder/name for name in ("model.ifc","drawings.pdf","drawing_register.json")}
    for name,p in paths.items():
        expect(p.is_file(),"artifact exists",name)
        if p.is_file():
            hashes[name] = digest(p)
    details = {}
    def examine(label, check):
        try:
            details[label] = check()
        except Exception as error:
            expect(False, label + " read-back", f"{type(error).__name__}: {error}")
    if paths["model.ifc"].is_file():
        examine("ifc", lambda: audit_ifc(source,paths["model.ifc"],hashes["handoff.json"],expect))
    if paths["drawing_register.json"].is_file() and paths["drawings.pdf"].is_file():
        def pdf():
            register = json.loads(paths["drawing_register.json"].read_text(encoding="utf-8"))
            for field,name in [("source_sha256","handoff.json"),("drawings_pdf_sha256","drawings.pdf"),("model_ifc_sha256","model.ifc")]:
                expect(register.get(field)==hashes.get(name),"revision binding",name)
            details["declared_design_status"]=register.get("design_status")
            details["separation_joints"]=register.get("separation_joints",[])
            details["interunit_plate_clashes"]=register.get("interunit_plate_clashes",[])
            details["bolt_plate_fit"]=register.get("bolt_plate_fit",{})
            if register.get("drawing_set")=="compact":
                from .audit_design_sheets import audit_design_sheets
                index=folder/"connection_locations.csv"
                expect(index.is_file(),"artifact exists",index.name)
                if index.is_file():
                    hashes[index.name]=digest(index)
                    expect(register.get("connection_index_sha256")==hashes[index.name],"revision binding",index.name)
                return audit_design_sheets(source,paths["drawings.pdf"],register,expect)
            return audit_pdf(source,paths["drawings.pdf"],register,expect)
        examine("pdf",pdf)
    checks = Counter(r.get("status","review") for r in source.get("checks", []))
    unresolved_joints = sum(open_joint(c) for c in source.get("connections",[]))
    delegated_joints = sum(delegated(c) for c in source.get("connections",[]))
    rows_checked, rows_bound, mismatches = selection_findings(source)
    for row in mismatches:
        expect(False, "connection parts agree with the typed selection", f"{row['connection']}/{row['role']}/{row['field']}")
    selections = {"status": "fail" if mismatches else "pass" if rows_bound else "not supplied",
                  "rows": rows_checked, "part_bound_rows": rows_bound, "mismatches": mismatches[:50]}
    ifc=details.get("ifc",{})
    gap_states={x.get("status","review") for x in ifc.get("separation_joints",[])}
    states=set(checks) | gap_states | {source["project"].get("design_status","pass")}
    states.add(ifc.get("bolt_plate_fit",{}).get("status","review"))
    design = "fail" if "fail" in states or ifc.get("interunit_horizontal_plate_overlaps") else "review" if (
        not checks or "review" in states or not source.get("connections") or unresolved_joints) else "pass"
    if "pdf" in details and ifc:
        expect(details["declared_design_status"]==ifc.get("declared_design_status")==design, "drawing/IFC engineering status",source["project"]["id"])
        expect(details.get("separation_joints")==ifc.get("separation_joints"),"drawing/IFC separation schedule",source["project"]["id"])
        expect(details.get("interunit_plate_clashes")==ifc.get("declared_plate_clashes"),"drawing/IFC clash schedule",source["project"]["id"])
        expect(details.get("bolt_plate_fit")==ifc.get("bolt_plate_fit"),"drawing/IFC bolt fit schedule",source["project"]["id"])
    member_fit=ifc.get("member_intersections",{}).get("status","unverified")
    if ifc.get("end_fits_held_for_bearings") or ifc.get("end_fits_held_for_fin_support"):
        member_fit="hold"
    if any(row["status"]=="open" for row in ifc.get("declared_fit_contacts",[])):
        member_fit="hold"
    clash_index=folder/"member_intersections.csv"
    if clash_index.exists() and ifc:
        roles={r["id"]:r["role"] for r in source["members"]}
        expected=ifc["member_intersections"]["pairs"]
        with clash_index.open(encoding="utf8",newline="") as stream:
            rows=list(csv.DictReader(stream))
        actual=[(r.get("first_member"),r.get("first_role"),r.get("second_member"),r.get("second_role"),
                 r.get("intersection_mm3"),r.get("overlap_thickness_mm")) for r in rows]
        expect(actual==[(a,roles[a],b,roles[b],str(v),str(t)) for a,b,v,t in expected],"saved member intersections",clash_index.name)
        hashes[clash_index.name]=digest(clash_index)
    return {"certificate_version":"1.1", "project":source["project"]["id"], "artifact_status":"fail" if counts else "pass",
            "member_coordination":member_fit, "member_issue_hold":bool(counts) or member_fit!="clear",
            "design_status":design, "source_check_counts":dict(checks), "located_joints_without_parts":unresolved_joints,
            "delegated_joints":delegated_joints, "connection_selections":selections,
            "scope":"Source-to-output agreement. Design status summarizes supplied checks and outstanding connection geometry; "
                    "joints the design delegates to the fabricator are not outstanding. "
                    "Acceptance against the building brief is recorded separately in the case validation.",
            "sha256":hashes, "readback":details, "finding_counts":dict(counts), "findings":findings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handoff",type=Path)
    parser.add_argument("delivery",type=Path)
    args = parser.parse_args()
    report = audit(args.handoff,args.delivery)
    (args.delivery/"certificate.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(f"{report['project']}: artifacts {report['artifact_status']}, design {report['design_status']}, member coordination {report['member_coordination']}")
    return int(report["member_issue_hold"])


if __name__=="__main__":
    raise SystemExit(main())
