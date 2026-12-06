"""Validation at the producer/consumer boundary. No structural analysis is run here."""

import hashlib
import gzip
import json
import math
from numbers import Real
from pathlib import Path
from pathlib import PureWindowsPath

from .geometry import counterbore_tools, dot, frame, member_body_ends, plane, project, sub, unit
from .profiles import polygon, positive, section_polygons


def number(v):
    return isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v)


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} requires a nonempty string")
    return value


def vector(v, name):
    if not isinstance(v, (list, tuple)) or len(v) != 3 or not all(number(t) for t in v):
        raise ValueError(f"{name} requires three finite coordinates")
    return v


def index(rows, subject):
    if not isinstance(rows, list):
        raise ValueError(f"{subject} must be a list")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{subject} records must be objects")
        key = text(row.get("id"), subject + " id")
        if key in result:
            raise ValueError(f"duplicate {subject} id {key}")
        result[key] = row
    return result


def require_ref(row, field, known):
    if row.get(field) not in known:
        raise ValueError(f"{row.get('id', field)}: unknown {field} {row.get(field)!r}")


def ref_list(row, field, known):
    refs = row.get(field, [])
    if not isinstance(refs, list) or any(not isinstance(key, str) or key not in known for key in refs):
        raise ValueError(f"{row['id']}: invalid {field} references")
    if len(set(refs)) != len(refs):
        raise ValueError(f"{row['id']}: repeated {field} reference")


def is_insulation_panel(role):
    """Identify an authored insulation layer independently of an insulated roof or wall assembly."""
    words = role.casefold().replace("-", " ").split()
    if words and words[-1] in ("infill", "layer", "blanket", "board"):
        words.pop()
    return bool(words) and words[-1] == "insulation"


def panel_shape(row):
    outer = row.get("outline", [])
    if not isinstance(outer, list) or len(outer) < 3:
        raise ValueError("panel outline requires at least three points")
    for ring in (outer, *row.get("openings", [])):
        for point in ring:
            vector(point, "panel vertex")
    basis = plane(outer)
    ring = project(outer, basis)
    holes = [project(h, basis) for h in row.get("openings", [])]
    return basis, polygon(ring, holes)


