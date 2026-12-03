"""Set-out, running surface and transverse sections of the saved IFC runway steel."""

from collections import defaultdict

import numpy as np

from .drawing_solids import ISO, section, surfaces, unit
from .drawings import H, W, fit


UP = np.array([0.0, 0.0, 1.0])
GIRDERS = {"gantry girder", "runway girder", "crane runway girder"}
RAILS = {"crane rail", "runway rail", "running rail"}


def role(row):
    return row["role"].casefold().strip()


def crane_item(label):
    return any(term in label.casefold() for term in ("crane", "gantry", "runway", "rail ", "rail-"))


def runway_inventory(data):
    """Read the source's explicit member roles and connection membership."""
    tones = {}
    for m in data["members"]:
        name = role(m)
        if name == "column" or crane_item(name):
            tones[m["id"]] = "rail" if name in RAILS else "rafter" if name in GIRDERS else "steel"
    for p in data.get("panels", []):
        if crane_item(role(p)):
            tones[p["id"]] = "plate"
    for c in data.get("connections", []):
        if crane_item(c["type"]):
            tones.update((p["id"], p["kind"]) for p in c.get("parts", []))
    return tones


def direction(m):
    delta = np.asarray(m["end"], float)[:2] - m["start"][:2]
    if np.linalg.norm(delta) < 0.02:
        return None
    along = unit(np.r_[delta, 0.0])
    if along[np.argmax(abs(along))] < 0:
        along = -along
    return along


def bounds2(points):
    points = np.asarray(points)
    return tuple(zip(points.min(axis=0), points.max(axis=0)))


def in_box(box, where, radius):
    return np.all(np.asarray(box[3:]) >= where - radius) and np.all(np.asarray(box[:3]) <= where + radius)


def running_surfaces(scene, rails, axes):
    """Measure physical head centres and continuous track lengths from the saved IFC."""
    lines = defaultdict(list)
    levels = set()
    transform = np.column_stack((axes, np.zeros(3)))
    for m in rails:
        rail = scene.bodies[m["id"]].transform(transform)
        box = rail.bounding_box()
        levels.add(round(box[5], 2))
        head = rail.slice(box[5] - 0.01)
        if head.is_empty():
            continue
        bounds = head.bounds()
        lines[round((bounds[1] + bounds[3]) / 2, 2)].append((box[0], box[3]))
    result = []
    for center, intervals in sorted(lines.items()):
        merged = []
        for a, b in sorted(intervals):
            if merged and a <= merged[-1][1] + 0.02:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b])
        result.append(
            dict(
                head_center_mm=center,
                intervals_mm=merged,
                steel_length_mm=round(sum(b - a for a, b in merged), 2),
            )
        )
    return sorted(levels), result


