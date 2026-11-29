"""Girt end seats and two-pin cleats on an actual accessible column web/flange."""
from collections import Counter, defaultdict
import math
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from bearings import Sections
from connection_parts import plate
from steltic_openbim_india.geometry import dot, frame, member_body_ends, plane, sub
from wall_guides import Clearance, TOL, WELD, clip_parts, clip_spec, xyz


def packing(root,axes,spec):
    u,v,w=axes
    pr=spec['web_u']
    x0,x1=(spec['x2'],pr[0]) if spec['x2']<pr[0] else (pr[1],spec['x1'])
    def pt(y,z):return xyz(root,axes,(x0,y,z))
    y1,y2,t=spec['y1'],spec['y2'],spec['height']
    pts=[pt(y1,WELD+1),pt(y2,WELD+1),pt(y2,t),pt(y1,t)]
    if dot(plane(pts)[3],u)<0:pts.reverse()
    rings=[[pt(y,z) for y,z in list(Point(spec['v'],s).buffer(spec['hole']/2,quad_segs=12).exterior.coords)[:-1]]
           for s in spec['stations']]
    return plate(pts,x1-x0,rings)


def fit(model,pkg):
    girts=[m for m in model['members'] if m['role']=='girt']
    if not girts:return dict(girt_ends=0,fitted=0,holds={})
    sections=Sections(model,pkg)
    return fit_with_sections(model,pkg,girts,sections,Clearance(model,sections))


def fit_with_sections(model,pkg,girts,sections,index):
    groups={f"cfs:{g['id']}":g for g in pkg['cfs_members'] if g['role']=='girt'}
    columns=defaultdict(list)
    for col in model['members']:
        if col['role']!='column':continue
        a,b=member_body_ends(col)
        if abs(a[0]-b[0])+abs(a[1]-b[1])<TOL:
            columns[(round(a[0],1),round(a[1],1))].append(col)
    holds=defaultdict(list); fitted=0;types={};cache={};section_cache={}
    def hold(m,i,reason):
        holds[reason].append(f"{m['id']}:{'end' if i else 'start'}")
    for m in girts:
        ma,mb=member_body_ends(m)
        u,v,along=frame(ma,mb,m.get('ref_direction'))
        label,polys=sections.profile(m)
        g=groups[m['native_ref']]
        key=(m['native_ref'],int(u[2]))
        if key not in cache:
            cache[key]=(clip_spec(polys,g,False,under=-1 if u[2]>0 else 1) if abs(u[2])>.999 else None)
        spec=cache[key]
        ymin=min(p.bounds[1] for p in polys);ymax=max(p.bounds[3] for p in polys)
        for i,p in enumerate((ma,mb)):
            if not spec:hold(m,i,'native girt/clip or receiving orientation outside design envelope');continue
            w=along if i==0 else tuple(-x for x in along)
            axes=(u,v,w)
            axis_cols=columns.get((round(p[0],1),round(p[1],1)),[])
            candidates=[]
            for col in axis_cols:
                ca,cb=member_body_ends(col)
                c1,c2,_=frame(ca,cb,col.get('ref_direction'))
                label,profiles=sections.profile(col)
                # Native primary coordinates can have coarser rounding than
                # cladding worklines. Project the actual two axes to each other.
                dv,dw=dot(sub(ca,p),v),dot(sub(ca,p),w)
                sk=(label,c1,c2,v,w,ymin,ymax,dv,spec['y1'],spec['y2'])
                if sk not in section_cache:
                    # v is cross-wall and w points out from the column toward
                    # the girt. Intersect the entire girt depth, including tips.
                    mat=[dot(c1,v),dot(c2,v),dot(c1,w),dot(c2,w),0,0]
                    outline=unary_union([affine_transform(poly,mat) for poly in profiles])
                    strip=outline.intersection(box(ymin-dv,-10000,ymax-dv,10000))
                    if strip.is_empty:section_cache[sk]=None
                    else:
                        cut=strip.bounds[3]
                        line=LineString([(spec['y1']-WELD-dv,cut),(spec['y2']+WELD-dv,cut)])
                        section_cache[sk]=cut if outline.buffer(TOL/2).covers(line) else None
                cut=section_cache[sk]
                if cut is None:continue
                cut+=dw
                if cut<=TOL:continue
                root=xyz(p,(w,),(cut,))
                jid=f"GC-{m['id']}-{i+1}"
                parts,holes,env=clip_parts(root,axes,spec,jid)
                if env[2]<=min(ca[2],cb[2])+TOL or env[5]>=max(ca[2],cb[2])-TOL:continue
                candidates.append((col,cut,root,jid,parts,holes,env))
            if len(candidates)!=1:hold(m,i,'full clip root on an accessible column face unavailable');continue
            col,cut,root,jid,parts,holes,env=candidates[0]
            if index.occupied(env,{m['id'],col['id']}):hold(m,i,'another member, hardware or envelope at the cleat');continue
            cuts=m.get('end_cutbacks_mm',[0.,0.]).copy()
            cuts[i]+=cut
            if sum(cuts)>=math.dist(m['start'],m['end']):hold(m,i,'insufficient girt body length');continue
            # Cladding wind is reacted by the two pins. Gravity is directly
            # carried across the drilled flat packing plate and underlying seat.
            parts.append(packing(root,axes,spec))
            m['end_cutbacks_mm']=cuts
            m.setdefault('member_voids',[]).extend(holes)
            typ=f'girt-clip:{m["native_ref"]}:u{key[1]}'
            if typ not in types:
                types[typ]=dict(**spec,own_weight_support_N=g['mass_kg_m']*9.81*g['span_mm']/2000)
                model['checks'].append(dict(id=typ,status='pass',utilization=max(spec['dcs'].values()),
                    description=f"Packed two-pin girt seat, service wall reaction {spec['service_shear_N']:.0f} N plus girt own weight. Two {spec['d']:g} mm pins through drilled web; {spec['t']:g} mm E250 cleat. Individual checks in girt-clips.json.",
                    reference='Native IS 801 section/web and 7.5 sheet fastener checks; IS 800 factored connecting plate, pin bending and site fillets.'))
            model['connections'].append(dict(id=jid,type='Girt packed shear cleat',at=root,
                members=[m['id'],col['id']],checks=[typ,'girt-clip:installation'],
                description=f"Girt square cut at the independent column face. The horizontal web bears on a drilled packing plate above the {spec['t']:g} mm cleat. Fit two {spec['d']:g} mm through pins and 6 mm site fillets on four sides of the root.",
                parts=[dict(item,id=f'{jid}-{n}') for n,item in enumerate(parts,1)]))
            fitted+=1
    if fitted:
        model['checks'].append(dict(id='girt-clip:installation',status='review',
           description='Confirm the column local plate/collector response, retained through-fastener assembly, combined shear/torsional restraint, cladding gravity/support detailing, coating and welding procedure with the project engineer.',
           reference='Coordinated girt support; project frame and envelope interfaces.'))
        model['assumptions'].append('Fitted girts retain the original frame axes and native full-span actions. The packed cleat bears on the actual column web or flange. Eave struts and unresolved attachments retain their source disposition.')
    return dict(girt_ends=2*len(girts),fitted=fitted,holds={k:len(v) for k,v in holds.items()},held_occurrences=holds,types=types)
