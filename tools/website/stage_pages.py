"""Prepare public calculation reports and physical/analytical views at the existing site routes."""

import argparse
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import subprocess
from string import Template
import tarfile
from urllib.parse import urlsplit, unquote

from scene import digest
from upload_package import case_downloads, download_paths
from verify_analysis import verify_analysis


HERE = Path(__file__).resolve().parent
ASSET = PurePosixPath("solutions_india/openbim")
REPO = "https://github.com/Steltic/steltic_openBIM_india"
MATHJAX_TGZ = "1b9c0a1c44df864e915690558e72adb9cc5203360daefd385084ced3b6c64c09"
DOWNLOAD_FIELDS = ("std", "reactions", "bom", "anchors")
ASSET_NAMES = {"model.std", "design/anchor_bolt_plan.svg", "design/bom.csv", "design/reactions.csv"}
HR_TITLES = (
    "Factory portal shed, Bengaluru",
    "Multi-span logistics warehouse, Bhiwandi",
    "Crane shed, Nagpur",
    "Fulfilment warehouse, Farrukhnagar",
    "Rooftop solar retrofit, Bengaluru",
    "Warehouse and storage mezzanine, Hyderabad",
    "Industrial crane bay, Visakhapatnam",
    "Industrial portal shed, Chennai",
    "Warehouse and lean-to office, Shimla",
    "Retail hall, Indore",
    "Office and workshop, Jaipur",
    "Three-wing school, Chandigarh",
    "Five-storey office, New Delhi",
    "Eight-storey hospital, Kolkata",
    "Stepped office, Pune",
    "Nine-storey office, Mumbai",
    "Laboratory and office, Ahmedabad",
    "Podium office, Kochi",
    "Residential towers, Guwahati",
    "Eighteen-storey office tower, Noida",
    "Angle-truss shed, Hosur",
)


def read(path):
    return json.loads(path.read_bytes())


def relative(target, parent):
    return posixpath.relpath(str(target), str(parent))


def write(target, text):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf8", newline="\n")


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.relative = set()

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k not in ("href", "src") or not v:
                continue
            link = urlsplit(v)
            if link.netloc or link.scheme in ("http", "https", "data", "mailto") or not link.path:
                continue
            name = unquote(link.path)
            if (
                ".." in PurePosixPath(name).parts
                or name.startswith(("/", "\\"))
                or "\\" in name
                or link.scheme
            ):
                raise ValueError(f"Unexpected native dependency: {v}")
            self.relative.add(name)


def allowed_asset(name):
    parts = PurePosixPath(name).parts
    return (
        name in ASSET_NAMES
        or len(parts) == 2
        and parts[0] == "figs"
        and PurePosixPath(name).suffix.lower() in {".png", ".jpg", ".jpeg", ".svg", ".webp"}
    )


def runtime(args):
    root = args.stage / ASSET
    for name in ("model.js", "model.css", "report.css"):
        copy(HERE / name, root / name)
    if digest(args.mathjax) != MATHJAX_TGZ:
        raise ValueError("Use the published npm archive mathjax-3.2.2.tgz")
    with tarfile.open(args.mathjax, "r:gz") as package:
        for key, dest in [
            ("package/es5/tex-svg-full.js", "tex-svg-full.js"),
            ("package/LICENSE", "LICENSE.txt"),
        ]:
            target = root / "mathjax" / dest
            target.parent.mkdir(exist_ok=True)
            with package.extractfile(key) as source, target.open("wb") as stream:
                shutil.copyfileobj(source, stream)
    copy(args.validation / "hr/IN_Ex5/solar-installer-note.pdf", root / "solar-installer-note.pdf")
    return {
        ASSET / name
        for name in (
            "model.js",
            "model.css",
            "report.css",
            "mathjax/tex-svg-full.js",
            "mathjax/LICENSE.txt",
            "solar-installer-note.pdf",
        )
    }


