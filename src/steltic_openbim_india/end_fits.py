"""Physical stop planes supplied by the India producers' detailed connections, in mm."""
from collections import defaultdict
from dataclasses import dataclass
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .geometry import dot, frame, member_body_ends, plane, project, sub, unit
from .profiles import section_polygons
from .top_bearing import TopBearings


@dataclass(frozen=True)
class EndFit:
    joint: str
    plates: tuple
    end: int
    point: tuple
    inward: tuple
    receivers: tuple = ()

    @property
    def references(self):
        return self.receivers or self.plates

    def identity(self):
        result={"end":self.end,"joint":self.joint,"plates":list(self.plates)}
        if self.receivers:
            result["receivers"]=list(self.receivers)
        return result


def connection_fits(data, conflicts=None, unsupported_fins=None):
    members = {row["id"]: row for row in data["members"]}
    result = defaultdict(list)
    bearings = defaultdict(list)
    top_bearings = None
    profiles = {}
    for m in members.values():
        for f in m.get("end_fits",[]):
            result[m["id"]].append(EndFit(f["connection"],(),f["end"],tuple(f["point_mm"]),
                                          tuple(unit(f["inward"])),tuple(f["receivers"])))
    for joint in data.get("connections", []):
        if "bearing" in joint["type"].casefold() or joint["type"].casefold() == "purlin cleat":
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
            receivers = [m for m in group if m["role"].casefold() == "column"]
            if not receivers:
                continue
            group = [m for m in group if m["role"].casefold() == "beam"]
            fin = True
        else:
            continue
        for row in group:
            fit = plate_stop(row, joint, plates, fin)
            if fit:
                if any(f.receivers and f.end==fit.end and f.joint==fit.joint for f in result.get(row["id"],())):
                    continue
                if fin:
                    coverage = fin_support(row, fit, plates, receivers, data["profiles"], profiles)
                    if any(c["supported_mm"] < c["root_height_mm"]-.02 for c in coverage):
                        if unsupported_fins is not None:
                            unsupported_fins.append({"member":row["id"], "joint":fit.joint, "end":fit.end,
                                                     "receivers":[c["id"] for c in receivers], "fin_roots":coverage})
                        continue
                affected = []
                if fin:
                    if top_bearings is None:
                        top_bearings = TopBearings(data)
                    affected.extend(top_bearings.affected(row, fit))
                for bearing in bearings[row["id"]]:
                    normal = plane(bearing["outline"])[3]
                    far_face = dot(fit.inward, normal)*bearing["thickness_mm"]
                    nearest = min(dot(fit.inward, sub(p,fit.point)) for p in bearing["outline"])
                    if nearest + min(0.,far_face) < -.02:
                        affected.append(bearing["id"])
                if affected:
                    if conflicts is not None:
                        conflicts.append({"member": row["id"], "joint": fit.joint, "end": fit.end,
                                          "end_plates": list(fit.plates), "bearing_parts": sorted(set(affected))})
                else:
                    result[row["id"]].append(fit)
    return result


def fin_support(beam, fit, plates, receivers, definitions, cache):
    """Check the full root strip against the near face of the declared column steel.

    At a storey joint either shaft can support part of the root. The two probe
    lines lie 0.02 mm either side of the fin root, across its full thickness.
    """
    origin = (beam["start"],beam["end"])[fit.end]
    coverage = []
    for part in plates:
        if part["id"] not in fit.plates:
            continue
        corners = sorted(part["outline"], key=lambda p: dot(fit.inward,sub(p,origin)))[:2]
        low, high = sorted(p[2] for p in corners)
        normal = plane(part["outline"])[3]
        intervals = []
        vertical_edge = math.dist(corners[0][:2],corners[1][:2]) < .02 and abs(normal[2]) < 1e-7
        for column in receivers:
            if not vertical_edge or column.get("member_voids") or column.get("end_profile",column["profile"]) != column["profile"]:
                continue
            a,b = member_body_ends(column)
            if math.dist(a[:2],b[:2]) > .02:
                continue
            z0,z1 = sorted((a[2],b[2]))
            bottom,top = max(low,z0),min(high,z1)
            if top <= bottom:
                continue
            name = column["profile"]
            if name not in cache:
                cache[name] = unary_union(section_polygons(definitions[name]))
            x,y,_ = frame(a,b,column.get("ref_direction"))
            def probe(distance):
                points = []
                for thickness in (0.,part["thickness_mm"]):
                    p = tuple(v + thickness*n + distance*r for v,n,r in zip(corners[0],normal,fit.inward))
                    delta = sub(p,a)
                    points.append((dot(x,delta),dot(y,delta)))
                return LineString(points)
            if cache[name].covers(probe(-.02)) and cache[name].disjoint(probe(.02)):
                intervals.append((bottom,top))
        covered = 0.
        last = low
        for start,stop in sorted(intervals):
            covered += max(0.,stop-max(start,last))
            last = max(last,stop)
        # A nonvertical root needs an explicit 3D detail, even if its Z extent is zero.
        height = math.dist(*corners)
        coverage.append({"plate":part["id"], "root_height_mm":round(height,4), "supported_mm":round(covered,4)})
    return coverage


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
    planes=((tuple(round(dot(fit.inward, axis), 10) for axis in axes),
             round(dot(fit.inward, sub(fit.point, origin)), 6)) for fit in fits)
    # One cut can bear on two different named seats. Preserve every source
    # reference and contact measurement while cutting its physical plane once.
    return tuple(dict.fromkeys(planes))