def draw_runways(paper, unit_name, members, grids, sheet_prefix):
    families = defaultdict(list)
    for m in members:
        if role(m) in GIRDERS and (along := direction(m)) is not None:
            families[tuple(np.round(along, 5))].append(m)
    if not families:
        return []
    inventory = runway_inventory(paper.data)
    details = []
    for group, (_, girders) in enumerate(sorted(families.items())):
        along = direction(girders[0])
        cross = np.cross(UP, along)
        run = sorted(girders, key=lambda m: (np.dot(m["start"], cross), np.dot(m["start"], along)))
        stations = sorted({round(float(np.dot(m[k], along)), 3) for m in run for k in ("start", "end")})
        lanes = sorted({round(float(np.dot(m["start"], cross)), 3) for m in run})
        rails = []
        brackets = []
        for m in members:
            center = (np.asarray(m["start"]) + m["end"]) / 2
            if role(m) in RAILS and (axis := direction(m)) is not None and abs(axis @ along) > 0.99999:
                if (
                    min(abs(center @ cross - v) for v in lanes) < 1000
                    and stations[0] <= center @ along <= stations[-1]
                ):
                    rails.append(m)
            elif (
                "bracket" in role(m)
                and crane_item(role(m))
                and stations[0] - 0.1 <= center @ along <= stations[-1] + 0.1
            ):
                brackets.append(m)
        rail_ids = [m["id"] for m in rails]
        girder_ids = [m["id"] for m in run]
        bracket_ids = [m["id"] for m in brackets]
        first = 6 + 2 * group
        plan = f"S-{sheet_prefix}{first:02}"
        detail = f"S-{sheet_prefix}{first + 1:02}"
        paper.sheet(plan, "Crane runway layout", "runway_plan", unit_name or paper.job["id"])
        plan_axes = np.array([along, cross, np.cross(along, cross)])
        origin = np.zeros(3)
        shown = {}
        columns = [
            m
            for m in members
            if role(m) == "column" and min(abs(np.dot(m["start"], cross) - lane) for lane in lanes) < 1600
        ]
        shown.update(paper.scene.selected([m["id"] for m in columns], "steel"))
        for ids, tone in ((girder_ids, "rafter"), (bracket_ids, "steel"), (rail_ids, "rail")):
            shown.update(paper.scene.selected(ids, tone))
        drawing = surfaces(shown, plan_axes, origin)
        bounds = bounds2([p for s in drawing for r in s.rings for p in r])
        den, scale, off = fit(bounds, (185, 630, W * 0.68 - 205, H - 990))
        tr = lambda p: np.asarray(p) * scale + off
        for poly in drawing:
            paper.paint_at(poly, tr)
        lo, hi = lanes[0], lanes[-1]
        grid_axis = int(np.argmax(abs(along[:2])))
        grid_names = (
            {round(g["coordinate_mm"] * along[grid_axis], 3): g["id"] for g in grids.get("xy"[grid_axis], [])}
            if abs(along[grid_axis]) > 0.99999
            else {}
        )
        context_stations = sorted(set(stations) | {round(float(np.dot(m["start"], along)), 3) for m in columns})
        for station in context_stations:
            a, b = tr([station, lo]), tr([station, hi])
            paper.line(a - [0, 18], b + [0, 17], width=0.55, dash=(4, 4))
            paper.text(
                b[0], b[1] + 25, grid_names.get(station, f"{station:,.0f}"), 14, bold=True, align="center"
            )
        for a, b in zip(stations, stations[1:]):
            paper.dimension(tr, [a, lo], [b, lo], -34, 0)
        if context_stations[0] < stations[0]:
            paper.dimension(tr, [context_stations[0], lo], [stations[0], lo], -34, 0)
        if context_stations[-1] > stations[-1]:
            paper.dimension(tr, [stations[-1], lo], [context_stations[-1], lo], -34, 0)
        if len(stations) > 2:
            paper.dimension(tr, [stations[0], lo], [stations[-1], lo], -69, 0)
        for a, b in zip(lanes, lanes[1:]):
            paper.dimension(tr, [stations[0], a], [stations[0], b], -47, 1)
        paper.label(95, H - 243, "Runway girder and rail set-out")
        paper.text(95, H - 273, f"1:{den} at A1   /   Runway stations increase to the right", 15)
        x, y = W * 0.74, H - 244
        width = W - x - 76
        paper.label(x, y, "Runway geometry")
        y -= 46
        for line in (
            f"{len(run)} runway girder segments on {len(lanes)} girder centreline(s)",
            f"{len(brackets)} column brackets",
            f"{len(rails)} physical rail member(s)",
        ):
            y = paper.paragraph(x, y, width, line, 17)
        y -= 15
        for lane, other in zip(lanes, lanes[1:]):
            y = paper.paragraph(x, y, width, f"Girder centre spacing {other - lane:,.0f} mm", 18)
        y = paper.paragraph(
            x, y, width, f"Girder workpoints span {stations[-1] - stations[0]:,.0f} mm along the runway.", 17
        )
        levels, runs = running_surfaces(paper.scene, rails, plan_axes)
        if levels:
            y = paper.paragraph(
                x, y, width, "Saved rail head EL " + ", ".join(f"{v:,.1f}" for v in levels) + " mm", 18
            )
            widths = [b["head_center_mm"] - a["head_center_mm"] for a, b in zip(runs, runs[1:])]
            if widths:
                y = paper.paragraph(
                    x,
                    y,
                    width,
                    "Rail head centre spacing " + ", ".join(f"{v:,.0f}" for v in widths) + " mm",
                    17,
                )
            y = paper.paragraph(
                x,
                y,
                width,
                "Physical rail length by line "
                + " / ".join(f"{r['steel_length_mm']:,.0f}" for r in runs)
                + " mm",
                17,
            )
        else:
            y = paper.paragraph(x, y, width, "A rail running surface is absent from the source model.", 17)
        y = paper.paragraph(
            x,
            y - 19,
            width,
            f"See {detail} for the transverse section and support steel. The connection index locates the individual joints.",
            16,
        )
        y = paper.paragraph(
            x,
            y - 18,
            width,
            "Equipment travel, wheel loads, buffers and hook headroom require the selected crane supplier's data.",
            16,
        )
        notes = sorted(
            {
                c["parameters"]["engineering_review"]
                for c in paper.data.get("connections", [])
                if crane_item(c["type"])
                and c.get("unit", "") == unit_name
                and isinstance(c.get("parameters", {}).get("engineering_review"), str)
                and c["parameters"]["engineering_review"].strip()
            }
        )
        if notes:
            paper.label(x, y - 13, "Engineering review")
            y -= 54
            for note in notes:
                y = paper.paragraph(x, y, width, note, 16)
        # Use the actual saved bodies of one girder line, including its bracket bearings.
        near_line = [
            m
            for m in run + rails + brackets + columns
            if abs(np.dot((np.asarray(m["start"]) + m["end"]) / 2, cross) - lo) < 1500
        ]
        bodies = {m["id"]: (paper.scene.bodies[m["id"]], inventory[m["id"]]) for m in near_line}
        axes = np.array([along, UP, np.cross(along, UP)])
        elevation = surfaces(bodies, axes, origin)
        paper.label(95, 475, "Longitudinal runway elevation")
        elevation_scale = paper.diagram(elevation, (125, 200, W * 0.66 - 140, 190))
        paper.text(95, 145, f"1:{elevation_scale} at A1   /   {run[0]['id']} girder line", 15)

        result = dict(
            plan=plan,
            section=detail,
            unit=unit_name,
            girders=girder_ids,
            rails=rail_ids,
            brackets=bracket_ids,
            along=along.tolist(),
            stations_mm=stations,
            girder_centrelines_mm=lanes,
            rail_head_el_mm=levels,
            running_surfaces=runs,
            engineering_review=notes,
        )
        draw_section(paper, result, run, rails, brackets, along, cross, inventory)
        details.append(result)
    return details