def release_revision(directory, revision=None):
    if revision is None:
        revision = subprocess.check_output(
            ["git", "-C", str(directory), "log", "-1", "--format=%H", "--", "acceptance.json"], text=True
        ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Specify the published India commit with --validation-revision")
    return revision


def archive_url(case, revision):
    return f"https://raw.githubusercontent.com/Steltic/steltic_openBIM_india/{revision}/validation/{case['archive']}"


def notes(case, unit, validation):
    identity = case["id"]
    if identity == "IN_Ex12" and unit == "Gym":
        yield "The native serviceability review flags footfall vibration. Confirm which occupied floor and supporting members are in scope before closing that item for the gym."
    if identity == "IN_Ex21":
        yield "The 18 longitudinal CHS 168.3 × 8 ties are each 6 m long. Their native analysis force is zero. Verify the required restraint force and its transfer into the supporting connections."
    if (identity == "IN_Ex12" and unit == "Link") or identity in ("IN_Ex16", "IN_Ex18"):
        thickness = 500 if identity == "IN_Ex18" else 470
        yield f"The modeled fixed bases rely on {thickness} mm finished weldments, qualified full-depth welds and 40 anchors. Confirm the 4.5 m embedment, anchor-group resistance, pedestal, grout and foundation capacity before crediting base fixity."
    if identity == "IN_Ex15":
        yield "The issued Pune design includes a companion run with 100% of the imposed floor loads across the stepped column stacks."
    for joint in case["measured_joints"]:
        yield f"The complete-building IFC records {joint['ifc_gap_mm']:g} mm clear at separation joint {joint['id']}. The two sides are independent structural units."
    yield from case.get("reissued_connection_checks", [])
    if case.get("source_decision"):
        yield case["source_decision"]
    folder = (validation/case["native_evidence"]).parent
    for name, total, label in (("wall-guides.json","stud_ends","nonbearing stud ends"),
                               ("girt-clips.json","girt_ends","girt ends")):
        if (folder/name).is_file():
            detail = read(folder/name)
            if detail["fitted"]:
                yield f"The reissued connection schedule fits {detail['fitted']:,} of {detail[total]:,} {label} to verified receiving steel. The design ZIP records the fittings and the reasons for each remaining hold."
    weight_path = folder/"wall-weight-result.json"
    if weight_path.is_file():
        weight = read(weight_path)
        if weight["case"] != identity or weight["issued_handoff_sha256"] != case["sha256"]["handoff.json"]:
            raise ValueError(f"{identity}: the wall hardware load check refers to a different handoff")
        passed = (weight["passed_native_and_frozen_section_gates"] and weight["whole_building_weight_covers_hardware"]
                  and weight["clip_root_gravity"]["passed"] and weight["additional_span_checks"]["passed"])
        decision = "passed with the issued sections" if passed else "requires engineering review"
        yield (f"The supplementary gravity and seismic check includes the full {weight['gross_added_kN']:.3f} kN "
               f"of new wall hardware and {decision}. The maximum clip-root demand/capacity ratio including "
               f"self-weight is {weight['clip_root_gravity']['max_ratio']:.3f}.")
        governing = weight["supplemental_governing"]
        cold_formed = governing["cfs_members"]
        if cold_formed["ratio"] is not None and .99995 <= cold_formed["ratio"] <= 1:
            yield (f"The native check for {cold_formed['id']} is at its displayed limit "
                   f"(D/C {cold_formed['ratio']:.4f}). The primary-frame member check in this load run reaches "
                   f"D/C {governing['primary_members']['ratio']:.4f}.")
        yield weight["local_external_action"]
    fly_path = folder/"solar-fly-stay-review.json"
    if fly_path.is_file():
        fly = read(fly_path)
        if (fly["replacement"]["ifc_sha256"] != case["sha256"]["model.ifc"] or
                fly["replacement"]["handoff_sha256"] != case["sha256"]["handoff.json"] or
                fly["register_sha256"] != digest(folder/fly["register"])):
            raise ValueError(f"{identity}: the fly-stay hold refers to a different model or register")
        yield (f"Installation hold at {fly['affected_stays']} rafter fly stays. Their intersections with the replacement "
               "purlins increased. The native two-bolt check assumes an 8 mm receiving plate. The modeled purlin flange "
               "is 3 mm thick. Keep the affected stays in place until the engineer approves the toe connections and "
               "temporary restraint. The installer note and the CSV in the design ZIP identify the affected work.")
    if identity in ("IN_Ex11", "IN_Ex20"):
        fins = read(validation/case["native_evidence"]).get("fin_end_details",{}).get("installed",[])
        if fins:
            yield f"The building includes {len(fins)} relocated fin-plate connections. {sum(bool(f['relief']) for f in fins)} include a checked flange cut. The native design evidence lists the member marks, receiving faces, weld demands and net-section checks."


def solar_decision(pv):
    retrofit = pv.get("retrofit")
    if retrofit:
        dc = retrofit["max_purlin_dc"]
        passed = (retrofit["native_status"].lower() in ("complete","pass") and
                  not retrofit["failing_purlins"] and dc <= 1 and retrofit["support_check_max_dc"] <= 1)
        label = "Retrofit PV purlin check passes" if passed else "Retrofit PV purlin check requires review"
        return f"{label} · D/C {dc:.3f}"
    return "Proposed PV purlin check fails"


def site_decision(case):
    if case["coordination"] == "fail":
        return "Building design check failed"
    if case.get("member_coordination") == "hold":
        return f"IFC coordination hold · {case['member_pairs']:,} intersecting pairs"
    return "Building coordination checks passed" if case["coordination"] == "pass" else "Building coordination requires review"


def report_header(case, row, destination, directory, val, companion, revision, bundled=False):
    unit = row["unit"]
    module = case["module"].lower()

    def link(path):
        return escape(relative(path, directory), quote=True)

    panel = case["coordination"]
    proof = f"{REPO}/blob/{revision}/validation"
    title = site_decision(case)
    sections = []
    if companion:
        sections.append(
            "This companion report covers the hot-rolled lateral frame within the cold-formed building."
        )
    else:
        sections.append(f"The native calculation records this structural unit as {case['native'][unit]}.")
    if case["id"] == "IN_Ex5":
        pv = read(val / "hr/IN_Ex5/solar-capacity.json")
        title = solar_decision(pv)
        sections.append(f"The array applies {pv['covered_load_kNm2']:g} kN/m² to 75% of the roof. The primary frame includes an area-averaged PV load of {pv['average_frame_load_kNm2']:g} kN/m².")
        if pv.get("retrofit"):
            original, current = pv["as_built"], pv["retrofit"]
            sections.append(f"The as-built {original['section']} reached D/C {original['max_purlin_dc']:.3f}. The retrofit uses {current['section']} on {current['replaced_purlins']} spans, including {current['covered_purlins']} with array tributaries. The maximum purlin D/C is {current['max_purlin_dc']:.3f}. The maximum support-check D/C is {current['support_check_max_dc']:.3f}.")
            if "as_modelled_70mm_with_pv_dc" in original:
                sections.append(f"At the modeled 70 mm seat, the as-built section reached D/C {original['as_modelled_70mm_with_pv_dc']:.3f} under the specified PV load.")
        elif panel == "fail":
            failure = next(c for c in case["outstanding_checks"] if c["status"] == "fail")
            title += f" · D/C {failure['utilization']:.3f}"
            sections.append(f"{pv['proposed_failure_count']} as-built purlins exceed their IS 801 limit. The last passing uniform-load trial was {pv['last_passing_kNm2']:g} kN/m² and the first failing trial was {pv['first_failing_kNm2']:g} kN/m².")
    sections.extend(notes(case, unit, val))
    if case.get("member_coordination") == "hold":
        sections.append(f"The IFC is on coordination hold with {case['member_pairs']:,} intersecting member pairs. The certificate in the download lists their marks and overlap volumes.")
    delta = case.get("coordination_delta")
    if delta:
        sections.append(f"Compared with the previous IFC, {delta['cleared']:,} member pairs cleared and {delta['added']:,} new pairs intersect. {delta['held_for_bearing']:,} proposed end cuts were withheld to preserve bearing and {delta['held_for_fin_support']:,} lack a verified fin receiving face.")
        if delta["larger"]:
            sections.append(f"{delta['larger']:,} previously intersecting pairs now share more steel volume. These interfaces require redetailing before installation.")
        if delta["outstanding_role_pairs"]:
            group = delta["outstanding_role_pairs"][0]
            a,b = group["example"]["members"]
            sections.append(f"The most frequent open interface is {' / '.join(group['roles'])}, with {group['pairs']:,} pairs. Inspect {a} and {b} in the IFC for the largest overlap in that group.")
        coincident = [g for g in delta["outstanding_role_pairs"] if g.get("coincident_worklines")]
        if coincident:
            length = max((g["longest_coincident"] for g in coincident),key=lambda e:e["workline_mm"])
            a,b = length["members"]
            sections.append(f"{sum(g['coincident_worklines'] for g in coincident):,} intersecting pairs also share both workline endpoints. {a} and {b} share a {length['workline_mm']/1000:g} m workline. Their connection set-out requires a design decision.")
    engineering = "".join(f"<p>{escape(s)}</p>" for s in sections)
    model_zip, design_zip = download_paths(case)
    download = link(model_zip) if bundled else escape(archive_url(case, revision), quote=True)
    links = [
        f'<a class="current-model" href="{link(destination / "viewer_3d.html")}">Physical model</a>',
        f'<a href="{link(destination / "analysis.html")}">Analytical view</a>',
    ]
    if companion:
        links.append(f'<a href="{link(destination / "report.html")}">Parent design report</a>')
    links.append(f'<a href="{download}">Download IFC and {case["sheets"]:,} drawing sheets (ZIP)</a>')
    if bundled:
        links.append(f'<a href="{link(design_zip)}">Design handoff, evidence and checks (ZIP)</a>')
    if case["id"] == "IN_Ex5":
        links.append(
            f'<a href="{link(ASSET / "solar-installer-note.pdf")}">PV assessment for the installer (PDF)</a>'
        )
    evidence_url = link(design_zip.parent/"native-evidence.json") if bundled else f'{proof}/{case["native_evidence"]}'
    links.append(f'<a href="{evidence_url}">Design evidence</a>')
    out = case["outstanding_checks"]
    items = "".join(
        f'<li><strong>{escape(v["status"].capitalize())}</strong> · {escape(v["description"].replace("supplier and foundation EOR", "the supplier and the engineer responsible for the foundations"))}'
        + (f' · D/C {v["utilization"]:.3f}' if isinstance(v.get("utilization"), (int, float)) else "")
        + "</li>"
        for v in out
    )
    assumptions = "".join(f"<li>{escape(a)}</li>" for a in case["declared_assumptions"])
    joints = case["located_joints_without_parts"]
    counts = case["design_check_counts"]
    summary = ", ".join(
        f"{counts[k]} {label}"
        for k, label in [("pass", "passed"), ("review", "for review"), ("fail", "failed")]
        if counts.get(k)
    )
    return (
        f'<section id="coordination" class="publication {panel}" data-design-status="{panel}" data-member-status="{case.get("member_coordination","unverified")}" aria-label="Issued design and building coordination"><h2>{escape(title)}</h2>{engineering}'
        f'<p class="minor">Whole-building coordination checks: {summary}. Connections awaiting shop geometry: {joints:,}.</p><nav>{"".join(links)}</nav>'
        f"<details><summary>Open checks and assumptions for the whole building</summary><ul>{items}</ul><h3>Design assumptions</h3><ul>{assumptions}</ul></details>"
        f'<p class="minor">{escape(case["id"])} · {escape(unit)} · <a href="{proof}/{module}/README.md">Reproduce the native calculation</a></p></section>'
    )


def prepare_report(args, case, row, src, dest, parent, companion=False):
    native = (src / "report.html").read_text("utf8")
    written = {dest / "report.html"}
    parser = Links()
    parser.feed(native)
    parser.close()
    for path in parser.relative:
        if allowed_asset(path):
            copy(src / path, args.stage / dest / path)
            written.add(dest / path)
        elif path in {"report.html", "viewer_3d.html"}:
            continue
        elif (
            not companion
            and row.get("native_lateral_folder")
            and path
            == relative(PurePosixPath(row["native_lateral_folder"]) / "report.html", row["native_folder"])
        ):
            continue
        else:
            raise ValueError(f"Unexpected native report attachment: {src.name}/{path}")
    assets = relative(ASSET, dest)
    native = native.replace(
        "https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js", assets + "/mathjax/tex-svg-full.js"
    )
    native = native.replace(
        "</head>",
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="{assets}/report.css"></head>',
        1,
    )
    # Retain every native technical table, numerical result and activity-log entry.
    label = "Native lateral-frame calculation" if companion else "Native calculation"
    native = native.replace("Design status: COMPLETE", label + ": COMPLETE").replace(
        "Design status: <b>COMPLETE", label + ": <b>COMPLETE"
    )
    native = native.replace("<b>Headline:</b>", "<b>Native member checks:</b>", 1)
    old = " not found -- write the building&#x27;s cfg (including any custom_build) to FIRST and keep it; the saved OpenSees model must be reproducible and editable for later studies."
    family = case["module"].lower()
    native = native.replace(
        old,
        f'The per-job editable input file was absent in the native check. The versioned input recipe and replay procedure are available in the <a href="{REPO}/blob/{args.validation_revision}/validation/{family}/README.md">design reproduction guide</a>.',
    )
    content, n = re.subn(
        r"</h1>",
        lambda m: m.group() + report_header(case, row, parent, dest, args.validation, companion, args.validation_revision, args.bundle_deliveries),
        native,
        count=1,
        flags=re.I,
    )
    if n != 1:
        raise ValueError("Expected one report heading")
    if case["coordination"] == "fail":
        content = content.replace("<title>", "<title>Design check failed · ", 1)
    write(args.stage / dest / "report.html", content)
    return written


def redirect(target, parent):
    url = escape(relative(target, parent), quote=True)
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Current frame calculation · Steltic India</title><meta http-equiv="refresh" content="0;url={url}"><a href="{url}">Open the current frame calculation</a></html>\n'


def analytical_page(source, target, parent_link, case, pv=None, native_job=None):
    if native_job is not None:
        verify_analysis(source,native_job)
    content = source.read_bytes().decode("utf8")
    nav = (
        f'<nav class="publication-links" aria-label="Example documents"><a href="{parent_link}">Physical model</a>'
        ' · <a href="report.html">Design report</a>'
    )
    if pv:
        nav += f'<br><a class="pv-decision" href="report.html#coordination">{escape(solar_decision(pv))}</a>'
    nav += "</nav>"
    is_portal = case["id"] == "IN_CFS_Ex3"
    anchor = "</header>" if is_portal else '<div class="modelline" id="modelLine"></div>'
    if content.count(anchor) != 1:
        raise ValueError(f"Unexpected analytical viewer navigation layout: {source.name}")
    color = "#175b57" if is_portal else "#aadaea"
    meta = f'<meta name="steltic-native-viewer-sha256" content="{digest(source)}">'
    css = f"<style>.publication-links{{font:600 12px/1.6 system-ui,sans-serif;margin:5px 0}}.publication-links a{{color:{color}}}.publication-links .pv-decision{{color:#ffd1a5}}</style>"
    if 'name="viewport"' not in content and "name='viewport'" not in content:
        meta += '<meta name="viewport" content="width=device-width,initial-scale=1">'
    content = content.replace("</head>", meta + css + "</head>", 1)
    content = content.replace(anchor, nav + anchor if is_portal else anchor + nav, 1)
    # Keep the native embedded scripts, including their line endings, byte-identical.
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content.encode("utf8"))


