"""Build a cPanel upload from verified India publication files and the existing landing page."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from scene import digest


DOWNLOADS = PurePosixPath("solutions_india/openbim/downloads")


class SiteLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in ("href","src") and value:
                target = urlsplit(value)
                if not (target.netloc or target.scheme) and target.path:
                    self.urls.add(unquote(target.path))


def verify_links(stage, home, paths):
    for name in ("india.html", *(p for p in paths if p.endswith(".html"))):
        text = (home if name == "india.html" else stage/name).read_text("utf8")
        links = SiteLinks()
        links.feed(text)
        for target in links.urls:
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(name),target)).lstrip("/")
            if name == "india.html" and not dest.startswith(("solutions_india/hr/","solutions_india/cfs/","solutions_india/openbim/")):
                continue  # The landing page also links other countries and site-wide resources.
            if dest != "india.html" and dest not in paths:
                raise ValueError(f"{name}: missing local link {target}")


def download_paths(case):
    folder = DOWNLOADS / case["id"]
    return folder / "drawings-and-ifc.zip", folder / "design.zip"


def add_file(archive, name, source, stamp=(2000, 1, 1, 0, 0, 0)):
    item = ZipInfo(str(name), stamp)
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    item.compress_type = ZIP_STORED if source.suffix in {".zip",".gz"} else ZIP_DEFLATED
    with source.open("rb") as reader, archive.open(item, "w", force_zip64=True) as writer:
        copyfileobj(reader, writer, 1 << 20)


def case_downloads(validation, case, stage):
    from shutil import copyfile
    model_zip, design_zip = download_paths(case)
    source = validation / case["archive"]
    if digest(source) != case["archive_sha256"]:
        raise ValueError(f"{case['id']}: changed building delivery")
    (stage / model_zip).parent.mkdir(parents=True, exist_ok=True)
    copyfile(source, stage / model_zip)
    handoff = validation / case["handoff"]
    with (gzip.open(handoff,"rb") if handoff.suffix == ".gz" else handoff.open("rb")) as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest() != case["sha256"]["handoff.json"]:
            raise ValueError(f"{case['id']}: changed design handoff")
    evidence = validation / case["native_evidence"]
    if json.loads(evidence.read_bytes())["handoff_sha256"] != case["sha256"]["handoff.json"]:
        raise ValueError(f"{case['id']}: stale design evidence")
    evidence_download = design_zip.parent/"native-evidence.json"
    copyfile(evidence, stage/evidence_download)
    inputs = sorted([case["handoff"], case["native_evidence"], *case["supplements"]])
    case_dir = evidence.parent.resolve()
    with ZipFile(stage / design_zip, "w") as archive:
        for rel in inputs:
            p = validation / rel
            if p.resolve().parent != case_dir or p.suffix.lower() not in {".json", ".gz", ".csv", ".pdf", ".md"}:
                raise ValueError(f"Unexpected case design attachment {rel}")
            add_file(archive, p.name, p)
        for recipe in sorted(case_dir.parent.iterdir()):
            if recipe.is_file() and (recipe.suffix == ".py" or recipe.name in {"README.md","engineering-review.md","wall-reissue.md","wall-weight-check.md"} or
                                     recipe.suffix in {".csv",".json"} and recipe.name != "replay-results.json"):
                add_file(archive, "reproduction/"+recipe.name, recipe)
    return {model_zip, design_zip, evidence_download}


def pack(stage, landing, target):
    publication = json.loads((stage / "publication.json").read_bytes())
    files = {r["path"]: r["sha256"] for r in publication["files"]}
    if len(files) != len(publication["files"]):
        raise ValueError("Duplicate publication paths")
    on_disk = {p.relative_to(stage).as_posix() for p in (stage/"solutions_india").rglob("*") if p.is_file()}
    if on_disk != files.keys():
        raise ValueError("The upload stage differs from the declared file inventory")
    index = json.loads((stage / "solutions_india/openbim/reissue.json").read_bytes())
    expected = {f"IN_{prefix}Ex{number}" for prefix,total in (("",21),("CFS_",15)) for number in range(1,total+1)}
    if len(index["cases"]) != 36 or {r["id"] for r in index["cases"]} != expected:
        raise ValueError("Incomplete India reissue")
    for case in index["cases"]:
        for key in ("delivery","design"):
            if files[case[key]] != case[key + "_sha256"]:
                raise ValueError(f"{case['id']}: stale download")
        with ZipFile(stage / case["delivery"]) as archive:
            if set(archive.namelist()) != {"model.ifc","drawings.pdf","drawing_register.json","certificate.json"}:
                raise ValueError(f"{case['id']}: incomplete delivery")
            cert = json.loads(archive.read("certificate.json"))
            for key in ("drawings.pdf","model.ifc","drawing_register.json"):
                with archive.open(key) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != cert["sha256"][key]:
                        raise ValueError(f"{case['id']}: checked bytes changed in {key}")
            if (cert["sha256"]["handoff.json"] != case["handoff_sha256"] or
                    cert["member_coordination"] != case["member_coordination"] or
                    cert["readback"]["ifc"]["member_intersections"]["pair_count"] != case["member_pairs"]):
                raise ValueError(f"{case['id']}: certificate or source differs from reissue register")
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp((stage/"publication.json").stat().st_mtime,timezone.utc).timetuple()[:6]
    with TemporaryDirectory(dir=target.parent) as temporary:
        scratch = Path(temporary)
        html = landing.read_text("utf-8")
        from html import escape
        html, matches = re.subn(r"(<span data-india-design-revision>).*?(</span>)",
                                lambda m:m[1]+'<a href="solutions_india/openbim/reissue.html">'
                                         +escape(publication["revision"])+'</a>'+m[2], html)
        if matches != 1:
            raise ValueError("Expected one India design revision on the original landing page")
        home = scratch / "india.html"
        home.write_text(html, encoding="utf-8", newline="\n")
        verify_links(stage,home,files)
        out = scratch / "upload.zip"
        with ZipFile(out, "w") as archive:
            add_file(archive, "india.html", home, stamp)
            for name, expected_hash in sorted(files.items()):
                parts = PurePosixPath(name).parts
                if not parts or parts[0] != "solutions_india" or ".." in parts or "\\" in name:
                    raise ValueError(f"Invalid site path {name}")
                source = stage / name
                if digest(source) != expected_hash:
                    raise ValueError(f"Changed publication asset {name}")
                add_file(archive, name, source, stamp)
        with ZipFile(out) as archive:
            if archive.testzip() or len(archive.namelist()) != len(files)+1:
                raise ValueError("Upload ZIP failed readback")
        out.replace(target)
    print(f"Verified {len(files)+1} upload files for 36 buildings, SHA-256 {digest(target)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stage", "landing", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    pack(args.stage, args.landing, args.output)
