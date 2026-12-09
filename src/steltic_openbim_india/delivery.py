"""Create a complete, source-bound delivery in a fresh or empty directory."""

import hashlib
import gc
import json
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from .drawings import write_drawings
from .composite import clearances, plate_clashes
from .bolt_fit import from_source as check_bolts
from .ifc import write_ifc
from .model import handoff_digest, load, verify_source_files


def file_digest(file):
    digest = hashlib.sha256()
    with Path(file).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def coordination_inputs(data):
    clashes = plate_clashes(data)
    return clearances(data, clashes), clashes, check_bolts(data)


def deliver(handoff, output, *, candidate_only=False, source_root=None, compact=False):
    """Generate candidates, independently check by default and publish the exact checked bytes."""
    handoff, output = Path(handoff), Path(output)
    data, digest = load(handoff)
    if source_root is not None:
        verify_source_files(data, source_root)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"Delivery directory must be new or empty: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".steltic-india-", dir=output.parent) as temporary:
        stage = Path(temporary) / "delivery"
        stage.mkdir()
        gaps, clashes, bolt_fit = coordination_inputs(data)
        write_ifc(data, digest, stage / "model.ifc",gaps,clashes,bolt_fit)
        writer = write_drawings
        if compact:
            from .design_sheets import write_design_drawings
            writer = write_design_drawings
        register = writer(data, digest, stage / "drawings.pdf",gaps,clashes,bolt_fit,model_path=stage/"model.ifc")
        register["drawings_pdf_sha256"] = file_digest(stage / "drawings.pdf")
        register["model_ifc_sha256"] = file_digest(stage / "model.ifc")
        if compact:
            register["connection_index_sha256"] = file_digest(stage/"connection_locations.csv")
        write_json(stage / "drawing_register.json", register)
        identity=data["project"]["id"]
        sheet_count=len(register["sheets"])
        roles={m["id"]:m["role"] for m in data["members"]} if compact else {}
        evidence={"source_evidence":data.get("source_evidence")}
        del data,register,gaps,clashes,bolt_fit
        gc.collect()
        if candidate_only:
            result = {"project_id":identity, "artifact_status":"candidate","sheets":sheet_count}
        else:
            from .audit import audit
            result = audit(handoff, stage)
            if compact and "ifc" in result["readback"]:
                pairs=result["readback"]["ifc"]["member_intersections"]["pairs"]
                index=stage/"member_intersections.csv"
                with index.open("w",encoding="utf-8",newline="") as stream:
                    out=csv.writer(stream)
                    out.writerow(("first_member","first_role","second_member","second_role","intersection_mm3",
                                  "overlap_thickness_mm"))
                    for a,b,volume,thickness in pairs:
                        out.writerow((a,roles[a],b,roles[b],volume,thickness))
                result["sha256"][index.name]=file_digest(index)
            write_json(stage / "certificate.json", result)
        # Fail on input replacement even if the caller only asked for rendering.
        current=handoff_digest(handoff)
        if current != digest:
            raise ValueError("Source handoff changed during delivery")
        if source_root is not None:
            verify_source_files(evidence,source_root)
        if output.exists():
            output.rmdir()
        stage.rename(output)
    return result