def validate_route(row, family):
    paths = {
        k: PurePosixPath(v) for k, v in row.items() if k.endswith("folder") or k in ("report", "viewer")
    }
    for k, path in paths.items():
        if str(path) != row[k] or not all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", bit) for bit in path.parts
        ):
            raise ValueError(f"Invalid public path in route map: {row[k]}")
    dest = paths["public_folder"]
    source = paths["native_folder"]
    if (
        dest.parts[:2] != ("solutions_india", family.lower())
        or len(dest.parts) < 3
        or source.parts[:2] != (family, row["id"])
    ):
        raise ValueError("Unexpected website or native directory")
    if paths["report"] != dest / "report.html" or paths["viewer"] != dest / "viewer_3d.html":
        raise ValueError("The public report and viewer must belong to the same structural unit")
    if "native_lateral_folder" in paths:
        for k, base in [
            ("native_lateral_folder", source),
            ("fresh_lateral_folder", dest),
            ("existing_lateral_folder", dest),
        ]:
            if paths[k].parent != base / "lateral":
                raise ValueError("Unexpected companion report directory")


def reissue_index(cases, routes, revision, run_url=None, paper_review=False):
    def anchor(path, label):
        return f'<a href="{escape(relative(path,ASSET),quote=True)}">{escape(label)}</a>'
    cases = list(cases)
    changes = [c["coordination_delta"] for c in cases if "coordination_delta" in c]
    comparison = ""
    if changes:
        if len(changes) != len(cases):
            raise ValueError("Incomplete building comparison for the reissue register")
        previous, current, cleared, added, increased = (
            sum(change[field] for change in changes) for field in ("before","after","cleared","added","larger")
        )
        comparison = (f"<p>The previous issue had {previous:,} intersecting member pairs. The current models have "
                      f"{current:,}. The revisions cleared {cleared:,} pairs and introduced {added:,} new pairs. "
                      f"{increased:,} existing pairs increased in overlap volume.</p>")
    rows = []
    for c in cases:
        options = [r for r in routes if r["id"] == c["id"]]
        reports = "<br>".join(anchor(r["report"],r["unit"]+" report")+" · "+anchor(r["viewer"],"3D view") for r in options)
        delivery, design = download_paths(c)
        files = anchor(design,"Design")+" · "+anchor(delivery,"IFC and drawings")
        rows.append(f'<tr><th scope="row">{escape(c["id"])}</th><td>{escape(c["name"])}</td><td>{reports}</td>'
                    f'<td>{escape(c["coordination"])}</td><td>{escape(c["member_coordination"])}</td>'
                    + (f'<td>{c["coordination_delta"]["cleared"]:,}</td>' if changes else "")
                    + f'<td>{c["member_pairs"]:,}</td><td>{c["sheets"]:,}</td><td>{files}</td></tr>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>India design reissue register</title><link rel="stylesheet" href="report.css">'
            '<main><p><a href="../../india.html">India examples</a></p><h1>India design reissue register</h1>'
            f'<p>{escape(revision)}</p>{comparison}<p>Each building certificate identifies both members in each intersecting pair and gives '
            'the measured overlap volume. Buildings on hold require the listed joints to be resolved before fabrication.</p>'
            '<p><a href="reissue.json">Download the machine-readable register</a>'
            + (' · <a href="drawing-inspection.json">Drawing inspection findings</a>' if paper_review else "")
            + (f' · <a href="{escape(run_url,quote=True)}">Verified main rebuild</a>' if run_url else "")
            + '</p><div style="overflow-x:auto"><table><thead>'
            '<tr><th>Building</th><th>Design</th><th>Engineering units</th><th>Design checks</th><th>Member fit</th>'
            + ('<th>Cleared pairs</th>' if changes else '')
            + '<th>Intersecting pairs</th><th>Sheets</th><th>Files</th></tr></thead><tbody>'
            + "".join(rows) + '</tbody></table></div></main></html>\n')


