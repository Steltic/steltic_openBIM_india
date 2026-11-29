"""Fit nonbearing infill studs to a real horizontal beam flange.

The beam workline, stud worklines, profiles and native full-height load envelopes
are retained. A slip head is free to move vertically. The foot bears on its
seat. Each fitted clip attaches to a real flange with a welded root and two pins. Unavailable supports are reported without changing them.
"""
from collections import Counter, defaultdict
import math

from shapely.geometry import LineString, Point, box
from connection_parts import bolt, plate
from shapely.strtree import STRtree

from bearings import Sections
from steltic_openbim_india.geometry import cross, dot, frame, member_body_ends, plane


UP = (0., 0., 1.)
TOL = .02
SOFFIT = 25.  # nominal head movement to either side of the installation position
CLEAR = .5   # lateral clearance to each cheek before contact
WELD = 6.


def xyz(origin, axes, offsets):
    return [round(p + sum(n[i]*v for n,v in zip(axes,offsets)), 5)
            for i,p in enumerate(origin)]


def bounds(points):
    return tuple(min(p[i] for p in points) for i in range(3)) + tuple(max(p[i] for p in points) for i in range(3))


def slab_hit(lo,hi,a,b,ext):
    """Segment intersecting a box enlarged by the section's world-coordinate envelope."""
    t0,t1=0.,1.
    for k in range(3):
        l,h=lo[k]-ext[k+3]+TOL,hi[k]-ext[k]-TOL
        d=b[k]-a[k]
        if abs(d)<.00001:
            if not l<a[k]<h:return False
        else:
            s,e=sorted(((l-a[k])/d,(h-a[k])/d))
            t0,t1=max(s,t0),min(e,t1)
            if t0>t1:return False
    return True


class Clearance:
    def __init__(self,model,sections):
        self.items=[]
        ax_ext={}
        for m in model['members']:
            a,b=member_body_ends(m)
            label,polys=sections.profile(m)
            axes=frame(a,b,m.get('ref_direction'))[:2]
            key=(label,axes)
            if key not in ax_ext:
                ax_ext[key]=bounds(
                    [xyz((0,0,0),axes,p) for poly in polys for p in list(poly.exterior.coords)])
            ext=ax_ext[key]
            bnd=tuple(min(a[i],b[i])+ext[i] for i in range(3))+tuple(max(a[i],b[i])+ext[i+3] for i in range(3))
            self.items.append((m['id'],bnd,(a,b,ext)))
        for p in [*model['panels'],*(part for c in model['connections'] for part in c.get('parts',[]))]:
            if 'outline' in p:
                v=plane(p['outline'])[3]
                pts=p['outline']+[xyz(x,(v,),(p['thickness_mm'],)) for x in p['outline']]
                self.items.append((p['id'],bounds(pts),None))
            else:
                r=p.get('diameter_mm',0)/2 or p.get('leg_mm') or max(p.get('throat_mm',0),p.get('width_mm',0))
                a,b=p['start'],p['end'];ext=(-r,-r,-r,r,r,r)
                self.items.append((p['id'],tuple(min(a[i],b[i])-r for i in range(3))+
                                   tuple(max(a[i],b[i])+r for i in range(3)),(a,b,ext)))
        self.tree=STRtree([box(s[0],s[1],s[3],s[4]) for _,s,_ in self.items])

    def occupied(self,bnd,ignore):
        lo,hi=bnd[:3],bnd[3:]
        for idx in self.tree.query(box(lo[0],lo[1],hi[0],hi[1])):
            name,other,data=self.items[int(idx)]
            if name in ignore or any(min(hi[k],other[k+3])-max(lo[k],other[k])<=TOL for k in range(3)):continue
            if data is None or slab_hit(lo,hi,*data):return True
        return False


def fillet(a,b,width,other):
    axis=tuple(y-x for x,y in zip(a,b))
    if dot(cross(axis,width),other)<0:a,b=b,a
    return dict(kind='weld',material='Weld',start=a,end=b,ref_direction=list(width),leg_mm=WELD)


def demands(group):
    checks=group['checks']
    shear=max((abs(row.get('V_N') or 0) for row in checks),default=0)
    axial=max((abs(row.get('P_N') or 0) for row in checks),default=0)
    crippling=[row for row in checks if 'web crippling' in row.get('check','').lower()]
    if not shear or not crippling:return None
    return shear,axial,max(row['dc'] for row in crippling)


