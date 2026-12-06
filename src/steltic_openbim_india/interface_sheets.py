"""Enlarged sections of explicitly detailed bracket root welds and base shear keys."""

from collections import defaultdict
from math import dist

import numpy as np

from .drawing_solids import ISO, section, surfaces, unit, view_axes
from .drawings import H, W


UP = np.array([0.0, 0.0, 1.0])


def extents(solids):
    boxes = np.array([value[0].bounding_box() for value in solids.values()])
    return boxes[:, :3].min(axis=0), boxes[:, 3:].max(axis=0)


def root_welds(joint, bracket):
    """Keep the butt welds in the root plane separate from longitudinal seams."""
    parts = [p for p in joint.get("parts", []) if p["kind"] == "weld" and p.get("weld_type") == "cjp"]
    named = joint["parameters"].get("root_weld_ids")
    if isinstance(named, list) and named:
        return [p for p in parts if p["id"] in named]
    start, end = np.array(bracket["start"]), np.array(bracket["end"])
    axis = unit(end - start)
    candidates = []
    for p in parts:
        a, b = np.array(p["start"]), np.array(p["end"])
        if abs(unit(b - a) @ axis) <= 0.001:
            station = float(((a + b) / 2) @ axis)
            candidates.append((min(abs(station - start @ axis), abs(station - end @ axis)), station, p))
    if not candidates:
        return []
    _, root, _ = min(candidates, key=lambda item: item[0])
    return [p for _, station, p in candidates if abs(station - root) <= 0.02]


def cut_view(paper, items, axes, origin, rect, dimension_id=None):
    cut = section(items, axes, origin)
    den = paper.diagram([p for _, _, p in cut], rect)
    dimensioned = [p for k, _, p in cut if dimension_id is None or k == dimension_id]
    sizes = None
    if dimensioned and paper.last_transform:
        amount, offset = paper.last_transform
        tr = lambda p: np.asarray(p) * amount + offset
        pts = np.concatenate([ring for p in dimensioned for ring in p.rings])
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        sizes = (hi - lo).tolist()
        paper.dimension(tr, lo, [hi[0], lo[1]], -29, 0)
        paper.dimension(tr, lo, [lo[0], hi[1]], -32, 1)
    return den, {k: round(area, 3) for k, area, _ in cut}, sizes