def validate(data):
    if not isinstance(data, dict) or data.get("schema_version") != "1.0":
        raise ValueError("expected an India design handoff with schema_version 1.0")
    job = data["project"]
    if job.get("module") not in {"HR", "CFS"} or job.get("units") != "mm":
        raise ValueError("the handoff must specify module HR or CFS and units mm")
    text(job.get("id"), "project id")
    text(job.get("name"), "project name")
    for label, values in (("design_basis", job.get("design_basis", [])), ("assumptions", data.get("assumptions", []))):
        if not isinstance(values, list) or any(not isinstance(item, str) or not item.strip() for item in values):
            raise ValueError(f"{label} must contain text entries")
    levels = index(data["levels"], "level")
    if not levels or any(not number(r.get("elevation_mm")) for r in levels.values()):
        raise ValueError("supply named storeys with finite elevations")
    for axis in ("x", "y"):
        grid = index(data["grids"][axis], f"{axis} grid")
        if not grid or any(not number(r.get("coordinate_mm")) for r in grid.values()):
            raise ValueError(f"supply finite coordinates for {axis} grids")
        if len({r["coordinate_mm"] for r in grid.values()}) != len(grid):
            raise ValueError(f"duplicate {axis} grid coordinate")
    units = index(data.get("units", []), "unit")
    for key, row in units.items():
        text(row.get("name"), key + " unit name")
        vector(row.get("origin_mm"), key + " unit origin")
        ref_list(row,"levels",levels)
        if "levels" in row and not row["levels"]:
            raise ValueError(f"{key}: declared unit has no levels")
    for key, joint in index(data.get("separation_joints", []), "separation joint").items():
        ref_list(joint, "units", units)
        if len(joint.get("units", [])) != 2 or joint.get("axis") not in ("x","y") or joint.get("direction",1) not in (-1,1):
            raise ValueError(f"{key}: specify two ordered units and an interface axis")
        for field in ("required_gap_mm","declared_gap_mm"):
            if field in joint and (not number(joint[field]) or joint[field] < 0):
                raise ValueError(f"{key}: invalid {field}")
        for field in ("elevation_range_mm","stations_mm"):
            if field in joint:
                interval=joint[field]
                if not isinstance(interval,list) or len(interval)!=2 or not all(number(v) for v in interval) or interval[0]>=interval[1]:
                    raise ValueError(f"{key}: invalid {field}")
    if "design_status" in job and job["design_status"] not in ("pass","fail","review"):
        raise ValueError("invalid project design_status")

    materials, profiles = data["materials"], data["profiles"]
    if not isinstance(materials, dict) or not isinstance(profiles, dict):
        raise ValueError("profiles and materials must be dictionaries by id")
    for name, material in materials.items():
        text(name, "material id")
        text(material.get("grade"), "material grade")
        text(material.get("standard"), "material standard or source")
        if "fy_mpa" in material:
            positive(material["fy_mpa"], "material yield strength")
        if "density_kg_m3" in material:
            positive(material["density_kg_m3"], "material density")
        if "density_basis" in material:
            text(material["density_basis"], "material density basis")
    shapes = {}
    for name, profile in profiles.items():
        text(name, "profile id")
        if profile.get("family") not in {"I", "C", "Z", "L", "RHS", "CHS", "ROD", "PLATE", "POLYGON"}:
            raise ValueError(f"{name}: unknown section family")
        try:
            shapes[name] = section_polygons(profile)
        except (TypeError, ValueError) as ex:
            raise ValueError(f"{name}: {ex}") from ex
    checks = index(data.get("checks", []), "check")
    for key, row in checks.items():
        text(row.get("description"), f"{key} check description")
        status = row.get("status")
        if status not in {"pass", "fail", "review"}:
            raise ValueError(f"{key}: invalid check status")
        u = row.get("utilization")
        if u is not None and (not number(u) or u < 0 or (status == "pass" and u > 1 + 1e-7)):
            raise ValueError(f"{key}: utilization disagrees with the declared check")
    members = index(data["members"], "member")
    panels = index(data.get("panels", []), "panel")
    connections = index(data.get("connections", []), "connection")
    support_ids = set(members) | {p["id"] for j in connections.values() for p in j.get("parts", []) if "id" in p}
    for category in (members, panels, connections):
        for row in category.values():
            if "construction_status" in row:
                text(row["construction_status"], "construction status")
            if units:
                require_ref(row,"unit",units)
                declared=units[row["unit"]].get("levels")
                if declared and "level" in row and row["level"] not in declared:
                    raise ValueError(f"{row['id']}: level belongs to another unit")
            elif "unit" in row:
                text(row["unit"],"unit label")
    if not members:
        raise ValueError("handoff has no located members")
    ids = set()
    def unique(key):
        if key in ids:
            raise ValueError(f"ambiguous physical occurrence id {key}")
        ids.add(key)

    for row in members.values():
        unique(row["id"])
        text(row.get("role"), "member role")
        require_ref(row, "profile", profiles)
        require_ref(row, "material", materials)
        ref_list(row, "checks", checks)
        if "level" in row:
            require_ref(row, "level", levels)
        if "end_profile" in row:
            require_ref(row, "end_profile", profiles)
            ends = [shapes[row[k]] for k in ("profile", "end_profile")]
            def topology(parts):
                return [(len(p.exterior.coords), tuple(len(h.coords) for h in p.interiors)) for p in parts]
            if topology(ends[0]) != topology(ends[1]):
                raise ValueError(f"{row['id']}: tapered endpoints have incompatible section topology")
        vector(row.get("start"), "member start")
        vector(row.get("end"), "member end")
        if "end_cutbacks_mm" in row:
            cuts=row["end_cutbacks_mm"]
            if (not isinstance(cuts,list) or len(cuts)!=2 or any(not number(v) or v<0 for v in cuts)
                    or sum(cuts)>=math.dist(row["start"],row["end"])):
                raise ValueError(f"{row['id']}: end cutbacks must leave a positive member body")
        for feature in index(row.get("member_voids",[]),"member void").values():
            if feature.get("kind")=="bore":
                vector(feature.get("start"),"bore start")
                vector(feature.get("end"),"bore end")
                positive(feature.get("diameter_mm"),"bore diameter")
                if math.dist(feature["start"],feature["end"])<.01:
                    raise ValueError(f"{row['id']}: invalid drill diameter or length")
            elif feature.get("kind")=="slot":
                panel_shape(feature)
                positive(feature.get("thickness_mm"),"slot depth")
            else:
                raise ValueError(f"{row['id']}: member void requires a bore or extruded slot")
            cid=feature.get("connection")
            if cid is not None and (cid not in connections or row["id"] not in connections[cid]["members"]):
                raise ValueError(f"{row['id']}: member void refers to a different joint")
        if "ref_direction" in row:
            vector(row["ref_direction"], "section width direction")
        try:
            frame(row["start"], row["end"], row.get("ref_direction"))
        except ValueError as ex:
            raise ValueError(f"{row['id']}: {ex}") from ex
    def validate_panel(row):
        require_ref(row, "material", materials)
        positive(row.get("thickness_mm"), "plate or panel thickness")
        panel_shape(row)
    for row in panels.values():
        unique(row["id"])
        text(row.get("role"), "panel role")
        if "level" in row:
            require_ref(row, "level", levels)
        validate_panel(row)
        ref_list(row, "checks", checks)
        ref_list(row, "connected_panels", panels)
        if "slab_usage" in row:
            if row["slab_usage"] not in ("floor", "roof"):
                raise ValueError(f"{row['id']}: slab usage must be floor or roof")
            ref_list(row, "bearing_members", support_ids)
            if "deck_span_direction" in row:
                text(row["deck_span_direction"], "deck span direction")
        if row["id"] in row.get("connected_panels", []):
            raise ValueError(f"{row['id']}: panel cannot connect to itself")
    for row in connections.values():
        unique(row["id"])
        text(row.get("type"), "connection type")
        vector(row.get("at"), "connection workpoint")
        ref_list(row, "members", members)
        if not row.get("members"):
            raise ValueError(f"{row['id']}: connection has no receiving member")
        if units and any(members[ref]["unit"]!=row["unit"] for ref in row["members"]):
            raise ValueError(f"{row['id']}: connection crosses separate structural units")
        ref_list(row, "checks", checks)
        if "level" in row:
            require_ref(row, "level", levels)
        for part in index(row.get("parts", []), "connection part").values():
            unique(part["id"])
            if "construction_status" in part:
                text(part["construction_status"], "construction status")
            require_ref(part, "material", materials)
            if part.get("kind") == "plate":
                validate_panel(part)
                counterbore_tools(part)
            elif part.get("kind") in {"bolt", "weld"}:
                vector(part.get("start"), "part start")
                vector(part.get("end"), "part end")
                if "ref_direction" in part:
                    vector(part["ref_direction"], "part width direction")
                frame(part["start"], part["end"], part.get("ref_direction"))
                if part["kind"] == "bolt":
                    positive(part.get("diameter_mm"), "diameter_mm")
                elif part.get("weld_type", "fillet") == "fillet":
                    positive(part.get("leg_mm"), "leg_mm")
                    if "section_outline_mm" in part:
                        section=polygon(part["section_outline_mm"])
                        positive(section.area,"prepared fillet section area")
                        if "prepared_section_factor" in part and not 0 < part["prepared_section_factor"] <= 1.000001:
                            raise ValueError(f"{part['id']}: invalid effective fillet section factor")
                    if "second_leg_x_mm" in part or "second_leg_y_mm" in part:
                        if not number(part.get("second_leg_x_mm")):
                            raise ValueError(f"{part['id']}: invalid second fillet leg offset")
                        positive(part.get("second_leg_y_mm"), "second_leg_y_mm")
                    if "throat_mm" in part or "width_mm" in part:
                        raise ValueError(f"{part['id']}: a fillet weld requires leg_mm")
                elif part["weld_type"] == "annular_cjp":
                    for key in ("outer_diameter_mm","inner_diameter_mm","throat_mm"):
                        positive(part.get(key),key)
                    if part["inner_diameter_mm"]>=part["outer_diameter_mm"]:
                        raise ValueError(f"{part['id']}: annular weld requires a positive radial width")
                    if abs(math.dist(part["start"],part["end"])-part["throat_mm"])>.01:
                        raise ValueError(f"{part['id']}: annular weld throat must span the wall")
                    if any(k in part for k in ("leg_mm","width_mm","section_outline_mm")):
                        raise ValueError(f"{part['id']}: annular profile is defined by its two diameters")
                elif part["weld_type"] == "cjp":
                    positive(part.get("throat_mm"), "throat_mm")
                    if "width_mm" in part:
                        positive(part["width_mm"], "width_mm")
                    if "section_outline_mm" in part:
                        section = polygon(part["section_outline_mm"])
                        if len(part["section_outline_mm"]) != 4 or section.area + 1e-5 < part["throat_mm"] * part.get("width_mm", part["throat_mm"]):
                            raise ValueError(f"{part['id']}: prepared groove is smaller than the declared effective weld section")
                    if "leg_mm" in part:
                        raise ValueError(f"{part['id']}: a CJP weld requires throat_mm and optional width_mm")
                else:
                    raise ValueError(f"{part['id']}: unsupported weld_type {part['weld_type']!r}")
            else:
                raise ValueError(f"{part['id']}: unsupported connection part")
        detailing = row.get("detailing")
        if detailing not in (None, "parts", "delegated"):
            raise ValueError(f"{row['id']}: detailing must be 'parts' or 'delegated'")
        if detailing == "parts" and not row.get("parts"):
            raise ValueError(f"{row['id']}: detailing 'parts' requires connection parts")
        if detailing == "delegated" and row.get("parts"):
            raise ValueError(f"{row['id']}: a delegated connection carries its selection, not parts")
        if job.get("require_connection_parts") and not row.get("parts") and detailing != "delegated":
            raise ValueError(f"{row['id']}: the producer requires connection parts; supply them or declare the "
                             "connection delegated")
        part_ids = {p["id"] for p in row.get("parts", [])}
        if not isinstance(row.get("selection", []), list):
            raise ValueError(f"{row['id']}: selection must be a list")
        for item in row.get("selection", []):
            if not isinstance(item, dict):
                raise ValueError(f"{row['id']}: selection rows must be objects")
            for key in ("role", "field", "unit"):
                text(item.get(key), f"selection {key}")
            source = item.get("source")
            if not isinstance(source, str) or not source.startswith("/"):
                raise ValueError(f"{row['id']}: selection source must be a JSON pointer into the producer's record")
            value = item.get("value")
            if isinstance(value, bool) or not (number(value) or (isinstance(value, str) and value.strip())):
                raise ValueError(f"{row['id']}: selection value must be a finite number or text")
            if "derivation" in item:
                text(item["derivation"], "selection derivation")
            refs = item.get("parts", [])
            if not isinstance(refs, list) or any(ref not in part_ids for ref in refs):
                raise ValueError(f"{row['id']}: selection refers to a part outside this connection")
    for m in members.values():
        fits=m.get("end_fits",[])
        if not isinstance(fits,list):
            raise ValueError(f"{m['id']}: end_fits must be a list")
        if not fits: continue
        start,finish=member_body_ends(m)
        direction=unit(sub(finish,start))
        low,high=0.,math.dist(start,finish)
        seen=set()
        for f in fits:
            end=f.get("end")
            if type(end) is not int or end not in (0,1):
                raise ValueError(f"{m['id']}: declared fit end must be 0 or 1")
            joint=connections.get(f.get("connection"),{})
            if m["id"] not in joint.get("members",[]):
                raise ValueError(f"{m['id']}: declared fit must belong to a connected joint")
            allowed=(set(joint["members"])-{m["id"]}) | {p["id"] for p in joint.get("parts",[])}
            ref_list({**f,"id":m["id"]},"receivers",allowed)
            if not f.get("receivers"):
                raise ValueError(f"{m['id']}: declared fit must identify the receiving steel")
            point=vector(f.get("point_mm"),"fit plane point")
            normal=unit(vector(f.get("inward"),"inward fit normal"))
            cosine=dot(direction,normal)
            if (cosine if end==0 else -cosine)<1e-5:
                raise ValueError(f"{m['id']}: fit normal must point into the kept member")
            station=dot(normal,sub(point,start))/cosine
            sig=(end,f["connection"],tuple(sorted(f["receivers"])),tuple(round(q,7) for q in normal),round(station,3))
            if sig in seen:
                raise ValueError(f"{m['id']}: duplicate physical fit plane")
            seen.add(sig)
            if end==0: low=max(low,station)
            else: high=min(high,station)
        if high-low<=.02:
            raise ValueError(f"{m['id']}: declared end planes consume its centreline")
    return data