def clip_spec(polys,group,head,*,under=None):
    from is801_members import bolted_connection_75
    load=demands(group)
    if not load:return None
    shear,axial,crippling=load
    xmin=min(p.bounds[0] for p in polys);xmax=max(p.bounds[2] for p in polys)
    ymin=min(p.bounds[1] for p in polys);ymax=max(p.bounds[3] for p in polys)
    travel=SOFFIT if head else 0.
    for sign in (1,-1):
        high=(ymax if sign==1 else -ymin)-4.
        low=WELD+2.
        wide=high-low
        center=sign*(low+high)/2
        web=polys[0].intersection(LineString([(-1000,center),(1000,center)]))
        if web.geom_type!='LineString' or web.length>10 or not 1<=web.length:continue
        wu0,wu1=web.bounds[0],web.bounds[2]; wt=wu1-wu0
        # Locate the single web, then put the cleat behind its back face. The
        # fillet and grip remain entirely on the same side of the wall skin.
        side=under if under is not None else (-1 if abs(wu0-xmin)<abs(wu1-xmax) else 1)
        web_outer=wu0 if side==-1 else wu1
        gap=WELD+1
        if under is not None:
            # An inside packer must end before the cold-formed root bend.
            # Query the actual profile rather than treating the web as a box.
            s0,s1=sorted((web_outer,web_outer+side*gap))
            while high>low:
                y0,y1=sorted((sign*low,sign*high))
                if all(poly.intersection(box(s0,y0,s1,y1)).area<1e-6 for poly in polys):break
                high-=1.
            wide=high-low
            center=sign*(high+low)/2
        for dia in (8.,10.,12.,16.):
            edge=wide/2
            if edge<1.7*dia:continue
            hole=dia+1.5
            pitch=2*travel+3.5*dia
            stations=(travel+max(2.5*dia,22.),travel+max(2.5*dia,22.)+pitch)
            H=stations[-1]+travel+2*dia
            lever=sum(stations)/2
            fy=group.get('Fy_MPa') or 250.
            sheet=bolted_connection_75(fy,wt,dia,shear/2,2,edge,wide,bolt_class='8.8')
            native_shear=max((row.get('dc') or 0 for row in group['checks'] if '6.4.1 web shear' in row.get('check','')),default=0)
            net_dc=native_shear*(ymax-ymin)/(ymax-ymin-hole)
            for t in (8.,10.,12.,16.,20.,25.,32.,40.):
                y1,y2=sorted((sign*low,sign*high))
                x1,x2=sorted((web_outer+side*gap,web_outer+side*(gap+t)))
                # Effective lengths of four straight fillets. Check full dead/
                # wind design shear and the resulting moment at the attachment.
                lw=wide-2*WELD;lt=max(0,t-2*WELD)
                throat=.7*WELD
                area=2*throat*(lw+lt)
                I=2*throat*(lw**3/12+lt*(wide/2)**2)
                fd=410/(math.sqrt(3)*1.5)
                weld_dc=math.hypot(1.5*shear/area,1.5*shear*lever*wide/(2*I))/fd
                # Single shear pin also bends across the unsupported space.
                pin_dc=(1.5*shear/2*(gap+(wt+t)/2))/(math.pi*dia**3/32*640/1.10)
                plate_dc=1.5*shear*lever/(t*wide**2/6*250/1.10)
                pin_bearing=1.5*shear/2/(dia*t*250/1.10)
                slot_net=1.5*shear/(t*(wide-hole)*250/(math.sqrt(3)*1.10))
                dcs=dict(native_track_web_crippling=crippling,stud_sheet_fastener=sheet['dc'],
                         stud_net_web_shear=net_dc,plate_flexure=plate_dc,plate_bearing=pin_bearing,
                         plate_net_shear=slot_net,pin_bending=pin_dc,root_weld_group=weld_dc)
                if under is not None:
                    # Girts carry their own vertical dead load on a drilled
                    # packing plate. Native cladding pressure is transverse.
                    Rg=group['mass_kg_m']*9.81*group['span_mm']/2000.
                    weak_bending=1.5*Rg*lever/(wide*t*t/6*250/1.10)
                    Iy=2*throat*(lt**3/12+lw*(t/2)**2)
                    weld_gravity=math.hypot(1.5*Rg/area,1.5*Rg*lever*t/(2*Iy))/fd
                    dcs['biaxial_plate_flexure']=plate_dc+weak_bending
                    dcs['biaxial_root_weld']=weld_dc+weld_gravity
                    dcs['packing_bearing']=1.5*Rg/((H-WELD-1)*wide-2*math.pi*(hole/2)**2)/(250/1.10)
                if max(dcs.values())<=1:
                    return dict(x1=x1,x2=x2,y1=y1,y2=y2,web_u=[wu0,wu1],v=center,d=dia,hole=hole,
                                stations=stations,height=H,travel=travel,t=t,dcs=dcs,
                                service_shear_N=shear,service_axial_N=axial,fy_MPa=fy)
    return None


