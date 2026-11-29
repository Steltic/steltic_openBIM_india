"""Regenerate an example IFC and independently certify it alongside its approved PDF."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from steltic_openbim_india.audit import audit
from steltic_openbim_india.delivery import coordination_inputs, file_digest, write_json
from steltic_openbim_india.ifc import write_ifc
from steltic_openbim_india.model import handoff_digest, load


def reissue(handoff, output, validation, case):
    source, fingerprint = load(handoff)
    hashes = case["sha256"]
    if fingerprint != hashes["handoff.json"]:
        raise ValueError("The approved drawings and the current handoff describe different revisions")
    archive = validation/case["archive"]
    if file_digest(archive) != case["archive_sha256"]:
        raise ValueError("The approved drawing archive has changed")
    if output.exists():
        raise ValueError(f"IFC reissue needs a new revision directory: {output}")
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp)/"delivery"
        stage.mkdir()
        with ZipFile(archive) as issued:
            for name in ("drawings.pdf","drawing_register.json"):
                with issued.open(name) as src,(stage/name).open("wb") as dst:
                    shutil.copyfileobj(src,dst)
                if file_digest(stage/name) != hashes[name]:
                    raise ValueError(f"{name} differs from the approved issue")
        register = json.loads((stage/"drawing_register.json").read_bytes())
        if register["source_sha256"] != fingerprint or register["drawings_pdf_sha256"] != hashes["drawings.pdf"]:
            raise ValueError("The approved PDF is not bound to this handoff")
        write_ifc(source,fingerprint,stage/"model.ifc",*coordination_inputs(source))
        del source
        register["model_ifc_sha256"] = file_digest(stage/"model.ifc")
        write_json(stage/"drawing_register.json",register)
        result = audit(handoff,stage)
        write_json(stage/"certificate.json",result)
        if handoff_digest(handoff) != fingerprint:
            raise ValueError("Source handoff changed during IFC reissue")
        stage.rename(output)
    return result