def bracket_weld_sheet(paper, number, joint, occurrences, bracket, welds, detail):
    paper.sheet(
        number,
        "Crane bracket root weld",
        "weld_interface",
        f"{joint['id']}   |   {len(occurrences)} bracket locations   |   {detail}",
    )
    steel = {p["id"]: (paper.scene.bodies[p["id"]], "weld") for p in welds}
    lo, hi = extents(steel)
    origin = (lo + hi) / 2
    normal = unit(np.asarray(bracket["end"]) - bracket["start"])
    axes = view_axes(normal)
    paper.label(88, H - 244, "A-A   /   Weld-metal face at the root")
    den, areas, _ = cut_view(paper, steel, axes, origin, (145, 687, W * 0.43, H - 1035))
    paper.text(92, 617, f"1:{den} at A1   /   Mid-plane of the filled root opening", 16)

    # Show the upper flange outside the web. Its weld shape and both adjacent
    # pieces come from the saved IFC, with a small presentation window around it.
    top = max(welds, key=lambda p: np.mean([p["start"][2], p["end"][2]]))
    p0, p1 = np.array(top["start"]), np.array(top["end"])
    sample = p0 + 0.27 * (p1 - p0)
    glimpse = max(36.0, 3.0 * top["throat_mm"])
    nearby = {}
    for k in joint["members"]:
        nearby.update(paper.scene.selected([k], "rafter" if k == bracket["id"] else "steel", sample, glimpse))
    for k in steel:
        nearby.update(paper.scene.selected([k], "weld", sample, glimpse))
    cross = view_axes(unit(p1 - p0))
    paper.label(W * 0.53, H - 244, "B-B   /   Through the upper root joint")
    scale, glance, sizes = cut_view(
        paper, nearby, cross, sample, (W * 0.55, 702, W * 0.37, H - 1060), top["id"]
    )
    paper.text(W * 0.53, 617, f"1:{scale} at A1   /   {top['id']}", 16)
    paper.line((84, 576), (W - 84, 576), width=1.0)
    paper.label(90, 523, "Weld metal in section A-A")
    y = 469
    for p in sorted(welds, key=lambda p: p["id"]):
        y = paper.paragraph(
            93,
            y,
            W * 0.30,
            f"{p['id']}   |   {p['throat_mm']:g} mm throat   |   {areas.get(p['id'], 0):,.0f} mm² face",
            17,
        )
    closures = joint["parameters"].get("closure_plate_ids") or []
    closure_set = {p["id"] for p in joint.get("parts", []) if p["kind"] == "plate" and p["id"] in closures}
    box_areas = {}
    if closure_set:
        stock = paper.scene.selected([bracket["id"]], "rafter")
        stock.update(paper.scene.selected(sorted(closure_set), "plate"))
        station = np.mean([bracket["start"], bracket["end"]], axis=0)
        scale, box_areas, _ = cut_view(
            paper, stock, axes, station, (W * 0.32, 185, W * 0.16, 262), dimension_id=""
        )
        paper.text(W * 0.31, 158, "C-C   /   Mid-bracket steel", 14, bold=True)
        paper.text(W * 0.31, 134, f"1:{scale} at A1", 13)
    x = W * 0.53
    paper.label(x, 523, "Bracket root and qualification")
    y = paper.paragraph(x, 465, W * 0.42, joint.get("description") or bracket["id"], 16)
    note = joint["parameters"].get("weld_intervention")
    if note:
        y = paper.paragraph(x, y - 5, W * 0.42, note, 16)
    review = joint["parameters"].get("engineering_review")
    if isinstance(review, str) and review:
        y = paper.paragraph(x, y - 5, W * 0.42, review, 16)
    paper.paragraph(
        x,
        y - 5,
        W * 0.42,
        f"Bracket {bracket['id']}. The indexed support detail {detail} locates the girder, seat and column.",
        15,
    )
    return dict(
        sheet=number,
        kind="weld_interface",
        joint=joint["id"],
        occurrences=occurrences,
        part_ids=sorted(steel),
        section_areas_mm2=areas,
        closeup_areas_mm2=glance,
        closeup_weld=top["id"],
        closeup_width_depth_mm=sizes,
        engineering_review=review,
        closure_parts=sorted(closure_set),
        bracket_stock=bracket["id"],
        bracket_section_areas_mm2=box_areas,
    )