def clip_parts(root,axes,spec,ref):
    u,v,w=axes
    x1,x2,y1,y2,c,d,hole,st,H,move=[spec[k] for k in ('x1','x2','y1','y2','v','d','hole','stations','height','travel')]
    def pt(x,y,z):return xyz(root,axes,(x,y,z))
    outline=[pt(x1,y1,0),pt(x1,y2,0),pt(x1,y2,H),pt(x1,y1,H)]
    if dot(plane(outline)[3],u)<0:outline.reverse()
    voids=[]; pins=[]; holes=[];pr=spec['web_u']
    for i,s in enumerate(st):
        center=LineString([(c,s-move),(c,s+move)]) if move else Point(c,s)
        voids.append([pt(x1,y,z) for y,z in list(center.buffer(hole/2,quad_segs=12).exterior.coords)[:-1]])
        lo=min(x1,pr[0]);hi=max(x2,pr[1])
        pins.append(bolt(pt(lo-3,c,s),pt(hi+3,c,s),d))
        holes.append(dict(id=f'{ref}-B{i+1}',kind='bore',connection=ref,diameter_mm=hole,
                          start=pt(pr[0]-1,c,s),end=pt(pr[1]+1,c,s)))
    welds=[]
    for x,sign in ((x1,-1),(x2,1)):
        welds.append(fillet(pt(x,y1,0),pt(x,y2,0),[sign*k for k in u],w))
    for y,sign in ((y1,-1),(y2,1)):
        welds.append(fillet(pt(x1,y,0),pt(x2,y,0),[sign*k for k in v],w))
    parts=[plate(outline,x2-x1,voids),*pins,*welds]
    ext=bounds([pt(x,y,z) for x in (min(x1-WELD,pr[0]-3),max(x2+WELD,pr[1]+3))
                for y in (min(y1-WELD,c-d/2),max(y2+WELD,c+d/2)) for z in (0,H)])
    return parts,holes,ext


