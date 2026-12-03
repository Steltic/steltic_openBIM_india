"""Read the compact PDF geometry, actual connection index and source joint schedule."""

import csv
import math
from collections import Counter

import numpy as np
import pymupdf

from .audit_pdf import Strokes, POINT_TOL
from .drawings import printed


def drawn_edge(strokes, a, b):
    """Verify a continuous edge when the solid kernel divides it at triangle crossings."""
    direction = b - a
    length = np.linalg.norm(direction)
    if length < POINT_TOL:
        return False
    direction = direction / length
    current = a
    while True:
        station = float((current - a) @ direction)
        if length - station <= POINT_TOL:
            return True
        best = station
        end = None
        for x in range(math.floor(current[0] - POINT_TOL), math.floor(current[0] + POINT_TOL) + 1):
            for y in range(math.floor(current[1] - POINT_TOL), math.floor(current[1] + POINT_TOL) + 1):
                for p, q in strokes.edges.get((x, y), ()):
                    if math.dist(p, current) > POINT_TOL:
                        continue
                    candidate = np.asarray(q)
                    along = float((candidate - a) @ direction)
                    lateral = np.linalg.norm(candidate - a - along * direction)
                    if lateral < POINT_TOL and best + 0.005 < along <= length + POINT_TOL:
                        best, end = along, candidate
        if end is None:
            return False
        current = end


