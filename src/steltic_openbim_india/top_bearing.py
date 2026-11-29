"""Find existing gravity bearings in the piece removed by a square beam-end fit."""
from collections import defaultdict
from functools import lru_cache

from shapely import STRtree
from shapely.affinity import affine_transform
from shapely.geometry import Polygon

from .geometry import dot, frame, member_body_ends, plane
from .profiles import section_polygons


class TopBearings:
    def __init__(self, data):
        definitions = data["profiles"]

        @lru_cache(maxsize=None)
        def sections(name):
            return section_polygons(definitions[name])

        @lru_cache(maxsize=None)
        def face_edges(name, side_x, side_y, up_x, up_y, top):
            """Horizontal outer edges of each profile component in lateral and vertical coordinates."""
            edges = []
            for polygon in sections(name):
                points = [(u*side_x+v*side_y, u*up_x+v*up_y) for u,v in polygon.exterior.coords]
                height = (max if top else min)(v for _,v in points)
                for (first,z1),(last,z2) in zip(points,points[1:]):
                    if abs(z1-height)<1e-6 and abs(z2-height)<1e-6 and abs(first-last)>1e-6:
                        edges.append((first,last,height))
            return edges

        self.face_edges = face_edges
        layers = defaultdict(list)
        for m in data["members"]:
            a,b = member_body_ends(m)
            x,y,z = frame(a,b,m.get("ref_direction"))
            if abs(z[2]) < 1e-8:
                for elevation,poly in self.strips(m,a,b,False):
                    layers[round(100*elevation)].append((m["id"],poly))
            elif abs(z[2]) > 1-1e-10:
                p = min((a,b),key=lambda v:v[2])
                name = m.get("end_profile",m["profile"]) if p is b else m["profile"]
                for section in sections(name):
                    poly = affine_transform(section,[x[0],y[0],x[1],y[1],p[0],p[1]])
                    layers[round(100*p[2])].append((m["id"],poly))
        for panel in data.get("panels", []):
            ring = panel["outline"]
            if max(p[2] for p in ring)-min(p[2] for p in ring) > .001:
                continue
            normal = plane(ring)[3]
            height = ring[0][2]+min(0.,normal[2]*panel["thickness_mm"])
            poly = Polygon([p[:2] for p in ring],[[p[:2] for p in hole] for hole in panel.get("openings",[])])
            layers[round(100*height)].append((panel["id"],poly))
        self.layers = {}
        for elevation,items in layers.items():
            tags,shapes = zip(*items)
            self.layers[elevation] = (tags,STRtree(shapes))

    def strips(self, member, a, b, top):
        x,y,z = frame(a,b,member.get("ref_direction"))
        side = (-z[1],z[0],0.)
        sx,sy = dot(side,x),dot(side,y)
        for first,last,h in self.face_edges(member["profile"],round(sx,9),round(sy,9),round(x[2],9),round(y[2],9),top):
            yield a[2]+h, Polygon([(p[0]+u*side[0],p[1]+u*side[1]) for p,u in
                                   ((a,first),(a,last),(b,last),(b,first))])

    def affected(self, member, fit):
        if abs(fit.inward[2]) > 1e-8:
            return []
        start,end = member_body_ends(member)
        # Keep the native section orientation for a cut at either end.
        a,b = (start,fit.point) if fit.end == 0 else (fit.point,end)
        affected = set()
        for height,removed in self.strips(member,a,b,True):
            level = round(100*height)
            for z in range(level-2,level+3):
                if z not in self.layers:
                    continue
                tags,tree = self.layers[z]
                for index in tree.query(removed):
                    if tags[index] != member["id"] and removed.intersection(tree.geometries[index]).area > .01:
                        affected.add(tags[index])
        return sorted(affected)