def draw_section(paper, result, girders, rails, brackets, along, cross, inventory):
    stations = result["stations_mm"]
    mid = (stations[0] + stations[-1]) / 2
    lane = result["girder_centrelines_mm"][0]
    middle = lambda m: (np.asarray(m["start"]) + m["end"]) / 2
    girder = min(girders, key=lambda m: (abs(middle(m) @ cross - lane), abs(middle(m) @ along - mid)))
    near_lane = [b for b in brackets if min(abs(np.dot(b[k], cross) - lane) for k in ("start", "end")) < 1200]
    bracket = min(near_lane, key=lambda m: abs(middle(m) @ along - mid), default=None)
    anchor = middle(bracket if bracket else girder)
    # Use a plane in the shared longitudinal bearing width. A support centreline
    # can be in the open movement gap between two individually fitted girders.
    support = anchor.copy()
    longitudinal = np.column_stack((np.array([along, cross, UP]), np.zeros(3)))
    if bracket:
        support_bounds = paper.scene.bodies[bracket["id"]].transform(longitudinal).bounding_box()
        intervals = []
        for m in girders:
            if abs(middle(m) @ cross - lane) > 1000:
                continue
            box = paper.scene.bodies[m["id"]].transform(longitudinal).bounding_box()
            a, b = max(box[0], support_bounds[0]), min(box[3], support_bounds[3])
            if b > a + 0.04:
                intervals.append((b - a, -(abs((a + b) / 2 - anchor @ along)), (a + b) / 2))
        if intervals:
            support += along * (max(intervals)[-1] - anchor @ along)
    axes = np.array([cross, UP, np.cross(cross, UP)])
    radius = max(
        1350.0, 2 * (np.linalg.norm(np.asarray(bracket["end"]) - bracket["start"]) if bracket else 0.0)
    )
    local = {}
    for tag, tone in inventory.items():
        solid = paper.scene.bodies.get(tag)
        if solid is not None and in_box(solid.bounding_box(), anchor, radius):
            local.update(paper.scene.selected([tag], tone, anchor, radius))
    cross_at_support = section(local, axes, support)
    center = middle(girder)
    mid_items = {}
    for tag, tone in inventory.items():
        solid = paper.scene.bodies.get(tag)
        if solid is not None and in_box(solid.bounding_box(), center, radius):
            mid_items.update(paper.scene.selected([tag], tone, center, radius))
    cross_in_span = section(mid_items, axes, center)
    result.update(
        support_member=(bracket or girder)["id"],
        span_member=girder["id"],
        support_station_mm=round(float(support @ along), 3),
        midspan_station_mm=round(float(center @ along), 3),
        support_cut_areas_mm2={k: round(area, 3) for k, area, _ in cross_at_support},
        span_cut_areas_mm2={k: round(area, 3) for k, area, _ in cross_in_span},
    )
    paper.sheet(
        result["section"],
        "Crane runway support and rail section",
        "runway_section",
        f"{result['unit'] or paper.job['id']}   |   Longitudinal station measured along the runway",
    )
    paper.label(90, H - 240, "A-A   /   Transverse cut through support")
    paper.label(W * 0.53, H - 240, "B-B   /   Girder and rail in span")
    for left, cut, title, cut_at in (
        (80, cross_at_support, result["support_member"], support),
        (W * 0.53, cross_in_span, girder["id"], center),
    ):
        components = [patch for _, _, patch in cut]
        den = paper.diagram(components, (left + 50, 760, W * 0.43 - 70, H - 1035))
        if components:
            scale, offset = paper.last_transform
            tr = lambda v: np.asarray(v) * scale + offset
            target = next((p for k, _, p in cut if k in result["girders"]), None)
            if target is not None:
                bounds = bounds2(np.concatenate(target.rings))
                (a, b), (bottom, top) = bounds
                paper.dimension(tr, [a, bottom], [b, bottom], -21, 0)
                paper.dimension(tr, [b, bottom], [b, top], 25, 1)
            rail_tags = set(result["rails"])
            head = next((p for k, _, p in cut if k in rail_tags), None)
            if head is not None:
                (_, right), (_, rail_top) = bounds2(np.concatenate(head.rings))
                at = tr([right, rail_top])
                note = at + [48, 35]
                paper.line(at, note, width=1.0)
                paper.text(*(note + [5, 1]), f"EL {cut_at[2] + rail_top:,.1f}", 14, bold=True)
            if title == result["support_member"] and bracket:
                block = next((p for k, _, p in cut if k == bracket["id"]), None)
                if block is not None:
                    (a, b), (bottom, top) = bounds2(np.concatenate(block.rings))
                    pt = tr([(a + b) / 2, (bottom + top) / 2])
                    note = pt + [100.0, -55.0]
                    paper.line(pt, note, width=1.0)
                    paper.text(*(note + [5.0, -4.0]), "Bracket", 14, bold=True)
        paper.text(left + 12, 693, f"1:{den} at A1" if den else "Cut contains no solid", 15)
        paper.text(left + 12, 663, f"{title}   /   station {cut_at @ along:,.1f} mm", 15)
    paper.line((85, 628), (W - 85, 628), width=1.0)
    paper.label(90, 578, "Assembled support")
    if local:
        paper.diagram(
            surfaces(local, ISO, anchor, detail=True), (105, 148, W * 0.44, 375), scale_on_paper=False
        )
    x, y = W * 0.53, 578
    paper.label(x, y, "Identified steel and interfaces")
    y -= 43
    rail = min(rails, key=lambda m: abs(middle(m) @ cross - lane), default=None)
    for m in [girder, *([bracket] if bracket else []), *([rail] if rail else [])]:
        y = paper.paragraph(
            x,
            y,
            W * 0.42,
            f"{m['role'].capitalize()}   |   {m['id']}   |   {m['profile']}   |   {m['material']}",
            16,
        )
    related = []
    for index, (rep, occurrences) in enumerate(paper.groups, 1):
        ids = {p["id"] for c in occurrences for p in c.get("parts", []) if crane_item(c["type"])}
        if ids.intersection(local):
            related.append(f"D-{index:03} {rep['type']}")
    if related:
        y = paper.paragraph(x, y, W * 0.42, "Joint details   /   " + "  |  ".join(related), 16)
    paper.paragraph(
        x,
        y - 6,
        W * 0.42,
        "Sections cut the placed IFC solids. The location index identifies the plate, shaft and weld assemblies at each support.",
        15,
    )
