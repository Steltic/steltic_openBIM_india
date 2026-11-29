"""Read each HR5 M16 shaft and its three mating openings from the delivered IFC."""
import math

import numpy as np
from ifcopenshell.util.placement import get_axis2placement,get_local_placement
from shapely.geometry import Point,Polygon


def solid(product):
    rep=next(r for r in product.Representation.Representations if r.RepresentationIdentifier=='Body')
    item=rep.Items[0]
    matrix=get_local_placement(product.ObjectPlacement)
    if item.Position:matrix=matrix@get_axis2placement(item.Position)
    return item,matrix


def verify(data,products):
    ends=0
    checked=0
    clearance=float('inf')
    offset=0.
    failures=[]
    def expect(condition,key,issue):
        if not condition:failures.append({'key':key,'finding':issue})
    for joint in data['connections']:
        if joint['type']!='purlin bearing':continue
        for index,mid in enumerate(joint['members'][1:],1):
            ends+=1
            key=joint['id']+'-P'+str(index)
            for bolt_index in (1,2):
                try:
                    bid=key+f'-B{bolt_index}'
                    shank,basis=solid(products[bid])
                    length=shank.Depth
                    radius=shank.SweptArea.Radius
                    axis=basis[:3,2];start=basis[:3,3]
                    expect(abs(radius-8)<.01 and abs(length-32)<.02,bid,'M16 shank or grip')
                    expect(abs(abs(start[1]-joint['at'][1])-32)<.02,bid,'end station')
                    refs=[(key+'-FIN/opening/'+str(bolt_index),key+'-FIN',7,32),
                          (key+f'-WASH{bolt_index}/opening/1',key+f'-WASH{bolt_index}',0,4),
                          (mid+'/void/'+key+f'-WH{bolt_index}',mid,3,8)]
                    for tag,host,lo,hi in refs:
                        opening=products[tag]
                        holes=opening.VoidsElements
                        expect(len(holes)==1 and holes[0].RelatingBuildingElement.Tag==host,tag,'void host')
                        item,mat=solid(opening)
                        expect(abs(np.dot(axis,mat[:3,2]))>.999999,tag,'bore normal')
                        section=item.SweptArea
                        local=(np.linalg.inv(mat)@np.array([*start,1]))[:2]
                        if section.is_a('IfcCircleProfileDef'):
                            distance=float(np.linalg.norm(local))
                            radial=section.Radius-distance-radius
                            expect(abs(section.Radius-9)<.02,tag,'web hole diameter')
                        else:
                            area=Polygon([p.Coordinates for p in section.OuterCurve.Points])
                            target=Point(local)
                            distance=area.centroid.distance(target)
                            radial=area.boundary.distance(target)-radius if area.covers(target) else -radius
                        clearance=min(clearance,radial);offset=max(offset,distance)
                        near=np.dot(mat[:3,3]-start,axis)
                        far=near+np.dot(mat[:3,2],axis)*item.Depth
                        expect(max(abs(min(near,far)-lo),abs(max(near,far)-hi))<.03,tag,'axial stack and end clearance')
                        expect(distance<.03 and radial>=.60,tag,'shaft centering and radial clearance')
                    checked+=1
                except (AttributeError,KeyError,StopIteration,TypeError,ValueError,IndexError) as exc:
                    failures.append({'key':key,'finding':str(exc)})
    expect((ends,checked)==(360,720),'IN_Ex5','all replacements and both shafts')
    return dict(status='pass' if not failures else 'fail',purlin_ends=ends,bolts_checked=checked,
                host_openings_checked=3*checked,minimum_radial_clearance_mm=round(clearance,4) if math.isfinite(clearance) else None,
                maximum_axis_offset_mm=round(offset,4),failures=failures[:50],failure_count=len(failures))
