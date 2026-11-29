"""Calculate the coordinated wall steel ledger and prepare a supplementary native gravity/seismic input."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import gzip
import hashlib
import json
import math
import shutil
import sys

from shapely.geometry import LineString, Polygon
from steltic_openbim_india.geometry import dot, frame, plane, project, sub, weld_outline
from steltic_openbim_india.profiles import section_polygons

DENSITY=7.85e-6  # kilograms per cubic millimetre
G=9.81
TYPES={'Stud slip head clip','Stud bearing foot clip','Girt packed shear cleat'}


def read(path):
    opener=gzip.open if path.suffix=='.gz' else open
    with opener(path,'rt',encoding='utf-8') as src:return json.load(src)


def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    out=json.dumps(value,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False).encode('utf-8')
    path.write_bytes(gzip.compress(out,mtime=0) if path.suffix=='.gz' else out+b'\n')


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def uncompressed_digest(path):
    opener=gzip.open if path.suffix=='.gz' else open
    with opener(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def geometry(joint):
    """Mass and centroid of modeled metal, net of every plate opening."""
    origin=joint['at'];total=0.;first=[0.]*3
    for p in joint['parts']:
        if p['kind']=='plate':
            base,u,v,w=axes=plane(p['outline'])
            poly=Polygon(project(p['outline'],axes),[project(r,axes) for r in p.get('openings',[])])
            t=p['thickness_mm'];volume=poly.area*t
            uv=poly.centroid.coords[0]
            c=[base[k]+u[k]*uv[0]+v[k]*uv[1]+w[k]*t/2 for k in range(3)]
        else:
            a,b=p['start'],p['end'];L=math.dist(a,b);c=[(x+y)/2 for x,y in zip(a,b)]
            if p['kind']=='bolt':volume=math.pi*(p['diameter_mm']/2)**2*L
            else:
                u,v,w=frame(a,b,p.get('ref_direction'));poly=Polygon(weld_outline(p))
                volume=poly.area*L;xy=poly.centroid.coords[0]
                c=[c[k]+u[k]*xy[0]+v[k]*xy[1] for k in range(3)]
        mass=volume*DENSITY;total+=mass
        for k in range(3):first[k]+=mass*(c[k]-origin[k])
    return total,[x/total for x in first]


def pair_key(a,b,profile):
    return tuple(sorted(tuple(round(x,3) for x in p) for p in (a,b))),profile


def beam_perimeter(a,b,k,gold):
    """Use the four occupied corner nodes per native adjacent bay."""
    xs=[x*1000 for x in gold['xcoords_m']];ys=[y*1000 for y in gold['ycoords_m']]
    def idx(pts,t):
        n=min(range(len(pts)),key=lambda n:abs(pts[n]-t))
        return n if abs(pts[n]-t)<.1 else -9999
    (ia,ja),(ib,jb)=[(idx(xs,p[0]),idx(ys,p[1])) for p in (a,b)]
    if min(ia,ja,ib,jb)<0:return False
    i,j=min(ia,ib),min(ja,jb)
    if ja==jb and abs(ib-ia)==1:cells=((i,j-1),(i,j))
    elif ia==ib and abs(jb-ja)==1:cells=((i-1,j),(i,j))
    else:return False
    present={tuple(n) for n in gold['present'][str(k)]}
    return sum(all((x+dx,y+dy) in present for dx,dy in ((0,0),(1,0),(0,1),(1,1))) for x,y in cells)==1


def prepare(issued,baseline,job,cfg):
    original=read(baseline)
    orig={m['id']:(m['start'],m['end'],m['profile'],m.get('end_cutbacks_mm',[0,0]),m.get('member_voids',[]))
          for m in original['members'] if m['role'] in ('girt','stud')}
    bound=original['source_evidence']['files']
    del original
    model=read(issued/'handoff.json.gz')
    if bound!=model['source_evidence']['files']:raise ValueError('Original native evidence mismatch')
    for name,sha in bound.items():
        if digest(job/name)!=sha:raise ValueError('Frozen job binding mismatch: '+name)
    res=read(issued/'result.json')
    specs={}
    for file in ('wall-guides.json','girt-clips.json'):specs.update(read(issued/file).get('types',{}))
    members={m['id']:m for m in model['members']};heights=cfg['geometry']['heights_m'];elev=[]
    for h in heights:elev.append((elev[-1] if elev else 0)+h*1000)
    portal=cfg.get('all_cfs_portal',False);nodes={};labels={}
    if not portal:
        native=json.JSONDecoder().raw_decode((job/'viewer_3d.html').read_text(encoding='utf-8').split('const DATA = ',1)[1])[0]
        nodes={int(k):p for k,p in native['nodes'].items()}
        for el in native['elements']:
            a,b=[nodes[int(n)] for n in el['n']]
            key=pair_key(a,b,el['sec'])
            labels.setdefault(key,[]).append(el)
    ledger=Counter();by_level=defaultdict(Counter);byhost={};added=defaultdict(lambda:[0.,0.,0.,0])
    geometry_cache={};sections={};boresets={}
    for c in model['connections']:
        if c['type'] not in TYPES:continue
        member,host=(members[i] for i in c['members']);typ=c['checks'][0];s=specs[typ]
        a,b=member['start'],member['end'];dirn=frame(a,b,member.get('ref_direction'))
        idx=0 if math.dist(a,c['at'])<math.dist(b,c['at']) else 1
        old=orig[member['id']]
        if (a,b,member['profile'])!=old[:3] or old[4]:raise ValueError('Unrecognized source machining')
        geomkey=(typ,dirn,idx)
        if geomkey not in geometry_cache:geometry_cache[geomkey]=geometry(c)
        mass,off=geometry_cache[geomkey];center=[u+v for u,v in zip(c['at'],off)]
        label=member['profile']
        if label not in sections:sections[label]=section_polygons(model['profiles'][label])
        shape=sections[label]
        cut=member['end_cutbacks_mm'][idx]-old[3][idx]
        if cut<=0:raise ValueError('Missing positive cut')
        cutmass=sum(p.area for p in shape)*cut*DENSITY
        bores=[v for v in member['member_voids'] if v['connection']==c['id']]
        if len(bores)!=2:raise ValueError('Two through-web bores are required')
        holemass=0.
        for bore in bores:
            dia=bore['diameter_mm'];wk=(label,s['v'],dia,tuple(s['web_u']))
            if wk not in boresets:
                lengths=[]
                for y in (s['v']-dia/2,s['v'],s['v']+dia/2):
                    web=LineString([(s['web_u'][0]-1,y),(s['web_u'][1]+1,y)])
                    lengths.append(sum(q.intersection(web).length for q in shape))
                if max(abs(t-(s['web_u'][1]-s['web_u'][0])) for t in lengths)>.02:
                    raise ValueError('Drilled feature outside flat web '+label)
                boresets[wk]=lengths[1]
            holemass+=math.pi*(dia/2)**2*boresets[wk]*DENSITY
        info=byhost.setdefault(host['id'],dict(id=host['id'],role=host['role'],profile=host['profile'],clips=0,
              gross_kg=0.,endcut_kg=0.,web_bore_kg=0.,attachments=[]))
        info['clips']+=1
        for name,value in (('gross_kg',mass),('endcut_kg',cutmass),('web_bore_kg',holemass)):
            ledger[name]+=value;info[name]+=value
        info['attachments'].append((center,mass))
    surcharge=0.;upper_loads=defaultdict(float);unverified=[];roll=Counter()
    for hid,h in byhost.items():
        host=members[hid];a,b=host['start'],host['end'];L=math.dist(a,b)
        total=h['gross_kg']*G
        loads=h.pop('attachments');axis=[(v-u)/L for u,v in zip(a,b)]
        if not portal:
            hits=labels.get(pair_key(a,b,host['profile']),[])
            if len(hits)!=1:raise ValueError(f'{hid} has {len(hits)} native receivers')
            el=hits[0];h['native_element']=el['tag'];na,nb=map(int,el['n'])
            if math.dist(a,nodes[na])>.1:na,nb=nb,na
            if math.dist(a,nodes[na])>.1 or math.dist(b,nodes[nb])>.1:raise ValueError('Receiver node mismatch')
            h['native_nodes']=[na,nb]
        if host['role']=='column':
            k=min(range(len(elev)),key=lambda i:abs(elev[i]-max(a[2],b[2])))+1
            q=max((a,b),key=lambda x:x[2])
            # The full weight is put at the upper end, including the column
            # portion above its actual attachments in gravity and seismic.
            if not portal:
                n=na if q is a else nb
                for c,m in loads:
                    f=m*G;v=added[n];v[0]+=f;v[1]-=(c[1]-q[1])*f;v[2]+=(c[0]-q[0])*f;v[3]=k
            else:
                # The native planar model applies uniform vertical cladding
                # along each column and half-wall seismic weight at its eave.
                sp=cfg['portal']['spacing_m'];eave=cfg['portal']['eave_m']
                for c,m in loads:
                    carried=sum(t*G/1000 for x,t in loads if x[2]>=c[2]-.01)
                    surcharge=max(surcharge,carried/(sp*max(.001,eave-c[2]/1000)))
                surcharge=max(surcharge,2*(total/1000)/(sp*eave))
                h['max_local_eccentric_moment_Nmm']=sum(m*G*math.dist((c[0],c[1]),(q[0],q[1])) for c,m in loads)
        else:
            k=min(range(len(elev)),key=lambda i:abs(elev[i]-a[2]))+1
            if abs(a[2]-elev[k-1])>.1 or abs(a[2]-b[2])>.1:raise ValueError('Unexpected support elevation')
            for c,m in loads:
                t=max(0.,min(1.,dot(sub(c,a),axis)/L))
                p=[u+(v-u)*t for u,v in zip(a,b)];f=m*G
                for n,share in ((na,1-t),(nb,t)):
                    v=added[n];v[0]+=share*f;v[1]-=share*f*(c[1]-p[1]);v[2]+=share*f*(c[0]-p[0]);v[3]=k
            h['local_added_shear_bound_N']=total
            h['local_added_simple_span_moment_bound_Nmm']=total*L/4
            th=heights[k-1]*(.5 if k==len(heights) else 1)
            req=2*total/(L*th)  # N/mm equals kN/m
            h['required_extra_cladding_kNm2']=req
            perim=beam_perimeter(a,b,k,cfg['lateral_frame']['gold'])
            h['native_perimeter_grid_match']=perim
            if perim:surcharge=max(surcharge,req)
            else:unverified.append(hid)
        h['upper_level']=k;upper_loads[k]+=total/1000
        for f in ('gross_kg','endcut_kg','web_bore_kg'):by_level[k][f]+=h[f]
    surcharge=math.ceil((surcharge-1e-12)*10000)/10000
    for n,v in sorted(added.items()):
        roll['nodal_vertical_N']+=v[0]
    if not portal and abs(roll['nodal_vertical_N']-ledger['gross_kg']*G)>.02:raise ValueError('Nodal loads do not balance')
    change=dict()
    if not portal:
        change['nodal_dead_loads']=[dict(node=n,Fz_N=round(-v[0],6),Mx_Nmm=round(v[1],6),My_Nmm=round(v[2],6),
                level=int(v[3]),note='Upper-bound gross wall-connection weight; no trim or drilling credit') for n,v in sorted(added.items())]
    change['clad_increment_kNm2']=surcharge
    ledger['net_kg']=ledger['gross_kg']-ledger['endcut_kg']-ledger['web_bore_kg']
    report=dict(case=res['case'],issued_handoff_sha256=res['handoff_sha256'],baseline_handoff_sha256=uncompressed_digest(baseline),
          geometry_change='None in the supplementary run',steel_density_kg_m3=7850,gravity_m_s2=G,
          steel_mass_kg=dict(ledger),source_dead_load_kNm2=dict(D_floor=cfg['loads']['D_floor'],D_roof=cfg['loads']['D_roof'],
              clad=cfg['loads']['clad'],floor_components=res['dead_load_build_up_kNm2']),
          allowance_disposition='The original cladding and floor/roof secondary allowances include other steel, sheeting or services. Their unused balance is unspecified. The upper-bound run adds the gross physical hardware without subtracting removed metal.',
          upper_level_mass_kg=by_level,actual_gross_weight_kN=ledger['gross_kg']*G/1000,
          nodal_total_kN=roll['nodal_vertical_N']/1000,application=change,unverified_local_span_hosts=unverified,
          upper_level_gross_kN=upper_loads,receivers=list(byhost.values()))
    return report


def run():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('issued','baseline','job','engine','supplement','target'):p.add_argument('--'+arg,type=Path,required=True)
    args=p.parse_args();job=args.job.resolve();eng=args.engine.resolve();out=args.supplement.resolve()
    if out==job:raise ValueError('Use a separate directory for the supplemental native job')
    out.mkdir(parents=True,exist_ok=True)
    # Source-grounding records are private job inputs consumed by the native
    # gate. The original native run stores retrieval hits relative to its job.
    shutil.copytree(job/'rag',out/'rag',dirs_exist_ok=True)
    cfg=read(job/'independent-input.json')
    report=prepare(args.issued,args.baseline,job,cfg)
    extras=report['application']
    cfg['loads']['clad']+=extras['clad_increment_kNm2']
    if 'nodal_dead_loads' in extras:
        hr=cfg['lateral_frame'].setdefault('hr_cfg_extra',{})
        hr['nodal_dead_loads']=[*hr.get('nodal_dead_loads',[]),*extras['nodal_dead_loads']]
    dump(out/'supplemental-input.json',cfg)
    report['base_private_input_sha256']=digest(job/'independent-input.json')
    report['supplemental_input_sha256']=digest(out/'supplemental-input.json')
    dump(args.target/'wall-weight-loads.json.gz',report)
    sys.path.insert(0,str(eng/'steel_engine'))
    from india_cfs_pipeline import design_and_report
    from preflight import check
    print('Supplementary preflight',check(cfg),flush=True)
    result=design_and_report(cfg['name'],cfg,str(out));dump(out/'result.json',result)
    print('Supplementary native design',read(out/'design/calc_package_cfs.json')['design_status'],flush=True)
    from wall_weight_spans import check as check_spans
    spans=check_spans(eng,out,args.target)
    dump(args.target/'wall-weight-span-checks.json.gz',spans)
    from wall_weight_result import collect
    receipt=collect(args.issued,job,out,args.target)
    print('Frozen-section, seismic-weight and supplementary local gates:',receipt['passed_native_and_frozen_section_gates'],flush=True)
    if not receipt['passed_native_and_frozen_section_gates']:raise SystemExit(1)


if __name__=='__main__':run()