def handoff_bytes(path):
    path=Path(path)
    if path.suffix.lower()==".gz":
        with gzip.open(path,"rb") as stream:
            return stream.read()
    return path.read_bytes()


def handoff_digest(path):
    path=Path(path)
    hashed=hashlib.sha256()
    with (gzip.open(path,"rb") if path.suffix.lower()==".gz" else path.open("rb")) as source:
        for block in iter(lambda:source.read(1024*1024),b""):
            hashed.update(block)
    return hashed.hexdigest()


def load(path):
    raw = handoff_bytes(path)
    try:
        data = validate(json.loads(raw.decode("utf-8-sig")))
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, ArithmeticError) as ex:
        raise ValueError(f"Invalid India handoff: {ex}") from ex
    return data, hashlib.sha256(raw).hexdigest()


def verify_source_files(data, source_root):
    """Re-read the exact native artifacts to which this design handoff is bound."""
    root=Path(source_root).resolve(strict=True)
    evidence=data.get("source_evidence",{}).get("files")
    if not isinstance(evidence,dict) or not evidence:
        raise ValueError("The handoff does not declare native source-file fingerprints")
    verified={}
    for name,expected in evidence.items():
        if not isinstance(name,str) or not isinstance(expected,str) or len(expected)!=64:
            raise ValueError("Invalid native source fingerprint")
        relative=PureWindowsPath(name)
        if relative.drive or relative.root or ".." in relative.parts:
            raise ValueError("Native fingerprints must contain relative project paths")
        file=root.joinpath(*relative.parts).resolve(strict=True)
        if not file.is_relative_to(root) or not file.is_file():
            raise ValueError(f"Invalid native source path {name}")
        h=hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda:stream.read(1024*1024),b""):
                h.update(block)
        if h.hexdigest()!=expected.lower():
            raise ValueError(f"Native source fingerprint mismatch: {name}")
        verified[name]=expected.lower()
    return verified


