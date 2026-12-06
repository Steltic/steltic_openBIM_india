"""Compact metric coordination drawings extracted from the saved, occurrence-specific IFC."""

import math
import csv
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from reportlab.lib.colors import Color, HexColor
from reportlab.pdfgen.canvas import Canvas

from .drawings import W, H, MM, fit, printed, wrap
from .drawing_solids import ISO, Scene, Surface, polygon_rings, section, surfaces, unit, view_axes
from .geometry import plane
from .interface_sheets import draw_interfaces
from .model import delegated, design_status, selection_text
from .profiles import section_polygons
from .runway_sheets import GIRDERS, draw_runways, runway_inventory


INK = HexColor("#152e39")
SOFT = HexColor("#536e77")
GRID = HexColor("#afc0c1")
LINE = HexColor("#d2dcdd")
BLUE = HexColor("#185864")
HOLD = HexColor("#8a4434")
COLORS = {
    "steel": "#bdcfd7",
    "rafter": "#84b0b8",
    "bracing": "#b7c9b1",
    "plate": "#dfbc78",
    "bolt": "#798b9a",
    "weld": "#a95f48",
    "foundation": "#c9c6bf",
    "grout": "#c7bb93",
    "rail": "#a46b3b",
}
PAPER = HexColor("#ffffff")


def by_kind(m):
    role = m["role"].lower()
    if "flange brace" in role or any(v in role for v in ("purlin", "girt", "rooflight", "lintel", "jamb")):
        return "secondary"
    if any(v in role for v in ("brace", "bracing", "chord", "diagonal")):
        return "bracing"
    return "rafter" if any(v in role for v in ("rafter", "canopy beam", "girder")) else "steel"


def representatives(data):
    groups = defaultdict(list)
    for row in data.get("connections", []):
        category = row["type"].lower()
        # Bearer packings are continuously variable. Each IFC placement and
        # occurrence index retains its own thickness. Main joints are divided
        # by design dimensions, stock, principal face openings and bolt layout.
        secondary_packing = category in {"purlin bearing", "canopy purlin bearing", "girt bearing", "gable girt bearing"}
        variant = () if secondary_packing else joint_variant(row)
        groups[(row.get("unit", ""), row["type"], variant)].append(row)
    priority = [
        "base plate",
        "portal knee",
        "apex splice",
        "rafter splice",
        "brace connection",
        "canopy root",
        "beam-column connection",
        "panel zone doubler",
        "member splice",
        "purlin bearing",
        "canopy purlin bearing",
        "girt bearing",
        "gable girt bearing",
    ]
    ranked = sorted(
        groups, key=lambda k: (k[0], priority.index(k[1]) if k[1] in priority else len(priority), k[1])
    )
    result = []
    for key in ranked:
        rows = groups[key]
        # A family sheet illustrates one particular joint; hardware quantities
        # and dimensions of other occurrences remain independently authored in IFC.
        chosen = max(
            rows, key=lambda r: (len({p["kind"] for p in r.get("parts", [])}), len(r.get("parts", [])))
        )
        result.append((chosen, rows))
    return result


def prescribed_bearing_ends(parameters):
    ends = parameters.get("connections")
    if not isinstance(ends, list):
        return []
    return [e for e in ends if isinstance(e, dict) and isinstance(e.get("fixing"), str) and e["fixing"]]


def joint_variant(row):
    params = row.get("parameters", {})
    pars = tuple(
        sorted(
            (k, str(v))
            for k, v in params.items()
            if (k.endswith(("_mm", "_count", "_grade", "_lines")) or k.startswith("pedestal_"))
            and k not in {"rail_centre_x_mm", "rail_centre_y_mm"}
            and not any(
                term in k.lower() for term in ("clear_to", "calculated", "wrench", "required", "demand")
            )
        )
    )
    stock = Counter()
    hole_patterns = []
    for p in row.get("parts", []):
        kind = p["kind"]
        if kind == "plate":
            stock[kind, p["material"], round(p["thickness_mm"], 1)] += 1
            holes = p.get("openings", [])
            if holes:
                centers = [np.mean(h, axis=0) for h in holes]
                spacing = sorted(round(np.linalg.norm(a - b)) for a, b in combinations(centers, 2))
                diameters = sorted(
                    round(max(np.linalg.norm(a - z) for a in h) * 2) for h, z in zip(holes, centers)
                )
                hole_patterns.append((tuple(diameters), tuple(spacing)))
        elif kind == "bolt":
            stock[kind, p["material"], round(p["diameter_mm"], 1)] += 1
        else:
            stock[kind, p["material"], p.get("weld_type", "fillet"), p.get("leg_mm", p.get("throat_mm"))] += 1
    end_restraints = tuple(sorted((str(v.get("end", "")), v["fixing"]) for v in prescribed_bearing_ends(params)))
    return pars, tuple(sorted(stock.items())), tuple(sorted(hole_patterns)), end_restraints


def base_panel(row):
    return any(word in row["role"].lower() for word in ("pedestal", "grout", "foundation"))


def base_assemblies(connections):
    """One foundation support per workpoint, identified by its base or anchors."""
    at = {}
    for c in connections:
        family = c["type"].lower()
        anchors = c.get("parameters", {}).get("anchor_count", 0)
        if not (anchors or "base plate" in family or family in {"base", "column base", "base connection"}):
            continue
        key = tuple(round(float(v), 2) for v in c["at"])
        rank = (bool(anchors), "base plate" in family, len(c.get("parts", [])))
        if key not in at or rank > at[key][0]:
            at[key] = (rank, c)
    return [c for _, c in at.values()]


