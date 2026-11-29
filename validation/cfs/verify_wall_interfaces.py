"""Verify each reissued wall clip at its physical member end and across its drilled web."""
from collections import Counter, defaultdict
import math

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from steltic_openbim_india.geometry import dot, frame, member_body_ends, plane, project, sub, unit
from steltic_openbim_india.profiles import section_polygons


def verify(model):
    members={m['id']:m for m in model['members']}
    relations=defaultdict(list);issues=[]; counts=Counter()
    positions={};profiles={}
    for joint in model['connections']:
        for mid in joint['members']:
            relations[mid].append(joint)
    def issue(key,why):
        if len(issues)<25:issues.append(dict(id=key,reason=why))
        counts['issues']+=1
    def physical_point(member,q):
        key=member['id'];label=member['profile']
        if label not in profiles:
            section=unary_union(section_polygons(model['profiles'][label]))
            profiles[label]=(section,section.boundary)
        if key not in positions:
            a,b=member_body_ends(member)
            positions[key]=(a,math.dist(a,b),*frame(a,b,member.get('ref_direction')))
        a,length,u,v,w=positions[key];d=sub(q,a)
        return -.03<=dot(d,w)<=length+.03,Point(dot(d,u),dot(d,v)),profiles[label]
    for j in model['connections']:
        if j['type'] not in {'Stud slip head clip','Stud bearing foot clip','Girt packed shear cleat'}:continue
        counts['joints']+=1
        m,host=[members[x] for x in j['members']]
        a,b=member_body_ends(m)
        head=j['type']=='Stud slip head clip'
        idx=0 if math.dist(a,j['at'])<math.dist(b,j['at']) else 1
        end,other=((a,b),(b,a))[idx]
        if abs(math.dist(j['at'],end)-(25. if head else 0.))>.03:
            issue(j['id'],'physical end differs from receiving face or movement gap')
        inside=unit(sub(other,end))
        for old in relations[m['id']]:
            if old['type'] in {'Stud slip head clip','Stud bearing foot clip','Girt packed shear cleat'}: continue
            if dot(sub(old['at'],end),inside)<-.03:issue(j['id'],'original joint datum beyond cut '+old['id'])
        holes=[h for h in m.get('member_voids',[]) if h.get('connection')==j['id']]
        pins=[p for p in j['parts'] if p['kind']=='bolt']
        plates=[p for p in j['parts'] if p['kind']=='plate']
        welds=[p for p in j['parts'] if p['kind']=='weld']
        if len(holes)!=len(pins) or len(pins)!=2 or len(welds)!=4 or len(plates)!=(2 if j['type']=='Girt packed shear cleat' else 1):
            issue(j['id'],'missing drilled web, pin, seat or root weld');continue
        for weld in welds:
            if any(abs(dot(sub(weld[k],j['at']),inside))>.02 for k in ('start','end')):
                issue(weld['id'],'root weld misses member-end plane')
            pts=[weld['start'],weld['end'],[(a+b)/2 for a,b in zip(weld['start'],weld['end'])]]
            for q in pts:
                within,point,(_,skin)=physical_point(host,q)
                if not within or skin.distance(point)>.03:
                    issue(weld['id'],'root weld leaves the actual receiving section');break
        for pin in pins:
            pa=pin['start'];axis=unit(sub(pin['end'],pa));pinlen=math.dist(pa,pin['end'])
            def station(q):return dot(sub(q,pa),axis)
            def on_axis(q):
                t=station(q)
                return -.02<=t<=pinlen+.02 and math.dist(q,[x+t*v for x,v in zip(pa,axis)])<.02
            matches=[h for h in holes if all(on_axis(h[k]) for k in ('start','end')) and h['diameter_mm']>pin['diameter_mm']]
            if len(matches)!=1:issue(pin['id'],'no unique coaxial through-web bore');continue
            h=matches[0]
            mid=[(a+b)/2 for a,b in zip(h['start'],h['end'])]
            within,point,(material,_)=physical_point(m,mid)
            if not within or not material.covers(point):issue(pin['id'],'bore center misses target web steel')
            if dot(sub(h['start'],end),inside)<h['diameter_mm']/2-.03:
                issue(pin['id'],'hole breaks through the cut end')
            for pl in plates:
                base,x,y,n=plane(pl['outline'])
                if abs(dot(axis,n))<.999:issue(pin['id'],'pin not normal to cleat');continue
                t=dot(sub(base,pa),n)/dot(axis,n)
                q=[k+t*v for k,v in zip(pa,axis)]
                point=Point(dot(sub(q,base),x),dot(sub(q,base),y))
                openings=[Polygon(project(r,(base,x,y,n))) for r in pl.get('openings',[])]
                if not any(r.covers(point) and r.boundary.distance(point)>pin['diameter_mm']/2+.05 for r in openings):
                    issue(pin['id'],'pin clips steel at nominal position');continue
                st2=t+pl['thickness_mm']/dot(axis,n)
                if min(t,st2)<-.03 or max(t,st2)>pinlen+.03:
                    issue(pin['id'],'pin does not pass both plate faces')
            counts['coaxial_web_bores']+=1
    return dict(passed=not issues,clip_joints=counts['joints'],coaxial_web_bores=counts['coaxial_web_bores'],
                issues=counts['issues'],first_issues=issues)