def unit_levels(data, unit):
    if unit is None:
        return data["levels"]
    if "levels" in unit:
        return [l for l in data["levels"] if l["id"] in unit["levels"]]
    members = [m for m in data["members"] if m.get("unit")==unit["id"]]
    ends = {round(m[end][2],2) for m in members for end in ("start","end")}
    named = {m.get("level") for m in members}
    out = [l for l in data["levels"] if l["id"] in named or round(l["elevation_mm"],2) in ends]
    return out or [min(data["levels"],key=lambda r:abs(r["elevation_mm"]-unit["origin_mm"][2]))]


def at_level(data, row, elevation, levels=None):
    if row.get("level"):
        return row["level"]
    levels = sorted(levels or data["levels"], key=lambda r: r["elevation_mm"])
    occupied = [r for r in levels if r["elevation_mm"] <= elevation + 0.01]
    return (occupied[-1] if occupied else levels[0])["id"]


def delegated(joint):
    """A located joint whose fabrication set-out the design delegates to the fabricator."""
    return not joint.get("parts") and joint.get("detailing") == "delegated"


def open_joint(joint):
    """A located joint still awaiting its physical parts (neither drawn nor delegated)."""
    return not joint.get("parts") and joint.get("detailing") != "delegated"


def plate_extents(part):
    """In-plane side lengths of a plate outline, measured along its first edge and across it."""
    points = project(part["outline"], plane(part["outline"]))
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return max(xs) - min(xs), max(ys) - min(ys)