def audit_design_sheets(source, path, register, expect):
    sheets = register["sheets"]
    parts = {c["id"]: c for c in source.get("connections", [])}
    groups = register["connection_details"]
    witnesses = {g["sheet"]: g for g in groups}
    stated = Counter(i for g in groups for i in g["occurrences"])
    expect(stated == Counter(parts.keys()), "connection occurrence coverage", path)
    expect(register.get("connection_index") == "connection_locations.csv", "connection index filename", path)
    with (path.parent / "connection_locations.csv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    expect(
        Counter(r["connection_id"] for r in rows) == Counter(parts.keys()),
        "located connection index inventory",
        path,
    )
    locations = {r["connection_id"]: r for r in rows}
    if 'interface_details' in register:
        for key, row in locations.items():
            assigned=[g['sheet'] for g in register['interface_details'] if key in g['occurrences']]
            expect(row.get('interface_sheets')=='|'.join(assigned),'indexed interface sections',key)
    for g in groups:
        c = parts.get(g["representative"])
        expect(c is not None and c["id"] in g["occurrences"], "detail source occurrence", g["sheet"])
        if c is None:
            continue
        expect(
            g["members"] == c["members"] and set(g["part_ids"]) == {p["id"] for p in c.get("parts", [])},
            "detail physical inventory",
            c["id"],
        )
        for key in g["occurrences"]:
            other = parts.get(key)
            if not other:
                continue
            r = locations.get(key, {})
            ok = (
                other["type"] == g["family"]
                and other.get("unit") == g["unit"]
                and r.get("family") == other["type"]
                and r.get("unit") == other.get("unit", "")
                and r.get("detail_sheet") == g["sheet"]
                and r.get("illustrated_occurrence") == c["id"]
                and r.get("receivers") == "|".join(other["members"])
                and r.get("located_parts") == str(len(other.get("parts", [])))
            )
            expect(
                ok
                and all(
                    float(r.get(axis, math.inf)) == v for axis, v in zip(("x_mm", "y_mm", "z_mm"), other["at"])
                ),
                "located connection index",
                key,
            )
    seen = set()
    measured = 0
    printed_sections = ""
    runways = register.get("runway_views", [])
    gantry = {
        m["id"]: m for m in source["members"]
        if m["role"].strip().casefold() in {"gantry girder", "runway girder", "crane runway girder"}
        and math.dist(m["start"][:2], m["end"][:2]) >= .02
    }
    if "runway_views" in register:
        expect(Counter(k for g in runways for k in g["girders"]) == Counter(gantry.keys()), "runway girder coverage", path)
    runway_pages = {g[k]: (k, g) for g in runways for k in ("plan", "section")}
    interfaces = {g["sheet"]: g for g in register.get("interface_details", [])}
    with pymupdf.open(path) as pdf:
        expect(len(pdf) == len(sheets), "A1 sheet count", len(pdf))
        for p, s in zip(pdf, sheets):
            number = s["number"]
            text = " ".join(p.get_text().split())
            expect(
                number not in seen and number in text and s["page"] == p.number + 1,
                "printed sheet identity",
                number,
            )
            seen.add(number)
            expect(
                source["project"]["id"] in text and register["source_sha256"][:20] in text,
                "printed source fingerprint",
                number,
            )
            expect(
                max(abs(p.rect.width - 841 * 72 / 25.4), abs(p.rect.height - 594 * 72 / 25.4)) < 0.1,
                "A1 sheet dimensions",
                number,
            )
            pix = p.get_pixmap(matrix=pymupdf.Matrix(0.13, 0.13), colorspace=pymupdf.csGRAY)
            ink = (np.frombuffer(pix.samples, dtype=np.uint8) < 235).sum()
            expect(ink > 60 and len(p.get_drawings()) >= 4, "printed graphical sheet", number)
            if s["kind"] == "sections":
                printed_sections += " " + text
            if number in interfaces:
                entry = interfaces[number]
                source_joint = parts.get(entry["joint"], {})
                ids = {p["id"]: p for p in source_joint.get("parts", [])}
                expect(entry["joint"] in parts and entry["joint"] in text and all(k in parts for k in entry["occurrences"]),
                       "saved interface source", number)
                for key in entry["part_ids"]:
                    expect(key in ids and key in text and entry["section_areas_mm2"].get(key, 0) > 0.,
                           "section through named interface component", key)
                if entry["kind"] == "weld_interface":
                    expect(all(ids.get(k, {}).get("weld_type") == "cjp" for k in entry["part_ids"])
                           and entry["closeup_areas_mm2"].get(entry["closeup_weld"], 0.) > 0.,
                           "cut through the deposited root metal", number)
                    if entry.get('engineering_review'):
                        expect(' '.join(printed(entry['engineering_review']).split()) in text, 'bracket review status on detail', number)
                    if entry.get('closure_parts'):
                        expected=[entry['bracket_stock'],*entry['closure_parts']]
                        expect('C-C' in text and all(entry['bracket_section_areas_mm2'].get(k,0)>0. for k in expected),
                               'cut across bracket stock and both closing plates', number)
                else:
                    expect(any(entry["elevation_areas_mm2"].get(k, 0) > 0. for k in entry["part_ids"]),
                           "below-plate key elevation", number)
            if number in runway_pages:
                kind, g = runway_pages[number]
                axis = np.asarray(g["along"], float)
                stations = sorted({round(float(np.asarray(gantry[k][end]) @ axis), 3) for k in g["girders"] if k in gantry for end in ("start", "end")})
                expect(stations == g["stations_mm"] and len(stations) >= 2, "runway set-out workpoints", number)
                if kind == "plan" and len(stations) >= 2:
                    expect(f"{stations[-1] - stations[0]:,.0f} mm" in text and g["section"] in text and "Longitudinal runway elevation" in text,
                           "dimensioned runway plan and elevation", number)
                    for level in g["rail_head_el_mm"]:
                        expect(f"{level:,.1f}" in text, "printed running surface elevation", number)
                    for note in g.get('engineering_review',[]):
                        expect(' '.join(printed(note).split()) in text, 'runway engineering review on plan', number)
                elif kind == "section":
                    expect(all(v in text for v in ("Transverse cut through support", "Girder and rail in span", "Assembled support", g["span_member"], g["support_member"])),
                           "runway sections and support marks", number)
                    expect(g["span_cut_areas_mm2"].get(g["span_member"], 0) > 0,
                           "transverse cut through the saved girder", number)
                    expect(g["support_cut_areas_mm2"].get(g["support_member"], 0) > 0,
                           "transverse cut through the saved support", number)
            if number not in witnesses:
                continue
            g = witnesses[number]
            key = g["representative"]
            c = parts.get(key, {})
            expect(
                key in text
                and all(
                    label in text
                    for label in ("Assembled isometric", "Elevation", "Section A-A", "Connection schedule")
                ),
                "joint detail views",
                key,
            )
            if not c.get("parts"):
                expect("No parts are assigned to this record" in text, "source hardware attribution", key)
                for ref in g.get("related_at_workpoint", [])[:4]:
                    other = parts[ref["id"]]
                    expect(
                        ref["sheet"] in text
                        and other["id"] in text
                        and other.get("parts")
                        and math.dist(c["at"], other["at"]) <= 0.02,
                        "related hardware at workpoint",
                        other["id"],
                    )
                continue
            counts = Counter(part["kind"] for part in c["parts"])
            expect(
                all(
                    f"{counts[k]} {word}" in text
                    for k, word in (("plate", "plates"), ("bolt", "fasteners"), ("weld", "welds"))
                ),
                "printed physical joint counts",
                key,
            )
            plate = next((r for r in c["parts"] if r["id"] == g.get("cut_plate")), None)
            if plate is None:
                expect(not any(r["kind"] == "plate" for r in c["parts"]), "physical plate cut", key)
                continue
            expect(
                plate["id"] in text and g["section_areas_mm2"].get(plate["id"], 0) > 0,
                "section cut through actual plate",
                key,
            )
            origin = np.asarray(g["section_origin_mm"])
            normal = np.asarray(g["section_normal"])
            projection = g.get("plate_projection") or {}
            axes = np.asarray(projection.get("axes", []))
            if axes.shape != (2, 3):
                expect(False, "section coordinate axes", key)
                continue
            perpendicular = np.cross(*axes)
            pts = np.asarray(plate["outline"])
            expect(
                np.allclose(axes @ axes.T, np.eye(2))
                and np.allclose(perpendicular, normal)
                and np.allclose((origin - pts) @ normal, plate["thickness_mm"] / 2, atol=0.02),
                "mid-thickness cut plane",
                key,
            )
            scale = 72 / 25.4 / float(projection["scale"])
            offset = np.asarray(projection["offset_pt"])
            strokes = Strokes(p)
            # Apertures and the perimeter must be printed where the independent
            # source geometry projects. Recesses may change the local hole edge.
            rings = [plate["outline"]]
            if not plate.get("counterbores"):
                rings += plate.get("openings", [])
            for ring in rings:
                points = (np.asarray(ring) - origin) @ axes.T * scale + offset
                actual = sum(drawn_edge(strokes, a, b) for a, b in zip(points, np.roll(points, -1, axis=0)))
                expect(actual >= min(3, len(points)), "projected plate boundary", f"{number} {plate['id']}")
                measured += actual
    if groups:
        expect(set(witnesses) <= seen, "printed joint families", path)
    expect(set(runway_pages) <= seen, "printed runway sheets", path)
    expect(set(interfaces) <= seen, "printed interface sections", path)
    for m in source["members"]:
        expect(
            m["profile"] in printed_sections
            and (m.get("end_profile") or m["profile"]) in printed_sections
            and m["material"] in printed_sections,
            "printed profile and grade",
            m["id"],
        )
    return {
        "sheet_count": len(sheets),
        "drawing_set": "compact",
        "connection_locations": len(rows),
        "joint_details": len(groups),
        "matched_plate_edges": measured,
        "rendered_pages": len(seen),
        "runway_views": len(runways),
        "interface_sections": len(interfaces),
    }