def fit(model,pkg,cfg):
    studs=[m for m in model['members'] if m['role']=='stud']
    if not studs:return dict(stud_ends=0,fitted=0,holds={})
    sections=Sections(model,pkg)
    index=Clearance(model,sections)
    groups={f"cfs:{g['id']}":g for g in pkg['cfs_members'] if g['role']=='stud'}
    configs=cfg.get('cfs_members',{}).get('studs') or {}
    holds=Counter(); touched=Counter();types={}; support_refs={}
    horizontal=defaultdict(list)
    for m in model['members']:
        a,b=member_body_ends(m)
        if m['role'] not in ('beam','mezzanine beam') or abs(a[2]-b[2])>.01:continue
        u,v,w=frame(a,b,m.get('ref_direction'))
        if abs(v[2])<.999 or abs(u[2])>.001:continue
        label,polys=sections.profile(m)
        for end_index,sense in ((0,1),(1,-1)):
            z=max(p.bounds[3] for p in polys) if sense*v[2]>0 else min(p.bounds[1] for p in polys)
            key=(label,z)
            if key not in support_refs:
                skin=LineString([(-100000,z),(100000,z)])
                faces=[f for p in polys for f in [p.intersection(skin)] if f.geom_type=='LineString' and f.length>1]
                support_refs[key]=[(f.bounds[0],f.bounds[2]) for f in faces]
            for lo,hi in support_refs[key]:
                out=bounds([xyz(x,(u,v),(q,z)) for x in (a,b) for q in (lo,hi)])
                horizontal[(round(m['start'][2],1),end_index)].append((m,out))
    # An XY index per horizontal construction level avoids all-to-all scans.
    beams={k:(lst,STRtree([box(d[0],d[1],d[3],d[4]) for m,d in lst])) for k,lst in horizontal.items()}
    detail_cache={}
    for m in studs:
        if configs.get('bearing') is not False:
            holds['bearing stud requires an axial splice']+=2;continue
        a,b=member_body_ends(m)
        if b[2]<=a[2] or abs(a[0]-b[0])+abs(a[1]-b[1])>.01:
            holds['inclined stud axis']+=2;continue
        u,v,_=frame(a,b,m.get('ref_direction'));label,polys=sections.profile(m)
        xmin=min(p.bounds[0] for p in polys);xmax=max(p.bounds[2] for p in polys)
        ymin=min(p.bounds[1] for p in polys);ymax=max(p.bounds[3] for p in polys)
        for i,(p,sense) in enumerate(((a,1),(b,-1))):
            tail='H' if i else 'F'
            travel=SOFFIT if i else 0.
            spec=detail_cache.setdefault((m['native_ref'],i),None)
            if spec is None:
                spec=clip_spec(polys,groups[m['native_ref']],bool(i))
                detail_cache[(m['native_ref'],i)]=spec or False
            if not spec:holds['clip capacity or web edge distance']+=1;continue
            axes=(u,v,(0.,0.,sense))
            parts,voids,env=clip_parts(p,axes,spec,'probe')
            studbox=bounds([xyz(p,(u,v),(x,y)) for x in (xmin,xmax) for y in (ymin,ymax)])
            ext=tuple(min(env[j],studbox[j]) for j in range(3))+tuple(max(env[j],studbox[j]) for j in range(3,6))
            footprint=box(ext[0],ext[1],ext[3],ext[4])
            matching,tree=beams.get((round(p[2],1),i),([],None))
            candidates=[] if tree is None else [matching[int(k)] for k in tree.query(footprint)]
            eligible=[(host,d) for host,d in candidates if ext[0]>d[0]+TOL and ext[3]<d[3]-TOL and ext[1]>d[1]+TOL and ext[4]<d[4]-TOL]
            if len(eligible)!=1:holds['full single receiving flange unavailable']+=1;continue
            host,surface=eligible[0]
            root=[p[0],p[1],surface[2]]
            jid=f"WG-{m['id']}-{tail}"
            parts,holes,env=clip_parts(root,axes,spec,jid)
            if index.occupied(env,{m['id'],host['id']}):
                holds['another member, part or panel in clip envelope']+=1;continue
            cut=(root[2]-p[2])*sense+travel
            cuts=m.get('end_cutbacks_mm',[0.,0.]).copy()
            cuts[i]+=cut
            if cut<=0 or sum(cuts)>=math.dist(m['start'],m['end']):
                holds['invalid physical stud length']+=1;continue
            m['end_cutbacks_mm']=cuts
            m.setdefault('member_voids',[]).extend(holes)
            typ=f'wall-guide:{m["native_ref"]}:{tail}'
            if typ not in types:
                types[typ]=spec
                model['checks'].append(dict(id=typ,status='pass',utilization=max(spec['dcs'].values()),
                    description=f"Nonbearing stud {tail} web clip, native service reaction {spec['service_shear_N']:.0f} N; two {spec['d']:g} mm pins, {spec['t']:g} mm E250 plate. See wall-guides.json for individual limit states.",
                    reference='Native IS 801 member and 7.5 sheet-fastener checks; IS 800:2007 steel plate, site-weld and pin bending; 1.5 action factor.'))
            model['connections'].append(dict(id=jid,type='Stud slip head clip' if i else 'Stud bearing foot clip',
                at=root,members=[m['id'],host['id']],checks=[typ,'wall-guide:installation'],
                parts=[dict(part,id=f'{jid}-{n}') for n,part in enumerate(parts,1)],
                description=(f"Site-weld four sides of the {spec['t']:g} mm clip root with 6 mm fillets. Two {spec['d']:g} mm retained pins pass through drilled stud-web holes. "
                        +('Use nonclamping shouldered pins with positive retention; 25 mm nominal head gap and +/-25 mm vertical slot travel.' if i else 'Stud end bears square on the beam flange; two round clip holes.'))))
            touched['head' if i else 'foot']+=1
    fitted=sum(touched.values())
    if fitted:
        model['checks'].append(dict(id='wall-guide:installation',status='review',
            description='Confirm interstory movement within available slot travel, tested retained pin/washer clearance, cold-formed net section and movement at fastenings, beam local/collector actions, erection and coating with the project engineer.',
            reference='Project-authority checks for the nonbearing wall assembly and receiving frame.'))
        model['assumptions'].append('Fitted nonbearing studs use drilled web clips. Feet bear on horizontal flanges and heads slide vertically at the scheduled pins. Full-height native stud demand and analytical grid are retained. Other ends await project details.')
    return dict(stud_ends=len(studs)*2,fitted=fitted,ends=dict(touched),holds=dict(holds),types=types)