def selection_findings(data):
    """Compare every typed selection row that names its parts with those parts. Returns (rows checked, rows
    bound to parts, mismatches)."""
    grades = {k: str(v.get("grade", "")) for k, v in data.get("materials", {}).items()}
    checked = bound = 0
    mismatches = []
    for joint in data.get("connections", []):
        parts = {p["id"]: p for p in joint.get("parts", [])}
        for item in joint.get("selection", []):
            checked += 1
            refs = item.get("parts")
            if not refs:
                continue
            bound += 1
            field, value = item["field"], item["value"]
            rows = [parts[r] for r in refs]
            if field == "count":
                found = [len(rows)]
                ok = len(rows) == value
            elif field == "thickness_mm":
                found = sorted({p.get("thickness_mm") for p in rows}, key=str)
                ok = all(p["kind"] == "plate" and abs(p["thickness_mm"] - value) <= .01 for p in rows)
            elif field == "diameter_mm":
                found = sorted({p.get("diameter_mm") for p in rows}, key=str)
                ok = all(p["kind"] == "bolt" and abs(p["diameter_mm"] - value) <= .01 for p in rows)
            elif field in ("width_mm", "length_mm", "height_mm"):
                found = [[round(v, 1) for v in plate_extents(p)] for p in rows if p["kind"] == "plate"]
                ok = len(found) == len(rows) and all(any(abs(v - value) <= .5 for v in ext) for ext in found)
            elif field == "grade":
                found = sorted({grades.get(p["material"], "") for p in rows})
                ok = all(str(value) in grades.get(p["material"], "") for p in rows)
            else:
                found, ok = None, True
            if not ok:
                mismatches.append({"connection": joint["id"], "role": item["role"], "field": field, "selected": value,
                                   "parts": refs, "found": found, "source": item["source"]})
    return checked, bound, mismatches


def selection_text(joint):
    """One printed line per typed selection row: role, field, value and the producer record it came from."""
    out = []
    for item in joint.get("selection", []):
        field = item["field"][:-3] if item["field"].endswith("_mm") else item["field"]
        value = item["value"]
        value = f"{value:g}" if isinstance(value, (int, float)) else str(value)
        unit = "" if item["unit"] in ("enum", "count") else " " + item["unit"]
        out.append(f"{item['role']} {field.replace('_', ' ')} {value}{unit}  ({item['source']})")
    return out


def design_status(data, gaps=()):
    states={r["status"] for r in [*data.get("checks",[]),*gaps]}
    states.add(data["project"].get("design_status","pass"))
    if "fail" in states:
        return "fail"
    if ("review" in states or not data.get("checks") or not data.get("connections")
            or any(open_joint(c) for c in data.get("connections",[]))):
        return "review"
    return "pass"