def key_sheet(paper, number, joint, occurrences, key_plates, detail):
    paper.sheet(
        number,
        "Below-plate shear key",
        "key_interface",
        f"{joint['id']}   |   {len(occurrences)} matching supports   |   {detail}",
    )
    keys = {p["id"]: (paper.scene.bodies[p["id"]], "plate") for p in key_plates}
    lower, upper = extents(keys)
    center = (lower + upper) / 2
    radius = max(upper - lower)
    all_parts = dict(keys)
    for p in joint["parts"]:
        if p["kind"] == "bolt":
            all_parts.update(paper.scene.selected([p["id"]], "bolt"))
    paper.label(88, H - 244, "A-A   /   Anchor and key plan below the base plate")
    den, plan_cut, _ = cut_view(
        paper, all_parts, np.eye(3), center, (140, 671, W * 0.43, H - 1017), dimension_id=""
    )
    # Dimension the complete key cross, excluding the wider anchor ring.
    patches = section(keys, np.eye(3), center)
    if patches and paper.last_transform:
        s, off = paper.last_transform
        tr = lambda xy: np.asarray(xy) * s + off
        pts = np.concatenate([r for _, _, p in patches for r in p.rings])
        a, b = pts.min(axis=0), pts.max(axis=0)
        paper.dimension(tr, a, [b[0], a[1]], -33, 0)
        paper.dimension(tr, a, [a[0], b[1]], -36, 1)
    paper.text(90, 607, f"1:{den} at A1   /   Horizontal cut at EL {center[2]:,.0f} mm", 16)
    face = next((p for p in joint["parts"] if p["kind"] == "plate" and len(p.get("openings", [])) >= 2), None)
    front = dict(keys)
    if face:
        front.update(paper.scene.selected([face["id"]], "steel", center, radius))
    paper.label(W * 0.53, H - 244, "B-B   /   Key penetration below the plate")
    reference = max(key_plates, key=lambda p: paper.scene.bodies[p["id"]].volume())
    # Choose the direction along the long axis of the first blade from its
    # source outline, independent of the global orientation of a rotated base.
    xy = np.array(reference["outline"])[:, :2]
    _, _, axes = np.linalg.svd(xy - xy.mean(axis=0), full_matrices=False)
    normal = np.r_[axes[1], 0.0]
    den, elevation, _ = cut_view(
        paper, front, view_axes(normal), center, (W * 0.55, 711, W * 0.38, H - 1090), reference["id"]
    )
    paper.text(W * 0.53, 607, f"1:{den} at A1   /   {reference['id']}", 16)
    paper.line((84, 574), (W - 84, 574), width=1.0)
    paper.label(90, 524, "Welded key assembly")
    paper.diagram(surfaces(keys, ISO, center, detail=True), (105, 143, W * 0.43, 310), scale_on_paper=False)
    x = W * 0.53
    y = 523
    paper.label(x, y, "Key and anchor group")
    y -= 49
    for p in key_plates:
        y = paper.paragraph(
            x, y, W * 0.42, f"{p['id']}   |   {p['thickness_mm']:g} mm steel   |   {p['material']}", 16
        )
    params = joint["parameters"]
    if "key_arm_span_mm" in params and "key_setting_angle_deg" in params:
        y = paper.paragraph(
            x,
            y - 4,
            W * 0.42,
            f"Principal key span {params['key_arm_span_mm']:,.0f} mm, set {params['key_setting_angle_deg']:g} degrees to the project axes.",
            16,
        )
    shaft_count = sum(p["kind"] == "bolt" and p["id"] in plan_cut for p in joint["parts"])
    y = paper.paragraph(
        x,
        y - 7,
        W * 0.42,
        f"Key steel elevation {lower[2]:,.0f} to {upper[2]:,.0f} mm. The plan cuts through {shaft_count} anchor shafts at this location.",
        16,
    )
    y = paper.paragraph(
        x,
        y - 3,
        W * 0.42,
        f"Specified penetration into the pedestal {joint['parameters']['shear_key_penetration_mm']:g} mm."
        + (
            f" Bearing grout {joint['parameters']['grout_mm']:g} mm."
            if "grout_mm" in joint["parameters"]
            else ""
        ),
        16,
    )
    paper.paragraph(
        x,
        y - 7,
        W * 0.42,
        f"Base, grout and pedestal section and setting-out dimensions appear on {detail}.",
        15,
    )
    return dict(
        sheet=number,
        kind="key_interface",
        joint=joint["id"],
        occurrences=occurrences,
        part_ids=sorted(keys),
        section_areas_mm2=plan_cut,
        elevation_areas_mm2=elevation,
        physical_xyz_min_mm=lower.tolist(),
        physical_xyz_max_mm=upper.tolist(),
    )


def draw_interfaces(paper):
    details = []
    roots = defaultdict(list)
    keys = []
    for i, (joint, group) in enumerate(paper.groups, 1):
        params = joint.get("parameters", {})
        mark = f"D-{i:03}"
        if params.get("root_opening_mm"):
            bracket = next(
                (paper.members[k] for k in joint["members"] if "bracket" in paper.members[k]["role"].lower()),
                None,
            )
            welds = root_welds(joint, bracket) if bracket else []
            if bracket and welds:
                weld_stock = tuple(
                    sorted(
                        (
                            p["material"],
                            p["throat_mm"],
                            p.get("width_mm", p["throat_mm"]),
                            round(dist(p["start"], p["end"]), 2),
                        )
                        for p in welds
                    )
                )
                note = params.get("engineering_review")
                note = note if isinstance(note, str) else ""
                roots[(joint.get("unit", ""), bracket["profile"], weld_stock, note)].append(
                    (joint, group, bracket, welds, mark)
                )
        if params.get("shear_key_penetration_mm"):
            blades = [
                p
                for p in joint.get("parts", [])
                if p["kind"] == "plate" and "key" in p["id"][len(joint["id"]) :].casefold()
            ]
            if blades:
                keys.append((joint, group, blades, mark))
    for i, rows in enumerate(roots.values(), 1):
        joint, _, bracket, welds, mark = rows[0]
        occurrences = [c["id"] for _, group, _, _, _ in rows for c in group]
        details.append(bracket_weld_sheet(paper, f"W-{i:03}", joint, occurrences, bracket, welds, mark))
    for i, (joint, group, blades, mark) in enumerate(keys, 1):
        details.append(key_sheet(paper, f"K-{i:03}", joint, [c["id"] for c in group], blades, mark))
    return details