def prepare(args):
    args.bundle_deliveries = getattr(args, "bundle_deliveries", False)
    args.validation_revision = release_revision(args.validation, args.validation_revision)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .·/-]{0,119}", args.revision):
        raise ValueError("Specify a short publication revision")
    cases = {c["id"]: c for c in read(args.validation / "acceptance.json")["cases"]}
    hr_review = args.validation/"hr/coordination-reissue.json"
    if hr_review.is_file():
        reviewed = read(hr_review)["cases"]
        if len(reviewed) != 21 or {r["case"] for r in reviewed} != {c["id"] for c in cases.values() if c["module"]=="HR"}:
            raise ValueError("Incomplete hot-rolled source decisions")
        for record in reviewed:
            case = cases[record["case"]]
            if record["issued_handoff_sha256"] != case["sha256"]["handoff.json"]:
                raise ValueError(f"{case['id']}: source decision refers to a different handoff")
            case["source_decision"] = record["source_decision"]
    job_paths = read(args.job_paths) if getattr(args, "job_paths", None) else {}
    routes = read(args.routes)
    expected = {(c["id"], u) for c in cases.values() for u in c["native"]}
    if len(routes) != len(expected) or {(r["id"], r["unit"]) for r in routes} != expected:
        raise ValueError("Map every independently calculated unit exactly once")
    for root in (
        args.validation,
        args.hr_jobs,
        args.cfs_jobs,
        args.hr_views,
        args.cfs_views,
        args.catalogs,
    ):
        if args.stage.resolve().is_relative_to(root.resolve()) or root.resolve().is_relative_to(
            args.stage.resolve()
        ):
            raise ValueError("Use a separate publication directory")
    written = runtime(args)
    if args.bundle_deliveries:
        register = []
        locked = read(args.locked_rebuild) if getattr(args,"locked_rebuild",None) else None
        if locked:
            run = locked["run"]
            verified = {c["id"]:c for c in locked["cases"]}
            expected_url = REPO+"/actions/runs/"+str(run["databaseId"])
            if (run["headSha"] != args.validation_revision or run["headBranch"] != "main" or
                run["conclusion"] != "success" or run["event"] != "push" or run["url"] != expected_url or
                len(locked["cases"]) != len(cases) or verified.keys() != cases.keys()):
                raise ValueError("The locked rebuild receipt must identify this successful main revision and every building")
            for key, c in cases.items():
                if (verified[key]["ifc_sha256"] != c["sha256"]["model.ifc"] or
                    verified[key]["members"] != c["members"] or verified[key]["sheets"] != c["sheets"] or
                    verified[key]["member_pairs"] != c["member_pairs"]):
                    raise ValueError(f"{key}: the locked rebuild differs from the proposed upload")
        comparison = args.validation/"coordination-reissue.json"
        deltas = {c["id"]:c for c in read(comparison)["cases"]} if comparison.is_file() else {}
        paper_path = args.validation/"drawing-inspection.json"
        if paper_path.is_file():
            proof = read(paper_path)
            if (proof["visual_review_sha256"] != digest(args.validation/"visual-review.json") or
                    {row["id"]:row["drawing_pdf_sha256"] for row in proof["cases"]} !=
                    {k:c["sha256"]["drawings.pdf"] for k,c in cases.items()}):
                raise ValueError("Drawing inspection and sample record differ from the proposed upload")
            for name in ("drawing-inspection.json","visual-review.json"):
                copy(args.validation/name,args.stage/ASSET/name)
                written.add(ASSET/name)
        if deltas and deltas.keys() != cases.keys():
            raise ValueError("Incomplete coordination comparison")
        for case in cases.values():
            written.update(case_downloads(args.validation,case,args.stage))
            model_zip, design_zip = download_paths(case)
            item = {k:case[k] for k in ("id","name","members","sheets","native","coordination","member_coordination","member_pairs")}
            item.update(handoff_sha256=case["sha256"]["handoff.json"],delivery=str(model_zip),
                        delivery_sha256=case["archive_sha256"],design=str(design_zip),design_sha256=digest(args.stage/design_zip))
            if deltas:
                delta = deltas[case["id"]]
                if (delta["after_ifc_sha256"] != case["sha256"]["model.ifc"] or delta["after"] != case["member_pairs"] or
                        sum(g["pairs"] for g in delta["outstanding_role_pairs"]) != case["member_pairs"]):
                    raise ValueError(f"{case['id']}: stale coordination comparison")
                item["coordination_changes"] = delta
                case["coordination_delta"] = delta
            register.append(item)
        path = ASSET / "reissue.json"
        index = {"revision":args.revision,"validation_revision":args.validation_revision,"cases":register}
        if paper_path.is_file():
            index["drawing_inspection"] = {"findings":"drawing-inspection.json","sample_record":"visual-review.json"}
        if locked:
            index["locked_rebuild"] = locked
        write(args.stage/path,json.dumps(index,ensure_ascii=False,indent=2)+"\n")
        written.add(path)
        page = ASSET/"reissue.html"
        write(args.stage/page,reissue_index(cases.values(),routes,args.revision,locked["run"]["url"] if locked else None,paper_path.is_file()))
        written.add(page)
    catalog = {}
    for family in ("hr", "cfs"):
        q = PurePosixPath("solutions_india") / family / "index.json"
        entries = read(args.catalogs / q)
        for entry in entries["examples"]:
            route = next(r for r in routes if r["report"] == str(q.parent / entry["report"]))
            case = cases[route["id"]]
            if case.get("member_coordination") == "hold":
                entry["flag"] += f" IFC coordination hold with {case['member_pairs']:,} intersecting member pairs."
            if case["id"] == "IN_Ex5":
                pv = read(args.validation / "hr/IN_Ex5/solar-capacity.json")
                if pv.get("retrofit"):
                    entry["flag"] += " " + solar_decision(pv) + "."
        write(args.stage / q,json.dumps(entries,indent=2,ensure_ascii=False)+"\n")
        written.add(q)
        for entry in read(args.stage / q)["examples"]:
            catalog[str(q.parent / entry["report"])] = entry
    template = Template((HERE / "physical.html").read_text("utf8"))
    for row in routes:
        case = cases[row["id"]]
        family = case["module"]
        unit = row["unit"]
        validate_route(row, family)
        base = args.hr_jobs if family == "HR" else args.cfs_jobs
        source = base.joinpath(*PurePosixPath(row["native_folder"]).parts[1:])
        if case["id"] in job_paths:
            source = Path(job_paths[case["id"]]).joinpath(*PurePosixPath(row["native_folder"]).parts[2:])
        dest = PurePosixPath(row["public_folder"])
        entry = catalog[row["report"]]
        if (
            digest(source / "report.html") != entry["native_report_sha256"]
            or entry["handoff_sha256"] != case["sha256"]["handoff.json"]
        ):
            raise ValueError(f"{dest}: native report or issued handoff digest mismatch")
        written.update(prepare_report(args, case, row, source, dest, dest))
        for k in DOWNLOAD_FIELDS:
            if k in entry:
                attachment = relative(PurePosixPath("solutions_india") / family.lower() / entry[k], dest)
                if attachment not in ASSET_NAMES:
                    raise ValueError(f"Unsupported report download {attachment}")
                copy(source / attachment, args.stage / dest / attachment)
                written.add(dest / attachment)
        scene = ASSET / f'{case["id"]}-{unit}.glb'
        if not (args.stage / scene).is_file():
            raise FileNotFoundError(scene)
        written.add(scene)
        title = HR_TITLES[case["number"] - 1] if family == "HR" else entry["title"].split(" · ", 1)[-1]
        pv = read(args.validation / "hr/IN_Ex5/solar-capacity.json") if case["id"] == "IN_Ex5" else None
        decision = site_decision(case)
        if pv:
            decision = solar_decision(pv) + " · " + decision
        info = {
            "title": title,
            "case_display": f"{family} example {case['number']}",
            "unit_display": "Main structure" if unit == "Main" else unit,
            "case": case["id"],
            "unit": unit,
            "family": "Hot-rolled steel" if family == "HR" else "Cold-formed steel",
            "assets": relative(ASSET, dest),
            "scene": relative(scene, dest),
            "home": relative("india.html", dest),
            "download": relative(download_paths(case)[0],dest) if args.bundle_deliveries else archive_url(case, args.validation_revision),
            "status": case["coordination"],
            "decision": decision,
            "analysis_label": (
                "Portal elevation & checks" if case["id"] == "IN_CFS_Ex3" else "Analytical model"
            ),
        }
        write(
            args.stage / dest / "viewer_3d.html",
            template.substitute({k: escape(v, quote=True) for k, v in info.items()}),
        )
        written.add(dest / "viewer_3d.html")
        if not args.pages_only:
            analysis = (
                args.hr_views / case["id"] / (unit + ".html")
                if family == "HR"
                else args.cfs_views / case["id"] / "viewer_3d.html"
            )
            native_frame = source
            if row.get("native_lateral_folder"):
                native_frame = source/PurePosixPath(row["native_lateral_folder"]).relative_to(row["native_folder"])
            analytical_page(analysis, args.stage / dest / "analysis.html", "viewer_3d.html", case, pv,
                            native_job=native_frame if args.bundle_deliveries else None)
            written.add(dest / "analysis.html")
        if row.get("native_lateral_folder"):
            short = PurePosixPath(row["fresh_lateral_folder"])
            historical = PurePosixPath(row["existing_lateral_folder"])
            subdir = short.relative_to(dest)
            written.update(prepare_report(args, case, row, source / subdir, short, dest, True))
            if not args.pages_only:
                analytical_page(
                    args.cfs_views / case["id"] / subdir / "viewer_3d.html",
                    args.stage / short / "viewer_3d.html",
                    relative(dest / "viewer_3d.html", short),
                    case,
                    native_job=source/subdir if args.bundle_deliveries else None,
                )
                written.add(short / "viewer_3d.html")
            if short != historical:
                for n in ("report.html", "viewer_3d.html"):
                    write(args.stage / historical / n, redirect(short / n, historical))
                    written.add(historical / n)
    if not args.pages_only:
        actual = {
            PurePosixPath(p.relative_to(args.stage).as_posix())
            for p in (args.stage / "solutions_india").rglob("*")
            if p.is_file()
        }
        if actual != written:
            raise ValueError(
                f"Unexpected or missing files in the staging directory: {sorted(actual ^ written)[:8]}"
            )
        rows = [{"path": str(p), "sha256": digest(args.stage / p)} for p in sorted(written)]
        write(
            args.stage / "publication.json",
            json.dumps({"revision": args.revision, "files": rows}, indent=2) + "\n",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (
        "validation",
        "routes",
        "catalogs",
        "hr-jobs",
        "cfs-jobs",
        "hr-views",
        "cfs-views",
        "stage",
        "mathjax",
    ):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--job-paths",type=Path,help="Optional local JSON map from case ID to completed native job")
    parser.add_argument("--bundle-deliveries", action="store_true", help="Include each checked IFC/drawing archive and portable design package in the upload")
    parser.add_argument("--locked-rebuild",type=Path,help="Checked main-push receipt with the frozen revision and all regenerated IFC hashes")
    parser.add_argument("--validation-revision", help="Published India commit for a copied validation directory, defaults to the commit of the checked-out acceptance index")
    parser.add_argument(
        "--pages-only",
        action="store_true",
        help="Prepare reports and physical viewers ahead of the native analyst views. Omit for the final manifest.",
    )
    prepare(parser.parse_args())