def limits(points):
    p = np.asarray(points)
    return tuple(zip(p.min(axis=0), p.max(axis=0)))


class DesignSheets:
    def __init__(self, data, digest, target, model_path, gaps, clashes, bolt_fit):
        self.data, self.job, self.digest = data, data["project"], digest
        self.c = Canvas(str(target), pagesize=(W, H), pageCompression=1, invariant=1)
        self.c.setTitle(self.job["name"] + " | Structural design drawings")
        self.c.setAuthor("Steltic openBIM India")
        self.gaps, self.clashes, self.bolt_fit = gaps, clashes, bolt_fit
        self.status = design_status(data, [*gaps, *clashes, bolt_fit])
        statuses = data.get("source_evidence", {}).get("native_status", {})
        self.native_status = statuses.values() if isinstance(statuses, dict) else [statuses] if statuses else []
        self.members = {m["id"]: m for m in data["members"]}
        self.grade = data["materials"]
        self.groups = representatives(data)
        self.primary = {m["id"] for m in self.members.values() if by_kind(m) != "secondary"}
        self.foundations = [p for p in data.get("panels", []) if base_panel(p)]
        selected = set(self.primary)
        selected.update(p["id"] for p in self.foundations)
        if any(m["role"].casefold() in GIRDERS for m in self.members.values()):
            selected.update(runway_inventory(data))
        for c, _ in self.groups:
            selected.update(c["members"])
            selected.update(p["id"] for p in c.get("parts", []))
        self.scene = Scene(model_path, selected)
        self.sheets, self.details, self.dimensions = [], [], []
        self.runways = []

    def text(self, x, y, value, size=16, color=INK, bold=False, align="left"):
        c = self.c
        c.setFillColor(color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        getattr(c, {"left": "drawString", "right": "drawRightString", "center": "drawCentredString"}[align])(
            x, y, printed(value)
        )

    def line(self, a, b, color=LINE, width=1, dash=None):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.setDash(dash or ())
        self.c.line(*a, *b)
        self.c.setDash(())

    def box(self, rect, color=LINE):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(1)
        self.c.rect(*rect, stroke=1, fill=0)

    def paragraph(self, x, y, width, value, size=17, color=INK):
        for line in wrap(value, width, size):
            self.text(x, y, line, size, color)
            y -= size * 1.42
        return y - 14

    def sheet(self, number, title, kind, subtitle=""):
        if self.sheets:
            self.c.showPage()
        self.sheets.append(dict(number=number, title=title, kind=kind, page=len(self.sheets) + 1))
        self.c.bookmarkPage(number)
        self.c.addOutlineEntry(number + "   " + title, number)
        self.text(64, H - 65, "STELTIC   /   STRUCTURAL ENGINEERING", 15, BLUE, True)
        self.text(64, H - 117, title, 37, INK, True)
        if subtitle:
            self.text(65, H - 150, subtitle, 16, SOFT)
        self.text(W - 64, H - 99, number, 37, INK, True, "right")
        self.line((64, H - 173), (W - 64, H - 173), INK, 1.4)
        self.line((64, 83), (W - 64, 83), INK, 1.4)
        self.text(64, 53, self.job["id"] + "   /   A1   /   mm", 17, INK, True)
        self.text(64, 30, "Source " + self.digest[:20] + "   /   " + str(self.sheets[-1]["page"]), 13, SOFT)
        status = {
            "pass": "DESIGN COORDINATION",
            "review": "ENGINEERING REVIEW",
            "fail": "ENGINEERING CHECKS OPEN",
        }[self.status]
        if self.native_status:
            status += "   /   NATIVE " + ", ".join(sorted({str(s).upper() for s in self.native_status}))
        self.text(W - 64, 51, status, 16, HOLD if self.status != "pass" else BLUE, True, "right")
        self.text(W - 64, 29, "Structural design drawing", 13, SOFT, False, "right")

    def label(self, x, y, value):
        self.text(x, y, value, 19, BLUE, True)

    def dimension(self, tr, a, b, offset, direction):
        p, q = np.asarray(tr(a)), np.asarray(tr(b))
        axis = np.array((0.0, 1.0)) if direction == 0 else np.array((1.0, 0.0))
        aa, bb = p + offset * axis, q + offset * axis
        for origin, end in ((p, aa), (q, bb)):
            self.line(origin, end, GRID, 0.6)
            self.line(end - 2.5, end + 2.5, SOFT, 1.05)
        self.line(aa, bb, SOFT, 0.75)
        value = abs(b[direction] - a[direction])
        label = f"{value:,.0f}"
        center = (aa + bb) / 2
        if direction == 0:
            self.text(center[0], center[1] + 4, label, 12, SOFT, align="center")
        else:
            self.c.saveState()
            self.c.translate(*center)
            self.c.rotate(90)
            self.text(0, 5, label, 12, SOFT, align="center")
            self.c.restoreState()
        self.dimensions.append(
            dict(sheet=self.sheets[-1]["number"], value_mm=round(float(value), 3), label=label)
        )

    def diagram(self, patches, rect, *, scale_on_paper=True, boundary=True, fixed_scale=None):
        self.last_transform = None
        if not patches:
            return
        pts = np.concatenate([ring for patch in patches for ring in patch.rings])
        bounds = limits(pts)
        if fixed_scale:
            den = fixed_scale
            s = MM / den
            x, y, w, h = rect
            off = np.array([x + w / 2, y + h / 2]) - s * (pts.min(axis=0) + pts.max(axis=0)) / 2
        elif scale_on_paper:
            den, s, off = fit(bounds, rect)
        else:
            x, y, w, h = rect
            span = np.maximum(np.ptp(pts, axis=0), 1e-4)
            s = min(w / span[0], h / span[1])
            off = np.array([x + w / 2, y + h / 2]) - s * (pts.min(axis=0) + pts.max(axis=0)) / 2
            den = None
        self.last_transform = (s, np.asarray(off))
        for patch in patches:
            color = HexColor(COLORS[patch.tone])
            self.c.setFillColor(Color(*(min(1, patch.light * v) for v in (color.red, color.green, color.blue))))
            self.c.setStrokeColor(INK)
            self.c.setLineWidth(0.38 if boundary else 0)
            path = self.c.beginPath()
            for ring in patch.rings:
                xy = np.asarray(ring) * s + off
                path.moveTo(*xy[0])
                for p in xy[1:]:
                    path.lineTo(*p)
                path.close()
            self.c.drawPath(path, fill=1, stroke=int(boundary), fillMode=0)
        return den

    def building(self):
        self.sheet("S-000", "Structural framing", "axonometric", self.job["name"])
        selections = {}
        for tone in ("steel", "rafter", "bracing"):
            selections.update(
                self.scene.selected([i for i in self.primary if by_kind(self.members[i]) == tone], tone)
            )
        self.diagram(surfaces(selections, ISO, np.zeros(3)), (88, 220, W * 0.67, H - 510), scale_on_paper=False)
        self.label(90, 156, "Primary framing axonometric")
        self.text(
            90,
            127,
            "Projected from placed IFC solids. Roof and wall skins are omitted to expose the frame.",
            15,
            SOFT,
        )
        x = W * 0.74
        y = H - 237
        width = W - x - 78
        self.label(x, y, "Design basis")
        y -= 37
        for item in self.job.get("design_basis", []):
            y = self.paragraph(x, y, width, item, 16)
        y -= 19
        self.label(x, y, "Physical model")
        y -= 37
        counts = [
            ("Steel members", len(self.members)),
            (
                "Members with differing end profiles",
                sum(m.get("end_profile", m["profile"]) != m["profile"] for m in self.members.values()),
            ),
            ("Connection locations", len(self.data.get("connections", []))),
            (
                "Plates, fasteners and welds",
                sum(len(c.get("parts", [])) for c in self.data.get("connections", [])),
            ),
        ]
        for label, v in counts:
            self.text(x, y, label, 16)
            self.text(W - 78, y, f"{v:,}", 17, INK, True, "right")
            y -= 39
        y -= 20
        self.label(x, y, "Drawing set")
        y -= 38
        for label in (
            "Base set-out and roof framing",
            "Transverse and longitudinal elevations",
            "Member sections and connection details",
        ):
            y = self.paragraph(x, y, width, label, 16)
        self.paragraph(
            x,
            y - 17,
            width,
            "The details illustrate the named occurrences. Other locations retain their individual geometry, material grades and calculation references in the IFC.",
            16,
            SOFT,
        )

    def framing(self, unit_name, members, grids, index):
        # Endpoints are already expressed in project coordinates by the native handoff.
        grid = [[(g["id"], float(g["coordinate_mm"])) for g in grids[k]] for k in ("x", "y")]
        if not grid[0] or not grid[1]:
            return
        grid = [sorted(g, key=lambda p: p[1]) for g in grid]
        unit_parts = [c for c in self.data.get("connections", []) if (c.get("unit") or "") == unit_name]
        bases = base_assemblies(unit_parts)
        for base in (True, False):
            no = f"S-{index}01" if base else f"S-{index}02"
            title = "Base and anchor set-out" if base else "Roof framing and bracing plan"
            self.sheet(no, title, "base_plan" if base else "roof_plan", unit_name or self.job["id"])
            xy = [m[p][:2] for m in members for p in ("start", "end")]
            ranges = limits(xy + [[grid[0][0][1], grid[1][0][1]], [grid[0][-1][1], grid[1][-1][1]]])
            rotate = ranges[1][1] - ranges[1][0] > 1.2 * (ranges[0][1] - ranges[0][0])

            def paper(p):
                return np.array([p[1], -p[0]]) if rotate else np.asarray(p)

            display_ranges = limits([paper(p) for p in xy])
            den, s, off = fit(display_ranges, (210, 265, W * 0.72 - 270, H - 590))
            placed = lambda p: np.asarray(p) * s + off
            tr = lambda p: placed(paper(p))
            lo = [q[0] for q in ranges]
            hi = [q[1] for q in ranges]
            for ax in range(2):
                for name, pos in grid[ax]:
                    a, b = lo.copy(), hi.copy()
                    a[ax] = b[ax] = pos
                    self.line(tr(a), tr(b), GRID, 0.6, (5, 4))
                    display_axis = 1 - ax if rotate else ax
                    at = tr(b) + ([15, 7] if display_axis == 1 else [0, -22 if rotate else 16])
                    self.text(*at, name, 12, BLUE, True, align="center")
                for (_, a), (_, b) in zip(grid[ax], grid[ax][1:]):
                    p, q = lo.copy(), lo.copy()
                    p[ax], q[ax] = a, b
                    display_axis = 1 - ax if rotate else ax
                    self.dimension(placed, paper(p), paper(q), 32 if rotate and ax == 1 else -32, display_axis)
                a, b = lo.copy(), lo.copy()
                a[ax], b[ax] = grid[ax][0][1], grid[ax][-1][1]
                display_axis = 1 - ax if rotate else ax
                self.dimension(placed, paper(a), paper(b), 62 if rotate and ax == 1 else -62, display_axis)
            if base:
                for c in bases:
                    center = tr(c["at"][:2])
                    self.c.setFillColor(HexColor(COLORS["plate"]))
                    self.c.setStrokeColor(INK)
                    plates = [
                        p
                        for p in c.get("parts", [])
                        if p["kind"] == "plate" and abs(plane(p["outline"])[3][2]) > 0.99
                    ]
                    if plates:
                        plate = max(
                            plates, key=lambda p: np.prod(np.ptp(np.asarray(p["outline"])[:, :2], axis=0))
                        )
                        ring = [tr(p[:2]) for p in plate["outline"]]
                        path = self.c.beginPath()
                        path.moveTo(*ring[0])
                        for p in ring[1:]:
                            path.lineTo(*p)
                        path.close()
                        self.c.drawPath(path, stroke=1, fill=1)
                    else:
                        self.c.rect(center[0] - 3, center[1] - 3, 6, 6, stroke=1, fill=1)
            else:
                for m in sorted(members, key=lambda a: by_kind(a) != "secondary"):
                    a, b = m["start"], m["end"]
                    role = by_kind(m)
                    if math.dist(a[:2], b[:2]) < 10:
                        continue
                    if role == "secondary" and "purlin" not in m["role"].lower():
                        continue
                    tone = {"secondary": GRID, "bracing": HexColor("#52795a"), "steel": SOFT, "rafter": BLUE}[
                        role
                    ]
                    self.line(tr(a[:2]), tr(b[:2]), tone, 0.48 if role == "secondary" else 1.45)
            x = W * 0.76
            y = H - 254
            width = W - x - 76
            self.label(x, y, "Plan set-out")
            y -= 42
            self.text(x, y, f"1:{den} at A1", 19, INK, True)
            y -= 53
            y = self.paragraph(
                x,
                y,
                width,
                "Project +Y points right and +X points down."
                if rotate
                else "Project +X points right and +Y points up.",
                15,
                SOFT,
            )
            for k, items in zip(("X", "Y"), grid):
                y = self.paragraph(
                    x, y, width, f"{k}   {len(items) - 1} bays over {items[-1][1] - items[0][1]:,.0f} mm", 18
                )
            y -= 12
            if base:
                self.label(x, y, f"{len(bases)} located bases")
                y -= 43
                for i, (row, group) in enumerate(self.groups, 1):
                    if row not in bases:
                        continue
                    y = self.paragraph(x, y, width, f"D-{i:03}   {row['id']}   |   {len(group)} locations", 16)
                    tag = tr(row["at"][:2])
                    self.line(tag, tag + np.array([30.0, -21.0]), BLUE, 0.8)
                    self.text(tag[0] + 33, tag[1] - 24, f"D-{i:03}", 11, BLUE, True)
                y = self.paragraph(
                    x,
                    y - 12,
                    width,
                    "The plate footprints use their actual dimensions. The connection location index gives every base mark, workpoint, receiving member and detail sheet.",
                    16,
                    SOFT,
                )
            else:
                for label, color in (
                    ("Portal rafters", BLUE),
                    ("Bracing", HexColor("#52795a")),
                    ("Secondary purlins", GRID),
                ):
                    self.line((x, y + 4), (x + 42, y + 4), color, 3)
                    self.text(x + 55, y, label, 17)
                    y -= 39
        frame_views = [(1, "portal"), (0, "braced")]
        if any("gable rafter" in m["role"].lower() for m in members):
            frame_views.append((1, "gable"))
        for plane_axis, view in frame_views:
            # Pick the strongest supported frame occurrence and the most populated
            # braced elevation in the orthogonal direction. A duplicate bay is not reprinted.
            def on_grid(m, coord):
                return all(abs(m[p][plane_axis] - coord) < 0.25 for p in ("start", "end"))

            def rank(item):
                at = [m for m in members if on_grid(m, item[1])]
                if view == "braced":
                    preferred = sum(by_kind(m) == "bracing" for m in at)
                elif view == "gable":
                    preferred = sum("gable rafter" in m["role"].lower() for m in at)
                else:
                    preferred = sum(by_kind(m) == "rafter" and "gable" not in m["role"].lower() for m in at)
                return preferred, sum(by_kind(m) != "secondary" for m in at)

            mark, coordinate = max(grid[plane_axis], key=rank)
            rows = [m for m in members if on_grid(m, coordinate)]
            if not rows:
                continue
            axis = 1 - plane_axis
            title = (
                {
                    "portal": "Transverse portal frame",
                    "braced": "Longitudinal braced elevation",
                    "gable": "Gable end frame",
                }[view]
                + " on "
                + mark
            )
            self.sheet(
                f"S-{index}{frame_views.index((plane_axis, view)) + 3:02}",
                title,
                "elevation",
                unit_name or self.job["id"],
            )
            pitch = sorted(
                {
                    str(m.get("profile")) + " / " + str(m["end_profile"])
                    for m in rows
                    if m.get("end_profile") and m["end_profile"] != m["profile"]
                }
            )
            pts = [[m[p][axis], m[p][2]] for m in rows for p in ("start", "end")]
            rg = limits(pts)
            den, s, off = fit(rg, (184, 340, W * 0.73 - 230, H - 690))
            tr = lambda v: np.asarray(v) * s + off
            for m in rows:
                tone = by_kind(m)
                if tone == "secondary":
                    self.line(
                        tr([m["start"][axis], m["start"][2]]), tr([m["end"][axis], m["end"][2]]), GRID, 0.65
                    )
            normal = (0, -1, 0) if axis == 0 else (1, 0, 0)
            axes = view_axes(normal)
            bodies = {}
            for m in rows:
                if m["id"] in self.primary:
                    bodies.update(self.scene.selected([m["id"]], by_kind(m)))
            silhouette = surfaces(bodies, axes, np.zeros(3))
            for patch in silhouette:
                self.paint_at(patch, tr)
            floor = rg[1][0]
            for (_, a), (_, b) in zip(grid[axis], grid[axis][1:]):
                self.dimension(tr, [a, floor], [b, floor], -34, 0)
            low = rg[0][0]
            highz = rg[1][1]
            self.dimension(tr, [low, floor], [low, highz], -58, 1)
            for name, val in grid[axis]:
                self.text(*[tr([val, floor])[0], tr([val, floor])[1] - 65], name, 13, BLUE, True, "center")
            x = W * 0.76
            y = H - 260
            self.label(x, y, "Frame members")
            y -= 40
            self.text(x, y, f"1:{den} at A1", 18, INK, True)
            y -= 45
            for name, count in Counter(m["role"] for m in rows if by_kind(m) != "secondary").most_common(8):
                self.text(x, y, name.capitalize(), 16)
                self.text(W - 75, y, count, 17, INK, True, "right")
                y -= 35
            if pitch:
                y -= 19
                self.label(x, y, "Tapered profiles")
                y -= 33
                for v in pitch[:5]:
                    y = self.paragraph(x, y, W - x - 75, v, 15)

    def paint_at(self, patch, tr):
        self.c.setStrokeColor(INK)
        self.c.setLineWidth(0.52)
        self.c.setFillColor(HexColor(COLORS[patch.tone]))
        path = self.c.beginPath()
        for ring in patch.rings:
            xy = [tr(p) for p in ring]
            path.moveTo(*xy[0])
            for p in xy[1:]:
                path.lineTo(*p)
            path.close()
        self.c.drawPath(path, fill=1, stroke=1, fillMode=0)

    def member_sections(self):
        grouped = defaultdict(list)
        for m in self.members.values():
            grouped[(m["profile"], m.get("end_profile") or m["profile"], m["material"])].append(m)
        rows = sorted(grouped.items(), key=lambda kv: (all(by_kind(m) == "secondary" for m in kv[1]), kv[0]))
        for start in range(0, len(rows), 6):
            self.sheet(
                f"M-{start // 6 + 1:03}",
                "Member sections and grades",
                "sections",
                "Section dimensions in mm. Paired outlines show the actual member start and end profiles.",
            )
            for j, ((a, b, material), members) in enumerate(rows[start : start + 6]):
                col, row = j % 3, j // 3
                width, height = (W - 128) / 3, (H - 310) / 2
                x, y = 64 + col * width, H - 192 - (row + 1) * height
                self.box((x, y, width, height))
                self.label(x + 24, y + height - 37, f"{a}" if a == b else f"{a}  /  {b}")
                self.text(
                    x + 24,
                    y + height - 69,
                    f"{material}   |   {len(members)} member{'s' if len(members) != 1 else ''}",
                    16,
                )
                profiles = [a] if a == b else [a, b]
                graphics = []
                for n, name in enumerate(profiles):
                    profile = self.data["profiles"][name]
                    patches = [
                        Surface(polygon_rings(shape), "steel", 0.99, 0) for shape in section_polygons(profile)
                    ]
                    left = x + 36 + n * (width - 72) / len(profiles)
                    pane = (left + 12, y + 175, (width - 72) / len(profiles) - 24, height - 302)
                    required = fit(
                        limits(np.concatenate([ring for patch in patches for ring in patch.rings])), pane
                    )[0]
                    graphics.append((patches, pane, required, left))
                common = max(g[2] for g in graphics)
                for n, (patches, pane, _, left) in enumerate(graphics):
                    scale = self.diagram(patches, pane, fixed_scale=common)
                    self.text(
                        left + (width - 72) / len(profiles) / 2,
                        y + 145,
                        ("Section" if a == b else ("Start", "End")[n]) + f"   1:{scale}",
                        14,
                        SOFT,
                        align="center",
                    )
                dims = self.data["profiles"][a].get("dimensions_mm", {})
                line = "   ".join(
                    f"{k} {printed(dims[k])}"
                    for k in ("d", "b", "tw", "tf", "t", "diameter", "lip")
                    if k in dims
                )
                self.paragraph(x + 24, y + 101, width - 48, line, 16)
                self.text(
                    x + 24, y + 48, members[0]["role"].capitalize() + "   |   " + members[0]["id"], 14, SOFT
                )

    def connection(self, index, connection, family):
        key = connection["id"]
        parts = connection.get("parts", [])
        members = [self.members[k] for k in connection["members"]]
        center = np.array(connection["at"], float)
        title = connection["type"].capitalize() + "   /   " + key
        self.sheet(
            f"D-{index:03}",
            title,
            "connection_detail",
            f"{len(family)} occurrence{'s' if len(family) != 1 else ''} in this unit   |   "
            f"Workpoint X {center[0]:,.0f}   Y {center[1]:,.0f}   Z {center[2]:,.0f} mm",
        )
        component_ids = {p["id"] for p in parts}
        solids = {}
        for kind in ("plate", "bolt", "weld"):
            solids.update(self.scene.selected([p["id"] for p in parts if p["kind"] == kind], kind))
        plate_rows = [p for p in parts if p["kind"] == "plate"]

        # A drilled eye, lug or bolt plate gives a useful physical cut even when
        # an unperforated cap or a stiffener in the same group is larger.
        def face_area(p):
            ring = np.asarray(p["outline"])
            return (
                np.linalg.norm(np.sum(np.cross(ring - ring[0], np.roll(ring, -1, axis=0) - ring[0]), axis=0))
                * 0.5
            )

        plate = max(plate_rows, key=lambda p: (len(p.get("openings", [])), face_area(p)), default=None)
        if plate:
            outline = np.asarray(plate["outline"])
            normal = np.asarray(plane(plate["outline"])[3])
            cut_origin = np.mean(outline, axis=0) + normal * (plate["thickness_mm"] / 2)
        else:
            normal = np.array([0.0, 1.0, 0.0])
            cut_origin = center.copy()
        if parts:
            boxes = np.asarray([value[0].bounding_box() for value in solids.values()])
            bbox = np.r_[boxes[:, :3].min(axis=0), boxes[:, 3:].max(axis=0)]
            local_center = (bbox[:3] + bbox[3:]) / 2
            radius = max(300.0, float(np.max(bbox[3:] - bbox[:3])) * 0.84)
        else:
            local_center = center
            radius = max(
                [
                    900.0,
                    *[
                        self.data["profiles"][m["profile"]].get("dimensions_mm", {}).get("d", 0) * 1.6
                        for m in members
                    ],
                ]
            )
        for m in members:
            tone = by_kind(m)
            solids.update(
                self.scene.selected([m["id"]], tone if tone != "secondary" else "steel", local_center, radius)
            )
        foundation = {}
        if "base" in connection["type"].lower():
            for p in self.foundations:
                bounds = np.asarray(p["outline"])[:, :2]
                if (
                    np.all(center[:2] >= bounds.min(axis=0) - 1)
                    and np.all(center[:2] <= bounds.max(axis=0) + 1)
                    and p.get("unit") == connection.get("unit")
                ):
                    foundation.update(
                        self.scene.selected([p["id"]], "grout" if "grout" in p["role"] else "foundation")
                    )
        # Remove opaque concrete from the presentation view so embedded components
        # remain legible. The front and section views include the actual support.
        elev = view_axes((0, -1, 0))
        preferred = [m for m in members if by_kind(m) == "rafter"] or members
        horizontal = [np.asarray(m["end"]) - np.asarray(m["start"]) for m in preferred]
        direction = max(horizontal, key=lambda v: np.linalg.norm(v[:2]), default=np.array([1.0, 0.0, 0.0]))
        if np.linalg.norm(direction[:2]) > 1:
            v = unit([*direction[:2], 0.0])
            if v[np.argmax(np.abs(v[:2]))] < 0:
                v = -v
            elev = view_axes((v[1], -v[0], 0.0))
        half = W * 0.51
        split = H * 0.49
        self.line((half, 114), (half, H - 196))
        self.line((65, split), (W - 65, split))

        def caption(x, y, heading, sub):
            self.label(x, y, heading)
            self.text(x, y - 25, sub, 14, SOFT)

        iso = surfaces(solids, ISO, local_center, detail=True)
        self.diagram(iso, (103, split + 88, half - 380, H - split - 357), scale_on_paper=False)
        caption(
            88,
            H - 217,
            "Assembled isometric",
            "Members are clipped to the detail boundary. All positions and cuts come from the IFC.",
        )
        if self.last_transform:
            amt, off = self.last_transform
            labels = []
            if plate:
                labels.append(plate["id"])
            for kind in ("bolt", "weld"):
                options = [p for p in parts if p["kind"] == kind]
                choice = max(options, key=lambda p: p.get("weld_type") in {"cjp", "annular_cjp"}, default=None)
                match = choice["id"] if choice else None
                if match:
                    labels.append(match)
            second = next((p["id"] for p in plate_rows if p["id"] not in labels), None)
            if second:
                labels.append(second)
            for m in members:
                if m["id"] in solids and len(labels) < 4:
                    labels.append(m["id"])
            positions = []
            for i, tag in enumerate(labels):
                shape = solids[tag][0]
                bb = np.array(shape.bounding_box())
                point = (bb[:3] + bb[3:]) / 2
                if tag in component_ids:
                    part = next(p for p in parts if p["id"] == tag)
                    if part["kind"] == "plate":
                        pts = np.asarray(part["outline"])
                        point = pts[int(np.argmax(pts @ ISO[0]))]
                    elif part["kind"] == "bolt":
                        point = np.asarray(part["end"])
                pos = off + amt * (ISO[:2] @ (point - local_center))
                positions.append((float(pos[1]), tag, pos))
            label_x = half - 228
            for i, (_, tag, pos) in enumerate(sorted(positions, key=lambda v: v[0], reverse=True)):
                ly = (split + H - 205) / 2 + ((len(positions) - 1) / 2 - i) * 52
                self.line(pos, (label_x - 17, ly + 4), SOFT, 0.73)
                self.line((label_x - 17, ly + 4), (label_x - 4, ly + 4), SOFT, 0.73)
                self.c.setFillColor(BLUE)
                self.c.circle(*pos, 2.25, fill=1, stroke=0)
                self.text(label_x, ly, tag, 12, INK, True)
        steel_front = surfaces(solids, elev, local_center, detail=True)
        support_front = surfaces(foundation, elev, local_center)
        front = [*support_front, *steel_front]
        scale = self.diagram(front, (half + 92, split + 74, W - half - 176, H - split - 330))
        elevation_transform = self.last_transform
        front_note = (
            "Support in outline behind embedded steel" if foundation else "Projected from fitted IFC bodies"
        )
        caption(
            half + 27,
            H - 217,
            "Elevation",
            f"{front_note}   |   1:{scale}" if scale else "No physical receiver at the workpoint",
        )
        cut_axes = view_axes(normal)
        sections = section({**solids, **foundation}, cut_axes, cut_origin)
        section_scale = self.diagram([v[2] for v in sections], (149, 198, half - 260, split - 356))
        caption(
            88,
            split - 45,
            "Section A-A",
            ("Mid-thickness of " + plate["id"] if plate else "Workpoint section of available receiver solids")
            + (f"   |   1:{section_scale}" if section_scale else "   |   No body crosses this plane"),
        )
        plate_projection = None
        if plate and self.last_transform:
            amt, off = self.last_transform
            paper = lambda p: off + amt * np.asarray(p)
            outline = (np.asarray(plate["outline"]) - cut_origin) @ cut_axes[:2].T
            lo, hi = outline.min(axis=0), outline.max(axis=0)
            self.dimension(paper, lo, [hi[0], lo[1]], -25, 0)
            self.dimension(paper, lo, [lo[0], hi[1]], -31, 1)
            plate_projection = {
                "scale": section_scale,
                "offset_pt": off.tolist(),
                "axes": cut_axes[:2].tolist(),
                "id": plate["id"],
            }
            holes = np.asarray([np.mean(h, axis=0) for h in plate.get("openings", [])])
            if len(holes):
                local = (holes - cut_origin) @ cut_axes[:2].T
                row = local[np.abs(local[:, 1] - np.max(local[:, 1])) < 0.65]
                row = row[np.argsort(row[:, 0])]
                if len(row) > 1 and (row[1][0] - row[0][0]) * amt > 22:
                    self.dimension(paper, row[0], row[1], 25, 0)
                if (row[0][0] - lo[0]) * amt > 11:
                    self.dimension(paper, [lo[0], row[0][1]], row[0], 51, 0)
            self.text(91, 119, f"Plate thickness {printed(plate['thickness_mm'])} mm", 14, SOFT)
        trace = np.cross(elev[2], normal)
        if elevation_transform is not None and np.linalg.norm(trace) > 0.95:
            amt, off = elevation_transform
            span = min(radius * 0.70, 2000.0)
            direction = unit(trace)
            point = elev[:2] @ (cut_origin - local_center)
            paper_point = off + amt * point
            extent = amt * span * (elev[:2] @ direction)
            self.line(paper_point - extent, paper_point + extent, HOLD, 0.95, (7, 3, 2, 3))
            for p in (paper_point - extent, paper_point + extent):
                self.text(p[0] + 4, p[1] + 5, "A", 13, HOLD, True)
        x = half + 27
        y = split - 45
        self.label(x, y, "Connection schedule")
        y -= 37
        count = Counter(p["kind"] for p in parts)
        self.text(
            x,
            y,
            f"Located solids   |   {count['plate']} plates   /   {count['bolt']} fasteners   /   {count['weld']} welds",
            16,
            INK,
            True,
        )
        y -= 34
        for m in members[:4]:
            profiles = m["profile"]
            if m.get("end_profile") and m["end_profile"] != profiles:
                profiles += " to " + m["end_profile"]
            self.text(x, y, f"{m['id']}   |   {profiles}   |   {m['material']}", 15)
            y -= 24
        if connection.get("description"):
            y = self.paragraph(x, y - 4, W - x - 88, connection["description"], 15, SOFT)
        if connection.get("selection"):
            y = self.paragraph(x, y - 4, W - x - 88, "Typed selection   |   " + "   ·   ".join(selection_text(connection)), 14, INK)
        references = []
        if not parts:
            for n, (_, rows) in enumerate(self.groups, 1):
                for other in rows:
                    if (
                        other.get("parts")
                        and connection.get("unit") == other.get("unit")
                        and set(connection["members"]).intersection(other["members"])
                        and math.dist(connection["at"], other["at"]) <= 0.02
                    ):
                        references.append({"id": other["id"], "sheet": f"D-{n:03}"})
            y = self.paragraph(
                x,
                y - 2,
                W - x - 88,
                "No parts are assigned to this record. "
                + ("The design delegates its set-out to the fabricator; the typed selection and the listed checks apply."
                   if delegated(connection) else "The source note identifies the interface and its engineering status."),
                16,
                BLUE if delegated(connection) else HOLD,
            )
            for ref in references[:4]:
                y = self.paragraph(
                    x, y, W - x - 88, f"{ref['sheet']}   {ref['id']}   |   Hardware at this workpoint", 14, BLUE
                )
        params = connection.get("parameters", {})
        for ending in prescribed_bearing_ends(params):
            values = [str(ending.get("member", "Girder")), ending["fixing"].capitalize()]
            values += [str(ending[k]) for k in ("seat_bolts", "top_tie_bolts") if ending.get(k)]
            y = self.paragraph(x, y, W - x - 88, "   |   ".join(values), 15)
        if not count["weld"]:
            name = connection["type"].lower()
            interface = None
            if "base" in name:
                interface = "column to base plate" + (
                    " and shear key to plate" if any("shear_key" in k for k in params) else ""
                )
            elif "brace" in name:
                interface = "brace end to gusset and gusset to receiver"
            elif any(k in name for k in ("knee", "splice", "canopy root", "end plate")):
                interface = "member to end or connection plate"
            elif "doubler" in name:
                interface = "doubler perimeter to column web"
            elif "cjp" in name or "moment" in name:
                interface = "welded member-to-connection interface"
            if interface:
                y = self.paragraph(
                    x,
                    y - 1,
                    W - x - 88,
                    f"Weld interface: {interface}. The handoff supplies no located weld solid at this joint. Confirm weld preparation, procedure qualification and inspection against the connection record.",
                    14,
                    HOLD,
                )
        fields = [(k, v) for k, v in params.items() if isinstance(v, (str, int, float)) and len(str(v)) < 60]
        if fields:
            y -= 5
            self.line((x, y + 9), (W - 82, y + 9))
            for i, (name, value) in enumerate(fields[:20]):
                cx = x + (i % 2) * (W - x - 65) / 2
                cy = y - 18 - (i // 2) * 24
                if cy < 116:
                    break
                label = name.replace("_mm2", " (mm²)").replace("_mm", " (mm)").replace("_", " ")
                self.text(cx, cy, label, 13, SOFT)
                self.text(cx + (W - x - 100) / 2 - 14, cy, printed(value), 14, INK, True, "right")
        self.details.append(
            dict(
                sheet=self.sheets[-1]["number"],
                family=connection["type"],
                unit=connection.get("unit"),
                representative=key,
                occurrences=[c["id"] for c in family],
                members=connection["members"],
                part_ids=sorted(component_ids),
                support_ids=sorted(foundation),
                related_at_workpoint=references,
                cut_plate=plate["id"] if plate else None,
                section_origin_mm=cut_origin.tolist(),
                section_normal=normal.tolist(),
                plate_projection=plate_projection,
                section_areas_mm2={key: round(area, 3) for key, area, _ in sections},
            )
        )

    def render(self):
        self.building()
        groups = self.data.get("units") or [{"id": ""}]
        for i, group in enumerate(groups, 1):
            name = group["id"]
            members = [m for m in self.members.values() if (m.get("unit") or "") == name]
            grids = group.get("grids", self.data.get("grids", {}))
            if members and grids.get("x") and grids.get("y"):
                self.framing(name, members, grids, i)
            if members:
                self.runways.extend(draw_runways(self, name, members, grids, i))
        self.member_sections()
        for i, (chosen, family) in enumerate(self.groups, 1):
            self.connection(i, chosen, family)
        interfaces = draw_interfaces(self)
        self.c.save()
        return dict(
            drawing_set="compact",
            project_id=self.job["id"],
            source_sha256=self.digest,
            sheets=self.sheets,
            dimensions=self.dimensions,
            connection_details=self.details,
            runway_views=self.runways,
            interface_details=interfaces,
            design_status=self.status,
            separation_joints=self.gaps,
            interunit_plate_clashes=self.clashes,
            bolt_plate_fit=self.bolt_fit,
        )


def write_design_drawings(data, digest, target, gaps, clashes, bolt_fit, *, model_path):
    register = DesignSheets(data, digest, target, model_path, gaps, clashes, bolt_fit).render()
    lookup = {key: detail for detail in register["connection_details"] for key in detail["occurrences"]}
    interface_sheets = defaultdict(list)
    for row in register["interface_details"]:
        for key in row["occurrences"]:
            interface_sheets[key].append(row["sheet"])
    name = "connection_locations.csv"
    with (Path(target).parent / name).open("w", encoding="utf-8", newline="") as stream:
        out = csv.writer(stream)
        out.writerow(
            [
                "connection_id",
                "unit",
                "family",
                "detail_sheet",
                "illustrated_occurrence",
                "x_mm",
                "y_mm",
                "z_mm",
                "receivers",
                "located_parts",
                "interface_sheets",
            ]
        )
        for c in data.get("connections", []):
            detail = lookup[c["id"]]
            out.writerow(
                [
                    c["id"],
                    c.get("unit", ""),
                    c["type"],
                    detail["sheet"],
                    detail["representative"],
                    *c["at"],
                    "|".join(c["members"]),
                    len(c.get("parts", [])),
                    "|".join(interface_sheets[c["id"]]),
                ]
            )
    register["connection_index"] = name
    return register
