"""Check drilled and slotted steel against the reopened IFC occurrence mesh."""
import ifcopenshell.geom
import ifcopenshell.util.placement as placement
import numpy as np
import manifold3d as manifold
from shapely.geometry import Point, Polygon, box
from .member_clashes import closed_solid, VOLUME_TOLERANCE_MM3


def mesh(settings,entity):
    shape=ifcopenshell.geom.create_shape(settings,entity)
    geometry=getattr(shape,"geometry",shape)
    vertices=np.asarray(geometry.verts).reshape(-1,3)*1000.
    return vertices,np.asarray(geometry.faces).reshape(-1,3)


def stock_length(triangles,p,q):
    """Lengths inside closed triangulated material along a finite drill line."""
    length=float(np.linalg.norm(q-p))
    direction=(q-p)/length
    a=triangles[:,0]
    u,v=triangles[:,1]-a,triangles[:,2]-a
    h=np.cross(direction,v)
    det=(u*h).sum(axis=1)
    valid=np.abs(det)>1e-8
    inv=np.divide(1.,det,out=np.zeros_like(det),where=valid)
    offset=p-a
    s=(offset*h).sum(axis=1)*inv
    r=np.cross(offset,u)
    t=(r*direction).sum(axis=1)*inv
    distances=(r*v).sum(axis=1)*inv
    hits=np.unique(distances[valid & (s>=-1e-8) & (t>=-1e-8) & (s+t<=1+1e-8)].round(5))
    return sum(max(0.,min(length,b)-max(0.,a)) for a,b in zip(hits[::2],hits[1::2]))


def slot_probes(shell):
    """Sample removed material near every boundary, including re-entrant corners."""
    center=shell.representative_point()
    samples=[(center.x,center.y)]
    for ring in (shell.exterior,*shell.interiors):
        vertices=list(ring.coords[:-1])
        for i,(x,y) in enumerate(vertices):
            old=Point(.95*x+.05*center.x,.95*y+.05*center.y)
            if shell.contains(old):
                samples.append((old.x,old.y))
            # A line toward the global centre need not stay inside a concave
            # cut. Intersect a local window with the actual cutter, which also
            # keeps probes on the material-removal side of internal islands.
            prev=Point(vertices[i-1])
            nxt=Point(vertices[(i+1)%len(vertices)])
            vertex=Point(x,y)
            radius=.1*min(vertex.distance(prev),vertex.distance(nxt))
            if radius<=0:
                continue
            nearby=shell.intersection(box(x-radius,y-radius,x+radius,y+radius))
            sample=nearby.representative_point()
            if not shell.contains(sample):
                raise ValueError("Cannot place an interior probe near the declared slot corner")
            samples.append((sample.x,sample.y))
    return samples


def check(row,obj,body,settings,matrix,expect,cache,plate_tools=None):
    local_to_world=matrix(obj.ObjectPlacement)
    to_host=np.linalg.inv(local_to_world)
    def xyz(mat,p):
        return (mat @ [*p,1.])[:3]
    relations=obj.HasOpenings
    if plate_tools is not None:
        relations=[r for r in relations if r.RelatedOpeningElement.Name.startswith(row['id']+'/void/')]
    openings={r.RelatedOpeningElement.Name:r.RelatedOpeningElement for r in relations}
    declared=row.get("member_voids",[]) if plate_tools is None else plate_tools
    expect(len(openings)==len(relations)==len(declared),"member opening inventory",row["id"])
    if not declared:
        return
    samples=[]
    signature=[]
    for feature in declared:
        key=f"{row['id']}/void/{feature['id']}"
        op=openings.get(key)
        if op is None:
            expect(False,"missing member opening",key)
            continue
        expect(op.ObjectType==feature["kind"] and op.Description==feature.get("connection"),"member void and joint identity",key)
        cut=op.Representation.Representations[0].Items[0]
        mat=matrix(op.ObjectPlacement) @ placement.get_axis2placement(cut.Position)
        rel=to_host @ mat
        z=np.asarray(cut.ExtrudedDirection.DirectionRatios)*cut.Depth
        signature.append((cut.id(),tuple(rel.round(5).flat)))
        if feature["kind"]=="bore":
            fit=(cut.SweptArea.is_a("IfcCircleProfileDef") and abs(2*cut.SweptArea.Radius-feature["diameter_mm"])<.02)
            expect(fit and np.max(np.abs(mat[:3,3]-feature["start"]))<.02 and
                   np.max(np.abs(xyz(mat,z)-feature["end"]))<.02,"member bore size and position",key)
            xy=[(0.,0.)]
        else:
            shell=Polygon([pt.Coordinates for pt in cut.SweptArea.OuterCurve.Points],
                          [[pt.Coordinates for pt in curve.Points] for curve in getattr(cut.SweptArea,"InnerCurves",())])
            inv=np.linalg.inv(mat)
            rings=[[xyz(inv,p) for p in ring] for ring in [feature["outline"],*feature.get("openings",[])]]
            geom=Polygon([p[:2] for p in rings[0]],[[p[:2] for p in ring] for ring in rings[1:]])
            normal=np.zeros(3)
            vertices=np.asarray(feature["outline"])
            for a,b in zip(vertices,np.roll(vertices,-1,axis=0)):
                normal+=np.cross(a-vertices[0],b-vertices[0])
            normal/=np.linalg.norm(normal)
            expect(shell.symmetric_difference(geom).area<max(.01,shell.length*1e-6) and
                   all(abs(p[2])<.02 for ring in rings for p in ring) and
                   np.linalg.norm((mat[:3,:3]@z)-normal*feature["thickness_mm"])<.02,
                   "member slot set-out and thickness",key)
            xy=slot_probes(shell)
        samples.append((key,[(xyz(rel,[x,y,0.]),xyz(rel,np.array([x,y,0.])+z)) for x,y in xy],
                        cut,to_host @ matrix(op.ObjectPlacement)))
    token=(body.id(),tuple(signature))
    if token not in cache:
        if len(cache)>=40:
            cache.pop(next(iter(cache)))
        raw=mesh(settings,body)
        drilled=mesh(settings,obj)
        cache[token]=(raw[0][raw[1]],drilled[0][drilled[1]])
    before,after=cache[token]
    parent_solids=None
    for key,probes,cut,opening_to_host in samples:
        along=[(stock_length(before,p,q),stock_length(after,p,q)) for p,q in probes]
        stock_probes=[b for a,b in along if a>.05]
        if stock_probes:
            removed=all(b<.05 for b in stock_probes)
        else:
            # A mitre saw's centreline can pass through the hollow part of an
            # RHS while all corner probes miss its outside walls. Compare the
            # entire saved tool with both the blank and the finished occurrence.
            if parent_solids is None:
                parent_solids=[]
                for triangles in (before,after):
                    vertices,indices=np.unique(triangles.reshape(-1,3),axis=0,return_inverse=True)
                    parent_solids.append(closed_solid(vertices,indices.reshape(-1,3),row['id']))
            cutter=closed_solid(*mesh(settings,cut),key).transform(opening_to_host[:3])
            intersections=[s^cutter for s in parent_solids]
            if any(s.status()!=manifold.Error.NoError for s in intersections):
                raise ValueError(f"{key}: the saved cutter and its parent could not be intersected")
            volumes=[s.volume() for s in intersections]
            removed=volumes[0]>VOLUME_TOLERANCE_MM3 and abs(volumes[1])<=VOLUME_TOLERANCE_MM3
        expect(removed,"specified cut removes actual parent steel",key)
