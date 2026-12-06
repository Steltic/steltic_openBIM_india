"""Coordinate frames for physical section axes and arbitrary planar hosts, in mm."""

import math


EPS = 1e-7


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    ax, ay, az = a
    bx, by, bz = b
    return (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)


def unit(vector):
    length = math.hypot(*vector)
    if length < EPS:
        raise ValueError("zero length or parallel frame directions")
    return tuple(v / length for v in vector)


def frame(start, end, direction=None):
    """IFC local X is section width, local Y is depth and local Z is the axis."""
    z = unit(sub(end, start))
    if direction is None:
        width = cross((0, 0, 1), z)
        direction = (1, 0, 0) if math.hypot(*width) < EPS else width
    x = unit(sub(direction, tuple(dot(direction, z) * v for v in z)))
    return x, cross(z, x), z


def annular_weld_boundaries(part):
    """Machined circumferential groove, expressed in the axis-normal plane."""
    return [[(d/2*math.cos(i*math.tau/96),d/2*math.sin(i*math.tau/96)) for i in range(96)]
            for d in (part["outer_diameter_mm"],part["inner_diameter_mm"])]


def weld_outline(part):
    """Effective weld metal in the local width/depth plane, in millimetres."""
    if part.get("weld_type") == "annular_cjp":
        return annular_weld_boundaries(part)[0]
    if "section_outline_mm" in part:
        return part["section_outline_mm"]
    if part.get("weld_type", "fillet") == "cjp":
        y = part["throat_mm"] / 2
        x = part.get("width_mm", part["throat_mm"]) / 2
        return [(-x, -y), (x, -y), (x, y), (-x, y)]
    leg = part["leg_mm"]
    return [(0., 0.), (leg, 0.), (part.get("second_leg_x_mm", 0.), part.get("second_leg_y_mm", leg))]


def plane(ring):
    """Right-handed plane whose normal follows the ordered outer boundary."""
    origin = ring[0]
    x = unit(sub(ring[1], origin))
    normal = tuple(sum(cross(sub(p, origin), sub(q, origin))[i]
                       for p, q in zip(ring, (*ring[1:], ring[0]))) for i in range(3))
    z = unit(normal)
    return origin, x, cross(z, x), z


def project(ring, basis):
    origin, x, y, z = basis
    points = []
    for p in ring:
        delta = sub(p, origin)
        if abs(dot(delta, z)) > 0.01:
            raise ValueError("vertices depart from their panel plane by more than 0.01 mm")
        points.append((dot(delta, x), dot(delta, y)))
    return points


def member_body_ends(member):
    """Physical end planes along the native analysis axis, in global mm."""
    a,b=member["start"],member["end"]
    if "end_cutbacks_mm" not in member:
        return a,b
    start,end=member["end_cutbacks_mm"]
    direction=unit(sub(b,a))
    return ([v+start*k for v,k in zip(a,direction)],[v-end*k for v,k in zip(b,direction)])


def counterbore_tools(row):
    """Two optional axial recesses in a circular through-opening of a single machined part."""
    if not row.get('counterbores'):
        return []
    from shapely.geometry import Point, Polygon
    basis=plane(row['outline']);origin,x,y,normal=basis
    outer=Polygon(project(row['outline'],basis));holes=[Polygon(project(h,basis)) for h in row.get('openings',[])]
    seen=set();recesses=[];tools=[];thick=row['thickness_mm']
    for entry in row['counterbores']:
        idx=entry['opening'];radius=entry['diameter_mm']/2
        near,far=entry.get('near_depth_mm',0.),entry.get('far_depth_mm',0.)
        if type(idx) is not int or not 1<=idx<=len(holes) or idx in seen or not all(math.isfinite(v) for v in (radius,near,far)):
            raise ValueError(f"{row['id']}: invalid or repeated counterbored opening")
        if min(near,far)<0 or not 0<near+far<thick:
            raise ValueError(f"{row['id']}: counterbore must leave a positive uncut land")
        hole=holes[idx-1];cx,cy=hole.centroid.coords[0];c=Point(cx,cy);vertices=list(hole.exterior.coords[:-1]);radii=[math.dist((cx,cy),p) for p in vertices]
        if (len(vertices)<12 or max(radii)-min(radii)>.02 or radius<=max(radii)+.002
                or outer.boundary.distance(c)<=radius or any(v.distance(c)<=radius for i,v in enumerate(holes,1) if i!=idx)
                or any(c.distance(old)<=radius+r for old,r in recesses)):
            raise ValueError(f"{row['id']}: circular counterbore must leave material around a concentric through-hole")
        seen.add(idx);recesses.append((c,radius))
        base=[p+cx*i+cy*j for p,i,j in zip(origin,x,y)]
        def at(depth):return [v+depth*n for v,n in zip(base,normal)]
        for side,a,b in [('near',0.,near),('far',thick,thick-far)]:
            if a!=b:
                tools.append(dict(id=f'counterbore-{idx}-{side}',kind='bore',opening=idx,side=side,
                                  diameter_mm=2*radius,start=at(a),end=at(b)))
    return tools


def machined_plate_rings(row):
    """Paired world-space contours on the real end faces of each machined surface."""
    normal=plane(row['outline'])[3];thick=row['thickness_mm']
    def offset(ring,d):return [[v+d*n for v,n in zip(p,normal)]for p in ring]
    yield row['outline'],offset(row['outline'],thick)
    entries={r['opening']:r for r in row.get('counterbores',[])}
    for idx,hole in enumerate(row.get('openings',[]),1):
        spec=entries.get(idx,{})
        yield offset(hole,spec.get('near_depth_mm',0.)),offset(hole,thick-spec.get('far_depth_mm',0.))
    for tool in counterbore_tools(row):
        a,b=tool['start'],tool['end'];x,y,_=frame(a,b);r=tool['diameter_mm']/2
        def ring(p):return [[v+r*(u*math.cos(i*math.tau/48)+w*math.sin(i*math.tau/48)) for v,u,w in zip(p,x,y)] for i in range(48)]
        yield ring(a),ring(b)
