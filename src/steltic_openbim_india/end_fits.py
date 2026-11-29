"""Physical stop planes supplied by the India producers' detailed connections, in mm."""
from collections import defaultdict
from dataclasses import dataclass
import math

from shapely.geometry import Point, Polygon

from .geometry import dot, frame, member_body_ends, plane, project, sub


@dataclass(frozen=True)
class EndFit:
    joint: str
    plates: tuple
    end: int
    point: tuple
    inward: tuple


def connection_fits(data, conflicts=None):
    members = {row["id"]: row for row in data["members"]}
    result = defaultdict(list)
    bearings = defaultdict(list)
    for joint in data.get("connections", []):
        if "bearing" in joint["type"].casefold():
            plates = [part for part in joint.get("parts", []) if part["kind"] == "plate"]
            for key in joint["members"]:
                bearings[key].extend(plates)
    for joint in data.get("connections", []):
        kind = joint["type"].casefold()
        plates = [p for p in joint.get("parts", []) if p["kind"] == "plate"]
        group = [members[k] for k in joint["members"] if k in members]
        if kind in ("portal knee", "apex splice", "rafter splice", "canopy root"):
            ids = {joint["id"] + "-EP1", joint["id"] + "-EP2"}
            plates = [p for p in plates if p["id"] in ids]
            expected = 2 if kind in ("apex splice", "rafter splice") else 1
            if len(plates) != expected:
                continue
            group = [m for m in group if m["role"].casefold() in ("rafter", "gable rafter", "canopy")]
            fin = False
        elif kind == "column splice" and joint.get("parameters", {}).get("division_plate_mm"):
            if len(plates) != 1 or abs(plates[0]["thickness_mm"] - joint["parameters"]["division_plate_mm"]) > .02:
                continue
            group = [m for m in group if m["role"].casefold() == "column"]
            fin = False
        elif kind in ("beam shear connection", "moment connection"):
            if not any(m["role"].casefold() == "column" for m in group):
                continue
            group = [m for m in group if m["role"].casefold() == "beam"]
            fin = True
        else:
            continue
        for row in group:
            fit = plate_stop(row, joint, plates, fin)
            if fit:
                affected = []
                for bearing in bearings[row["id"]]:
                    normal = plane(bearing["outline"])[3]
                    far_face = dot(fit.inward, normal)*bearing["thickness_mm"]
                    nearest = min(dot(fit.inward, sub(p,fit.point)) for p in bearing["outline"])
                    if nearest + min(0.,far_face) < -.02:
                        affected.append(bearing["id"])
                if affected:
                    if conflicts is not None:
                        conflicts.append({"member": row["id"], "joint": fit.joint, "end": fit.end,
                                          "end_plates": list(fit.plates), "bearing_parts": sorted(affected)})
                else:
                    result[row["id"]].append(fit)
    return result


def plate_stop(member, joint, plates, fin):
    ends = (member["start"], member["end"])
    end = min(range(2), key=lambda i: math.dist(ends[i], joint["at"]))
    origin, other = ends[end], ends[1-end]
    if math.dist(origin, joint["at"]) > .02:
        return
    width, depth, run = frame(origin, other, member.get("ref_direction"))
    if fin:
        # Perforated twin fins straddle the web. Their coincident root edges
        # give a square stop independently of the analytical column workpoint.
        roots = []
        for plate in plates:
            outline = plate["outline"]
            p, _, _, normal = plane(outline)
            if not plate.get("openings") or abs(dot(normal, width)) < .999999:
                continue
            heights = [dot(depth,sub(v,origin)) for v in outline]
            if min(heights) > .02 or max(heights) < -.02:
                continue
            distances = sorted(dot(run, sub(v, origin)) for v in outline)
            if len(distances) != 4 or distances[1]-distances[0] > .02 or distances[-1]-distances[0] < .02:
                return
            side = dot(width, sub(p, origin)) + dot(width, normal)*plate["thickness_mm"]/2
            roots.append((distances[0], side, plate["id"]))
        if len(roots) != 2 or roots[0][1]*roots[1][1] >= 0 or abs(roots[0][0]-roots[1][0]) > .02:
            return
        distance = max(v[0] for v in roots)
        point = tuple(a + distance*b for a, b in zip(origin, run))
        inward = run
        plate_ids = tuple(sorted(v[2] for v in roots))
    else:
        surfaces = []
        for plate in plates:
            basis = plane(plate["outline"])
            p, x, y, normal = basis
            cosine = dot(run, normal)
            if abs(cosine) < .9:
                return
            along = dot(normal,sub(p,origin))/cosine
            hit = sub(tuple(v+along*w for v,w in zip(origin,run)),p)
            footprint = Polygon(project(plate["outline"],basis))
            if footprint.distance(Point(dot(x,hit),dot(y,hit))) > .02:
                return
            inward = tuple(v if cosine > 0 else -v for v in normal)
            point = tuple(v + (n*plate["thickness_mm"] if cosine > 0 else 0.) for v,n in zip(p, normal))
            distance = dot(inward, sub(point, origin))/abs(cosine)
            surfaces.append((distance, point, inward))
        if not surfaces or any(dot(surfaces[0][2], s[2]) < .999999 for s in surfaces):
            return
        distance, point, inward = max(surfaces, key=lambda s: s[0])
        plate_ids = tuple(sorted(p["id"] for p in plates))
    start, finish = member_body_ends(member)
    nominal = (start, finish)
    # Existing native cutbacks supersede a stop already behind the physical end.
    if (dot(inward, sub(point, nominal[end])) <= .02 or
            dot(inward, sub(nominal[1-end], point)) <= .02):
        return
    return EndFit(joint["id"], plate_ids, end, point, inward)


def local_planes(member, fits):
    origin = member_body_ends(member)[0]
    axes = frame(member["start"], member["end"], member.get("ref_direction"))
    return tuple((tuple(round(dot(fit.inward, axis), 10) for axis in axes),
                  round(dot(fit.inward, sub(fit.point, origin)), 6)) for fit in fits)
