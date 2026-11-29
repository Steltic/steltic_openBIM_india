"""Dimension and check paired flange end reliefs for released I-beam shear fins."""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

from shapely.affinity import affine_transform
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union

from steltic_openbim_india.end_fits import EndFit, fin_support
from steltic_openbim_india.geometry import dot, frame, plane
from steltic_openbim_india.profiles import section_polygons
from steltic_openbim_india.top_bearing import TopBearings


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def point(at, inward, side, along, across, z=0):
    return [round(at[i]+along*inward[i]+across*side[i]+(z if i==2 else 0.),5) for i in range(3)]


def strip(at, run, side, left, right, reach):
    return Polygon([point(at,run,side,s,w)[:2] for s,w in
                    ((left,-reach),(right,-reach),(right,reach),(left,reach))])


def cuts_for(joint, at, run, side, geom, cutback, half, stop, bottom_only):
    """A tangent, eased transition starts outside both column flange tips."""
    loss=geom['b']/2-half
    transition=max(60.,6*loss)
    top=geom['d']/2
    features=[]
    for sign in (1,-1):
        outer=geom['b']/2+2
        edge=[(cutback-1,half),(stop,half)]
        for i in range(1,17):
            u=i/16
            edge.append((stop+u*transition,half+loss*(1-math.cos(math.pi*u))/2))
        edge.extend([(stop+transition,outer),(cutback-1,outer)])
        ring=[point(at,run,side,s,sign*w,-top-2) for s,w in edge]
        poly=Polygon([p[:2] for p in ring])
        if not poly.exterior.is_ccw:
            ring.reverse()
        features.append(dict(id=joint['id']+('-REL-R' if sign==1 else '-REL-L'),
            kind='slot',connection=joint['id'],outline=ring,
            thickness_mm=(geom['tf']+4 if bottom_only else 2*top+4)))
    return features, transition


def conflicting_bearings(beam, features, top, bearings, joints):
    """Test the actual removed footprints at declared seats and on the beam top."""
    cuts=[Polygon([p[:2] for p in f['outline']]) for f in features]
    ids=set()
    level=round(100*top)
    for z in range(level-2,level+3):
        if z not in bearings.layers:
            continue
        tags,tree=bearings.layers[z]
        for cut in cuts:
            for idx in tree.query(cut):
                if tags[idx]!=beam['id'] and cut.intersection(tree.geometries[idx]).area>.01:
                    ids.add(tags[idx])
    for j in joints:
        for p in j.get('parts',[]):
            if p['kind']!='plate' or not ('bear' in j['type'] or 'cleat' in j['type']):
                continue
            footprint=Polygon([v[:2] for v in p['outline']])
            if footprint.area>.01 and any(c.intersection(footprint).area>.01 for c in cuts):
                ids.add(p['id'])
    return sorted(ids)


class NativeChecks:
    def __init__(self, root, unit):
        d=root/'design' if not (root/'units_summary.json').exists() else root/'units'/unit/'design'
        self.raw=d/'member_combo_forces.json'
        self.cfg=json.loads((d/'cfg_snapshot.json').read_bytes())
        calc=json.loads((d/'calc_package.json').read_bytes())
        self.deflection=calc.get('beam_deflection',[])
        self.connections=calc['connections']
        self.forces=json.loads(self.raw.read_bytes())
        self.cache={}

    def evaluate(self,beam,joint,geom,width,affected,transition,end,shift,bottom_only,receiver_web):
        import design_pipeline as DP
        import india_is800 as I8
        import sections as S
        import static_model as SM

        tag=beam['source_element']['tag']
        key=(tag,width)
        elem=self.forces['elements'].get(str(tag))
        if not elem or elem['section']!=beam['profile'] or elem['kind']!='beam':
            return {'hold':'No matching physical beam in the element force package'}
        if self.forces['fields']!=list(SM.REC_FIELDS):
            return {'hold':'Native force fields differ from the available calculation engine'}
        fields=self.forces['fields']
        moments=[fields.index(k+('_i' if end==0 else '_j')) for k in ('Mmaj','Mmin')]
        if any(abs(row[k])>2.0 for row in elem['records'].values() for k in moments):
            return {'hold':'The native end transfers bending moment'}
        if shift and any(row[fields.index(k)]!=0 for row in elem['records'].values() for k in ('N','Vmin')):
            return {'hold':'Lowering the fin would introduce an axial or transverse force eccentricity'}
        if bottom_only and any(row[fields.index(k)] < 0 for row in elem['records'].values()
                               for k in ('Mmaj_i','Mmaj_j','Mmaj_hog_min')):
            return {'hold':'The locally relieved bottom flange enters compression in a native load combination'}
        if key not in self.cache:
            section=f"RELIEF-{geom['d']:g}-{width:g}-{geom['tf']:g}-{geom['tw']:g}"
            if width==geom['b']:
                section=beam['profile']
                p=S.props(section)
            else:
                p=S.register_welded_I(section,geom['d'],width,geom['tf'],geom['tw'],
                                      source='Lower-bound rectangular plates inside reduced rolled I-flanges, fillet area omitted')
            native=DP._member_input_record(self.cfg,tag,elem['kind'],beam['profile'],None,None,elem['L_mm'],elem['role'])
            if native.get('buckling_section') or native.get('grade')!=beam['material']:
                return {'hold':'Native buckling section or material requires a separate check'}
            native['section']=section
            checked=DP.member_checks_is800(self.cfg,{'member':native,'kind':'beam','records':elem['records']})
            group=[s for s in self.deflection if s.get('section')==beam['profile']
                   and abs(s.get('span_mm',0)-elem['L_mm'])<1]
            defl=max((s['delta_mm']/s['limit_mm']*S.props(beam['profile'])['Ix']/p['Ix'] for s in group),default=None)
            self.cache[key]=(checked,native,defl)
        checked,native,defl=self.cache[key]
        dc,passed,governing=checked.get('dc'),checked.get('ok'),checked.get('governing_combo')
        slender=None
        if bottom_only and width<geom['b'] and checked.get('found'):
            # At a column head only the lower, tension flange is coped. The
            # native resistance check conservatively uses the smaller outstand
            # on BOTH flanges along the whole beam. For the independent Table
            # 3 check use an explicit lower bound on the actual minimum r_y:
            # intact upper flange plus retained lower flange, ignore web and
            # fillet I_y, and use the *maximum* original gross area. Keep the
            # longer of the native upper and lower flange restraint lengths.
            area=S.props(beam['profile'])['A']
            r_lower=math.sqrt(geom['tf']*(geom['b']**3+width**3)/(12*area))
            length=max(native['LLT_sag_mm'],native['LLT_hog_mm'])
            table=checked.get('table3_slenderness') or {}
            if table.get('limit')!=300 or not checked.get('interaction_dc'):
                return {'hold':'The native Table 3 compression-flange case cannot be verified'}
            slender=length/(300*r_lower)
            dc=max(checked['interaction_dc'],slender)
            governing=checked.get('interaction_governing_combo')
            passed=dc<=1
        if not passed or dc is None or dc>1 or defl is None or defl>1:
            return dict(hold='Full-span minimum section strength/stability or deflection does not pass',
                        strength=dc,deflection=defl)
        par=joint['parameters']
        d0=par['hole_diameter_mm'];web=geom['tw'];d=geom['d'];tf=geom['tf']
        n=par['beam_web_holes']//par['bolt_lines']
        clear=d-2*tf
        net_web=(clear-n*d0)*web
        fy=I8.fy_is2062(beam['material'],max(tf,web))
        fu=I8.is2062_properties(beam['material'],max(tf,web))['fu_MPa']
        if net_web<=0 or not fy:
            return {'hold':'No verified net web or yield strength'}
        # Entire rows of holes are deducted. Ignore the web in both elastic
        # moduli; each flange strip remains at full thickness through the cope.
        major=2*(width*tf**3/12+width*tf*((d-tf)/2)**2)/(d/2)
        minor=tf*width**2/3
        Anet=net_web+2*width*tf
        clear_web=d/2-tf-geom.get('r',0)
        # Beam-end block, one shear plane and one shear-lag-free tension plane
        # to the sawn end. Treat the flange root as a free web edge in both
        # loading directions, omitting its contribution to the tear-out path.
        lv=clear_web-abs(shift)+(n-1)*par['pitch_mm']/2
        lt=par['edge_mm']+(par['bolt_lines']-1)*par['gauge_mm']
        av_g=lv*web
        av_n=av_g-(n-.5)*d0*web
        at_g=lt*web
        at_n=at_g-(par['bolt_lines']-.5)*d0*web
        if min(av_n,at_n)<=0:
            return {'hold':'No net edge path for vertical beam-web block shear'}
        block_capacity=min(av_g*fy/(math.sqrt(3)*1.10)+.9*at_n*fu/1.25,
                           .9*av_n*fu/(math.sqrt(3)*1.25)+at_g*fy/1.10)
        demand=0.
        local_combo=None
        for label,values in elem['records'].items():
            f=dict(zip(fields,values))
            length=affected+transition
            # Native absolute major/minor shears bound moment accumulation from
            # the released end through the whole tapered zone.
            z=abs(values[moments[0]])+abs(f['Vmaj'])*length
            y=abs(values[moments[1]])+abs(f['Vmin'])*length
            sigma=abs(f['N'])/Anet+z/major+y/minor
            shear=1.5*abs(f['Vmaj'])/net_web+1.5*abs(f['Vmin'])/(2*width*tf)
            ratio=math.sqrt(sigma**2+3*shear**2)/(fy/1.10)
            if ratio>demand:
                demand,local_combo=ratio,label
        if demand>1:
            return dict(hold='Net section at the native bolt holes fails the stress check',net_section=demand)
        max_shear=max(abs(values[fields.index('Vmaj')]) for values in elem['records'].values())
        block=max_shear/block_capacity
        if block>1:
            return dict(hold='Reduced beam-end block shear capacity is inadequate',block_shear=block)
        selections=[v for v in self.connections if v.get('section')==beam['profile'] and v.get('type')=='beam-to-column']
        shear_checks=[c for v in selections for c in v['checks'] if c.get('source')=='steel_engine/india_connections.py'
                      and 'shear connection' in c['name']]
        if not shear_checks or not all(c.get('ok') is True for c in shear_checks):
            return {'hold':'Native shear connection checks are unavailable or unresolved'}
        spec=self.cfg.get('connections',{}).get('beam_shear',{}).get(beam['profile'],{})
        weld=spec.get('cjp',{})
        root_checks=[c for c in shear_checks if c['name'].endswith('support_weld')]
        if not root_checks or not weld or weld.get('length_mm')!=par['fin_height_mm']:
            return {'hold':'A matching selected full-height CJP support weld was not found'}
        # Use the thinner of weld, fin and receiving web. Check the elastic
        # weld group under vertical shear and the horizontal bolt-line eccentricity.
        h=weld['length_mm']
        throat=min(weld['t_mm'],par['fin_thickness_mm'],receiver_web)
        area=par['fin_plate_count']*throat*h
        e=par['edge_mm']+(par['bolt_lines']-1)*par['gauge_mm']/2
        direct=max_shear/area
        flexure=6*max_shear*e/(area*h)
        weld_dc=math.sqrt(flexure**2+3*direct**2)/(min(fy,weld['fy_MPa'])/1.10)
        if weld_dc>1:
            return dict(hold='Supported CJP root fails combined bending and shear',weld=weld_dc)
        return dict(strength=round(dc,7),strength_combo=governing,deflection=round(defl,7),
                    net_section=round(demand,7),net_combo=local_combo,combinations=len(elem['records']),
                    block_shear=round(block,7),block_capacity_kN=round(block_capacity/1000,3),
                    compression_flange_table3=round(slender,7) if slender is not None else None,
                    cjp_DC=round(weld_dc,7),cjp_effective_throat_mm=throat,cjp_length_mm=h,
                    cjp_bending_MPa=round(flexure,4),cjp_shear_MPa=round(direct,4),
                    native_cjp_group_DC=max(c['dc'] for c in root_checks),
                    max_shear_kN=round(max_shear/1000,3))


def lower_detail(joint, shift):
    for part in joint['parts']:
        if part['kind']=='plate':
            points=[*part['outline'],*(v for hole in part.get('openings',[]) for v in hole)]
        elif part['kind']=='bolt':
            points=[part['start'],part['end']]
        else:
            raise ValueError(f"{joint['id']} unsupported fin part {part['kind']}")
        for p in points:
            p[2]=round(p[2]+shift,5)


def prepare(data, job, rejected_alternatives=None):
    job=Path(job)
    members={r['id']:r for r in data['members']}
    defs=data['profiles']
    columns=defaultdict(list)
    attachments=defaultdict(list)
    divisions={}
    native={}
    result={'installed':[], 'held':[], 'force_files':{}}
    cache={}
    bearing=None
    for m in members.values():
        if m['role']=='column':
            for end in ('start','end'):
                columns[(m['unit'],tuple(m[end]))].append(m)
    for j in data['connections']:
        for label in j['members']:
            attachments[label].append(j)
        if j.get('parameters',{}).get('division_plate_mm'):
            divisions[j['unit'],tuple(j['at'])]=j
    for j in data['connections']:
        if j['type']!='fin plate beam to column' or len(j['members'])!=2:
            continue
        beam,col=[members[q] for q in j['members']]
        g=defs[beam['profile']]
        if beam['role']!='beam' or col['role']!='column' or g['family']!='I' or not beam.get('source_element'):
            continue
        dim=g['dimensions_mm']
        if dim.get('slope_deg') or beam.get('end_profile',beam['profile'])!=beam['profile']:
            continue
        at=j['at'];end=min(range(2),key=lambda e:math.dist(at,(beam['start'],beam['end'])[e]))
        wp,far=(beam['start'],beam['end']) if end==0 else (beam['end'],beam['start'])
        _,_,run=frame(wp,far)
        side=(-run[1],run[0],0.)
        if math.dist(wp,at)>.02 or abs(run[2])>1e-7:
            continue
        cutback=beam.get('end_cutbacks_mm',[0.,0.])[end]
        if not cutback:
            continue
        shafts=columns.get((beam['unit'],tuple(at)),[])
        limits=[];shapes=[];tips=[]
        supported=True
        for shaft in shafts:
            profile=defs[shaft['profile']]
            x,y,z=frame(shaft['start'],shaft['end'],shaft.get('ref_direction'))
            if profile['family']!='I' or abs(dot(x,run))<.999999 or abs(z[2])<.999999:
                supported=False;break
            c=profile['dimensions_mm']
            if c.get('slope_deg'):
                supported=False;break
            name=shaft['profile']
            if name not in cache:
                cache[name]=unary_union(section_polygons(profile))
            shapes.append(affine_transform(cache[name],[x[0],y[0],x[1],y[1],at[0],at[1]]))
            limits.append(c['d']/2-c['tf']-c.get('r',0))
            tips.append(c['b']/2)
        if not supported or not shapes:
            continue
        stop=max(tips)+5.
        actual=strip(at,run,side,cutback,stop,dim['b']/2)
        if not any(actual.intersection(s).area>.01 for s in shapes):
            continue
        identity=dict(joint=j['id'],beam=beam['id'],receivers=[s['id'] for s in shafts])
        def hold(reason, **details):
            result['held'].append(dict(**identity, reason=reason, **details))
        half=math.floor(min(limits)-5)
        division=divisions.get((j['unit'],tuple(at)))
        if division:
            hold('Column division plate crosses the beam or fin at the splice workpoint',splice=division['id'],
                 plate_mm=division['parameters']['division_plate_mm'])
            continue
        if half<=dim['tw']/2+dim.get('r',0)+5 or half>=dim['b']/2:
            hold('Receiver does not permit paired outstand relief with the beam web and root retained')
            continue
        if any(strip(at,run,side,cutback,stop,half).intersection(s).area>.01 for s in shapes):
            hold('The receiver intersects the retained central section at the selected web face')
            continue
        plates=[p for p in j.get('parts',[]) if p['kind']=='plate' and '-FIN' in p['id']]
        fit=EndFit(j['id'],tuple(p['id'] for p in plates),end,wp,run)
        roots=fin_support(beam,fit,plates,shafts,defs,cache)
        par=j['parameters']
        shift=0.
        lowered=None
        if (len(shafts)==1 and plates and max(shafts[0]['start'][2],shafts[0]['end'][2])==at[2]
                and any(r['supported_mm']<r['root_height_mm']-.02 for r in roots)):
            shift=at[2]-10-max(v[2] for p in plates for v in p['outline'])
            clear=dim['d']/2-dim['tf']-dim.get('r',0)-5
            if min(v[2]+shift for p in plates for v in p['outline'])<at[2]-clear:
                hold('A fully supported roof fin does not fit between the beam web roots')
                continue
            lowered=deepcopy(j)
            lower_detail(lowered,shift)
            plates=[p for p in lowered['parts'] if p['kind']=='plate']
            roots=fin_support(beam,fit,plates,shafts,defs,cache)
        if len(roots)!=par.get('fin_plate_count') or not roots or any(r['supported_mm']<r['root_height_mm']-.02 for r in roots) or not par.get('beam_web_holes'):
            hold('The complete fin root or selected beam web drilling is unverified')
            continue
        bottom_only=bool(lowered)
        features,taper=cuts_for(j,at,run,side,dim,cutback,half,stop,bottom_only)
        if bearing is None:
            bearing=TopBearings(data)
        conflicts=[] if bottom_only else conflicting_bearings(beam,features,at[2]+dim['d']/2,bearing,attachments[beam['id']])
        # Bottom-only relief lies a full web depth below upper-flange seats.
        # Hold any lower-flange bearing/cleat supported by this beam.
        if bottom_only:
            bottom_z=at[2]-dim['d']/2
            cuts=[Polygon([p[:2] for p in f['outline']]) for f in features]
            for a in attachments[beam['id']]:
                for part in a.get('parts',[]):
                    if part['kind']!='plate':
                        continue
                    normal=plane(part['outline'])[3]
                    vertices=part['outline']+[[v[k]+part['thickness_mm']*normal[k] for k in range(3)] for v in part['outline']]
                    if min(v[2] for v in vertices)>bottom_z+dim['tf']+2 or max(v[2] for v in vertices)<bottom_z-2:
                        continue
                    footprint=MultiPoint([v[:2] for v in vertices]).convex_hull
                    if any(c.intersection(footprint).area>.01 for c in cuts):
                        conflicts.append(part['id'])
        if conflicts:
            hold('The proposed cut changes an installed bearing',bearings=conflicts)
            continue
        unit=beam['unit']
        if unit not in native:
            native[unit]=NativeChecks(job,unit)
            raw=native[unit].raw
            result['force_files'][raw.relative_to(job).as_posix()]=sha(raw)
        receiver_web=min(defs[s['profile']]['dimensions_mm']['tw'] for s in shafts)
        check=native[unit].evaluate(beam,j,dim,2*half,stop,taper,end,shift,bottom_only,receiver_web)
        relief=True
        if 'hold' in check and lowered is not None:
            pending=dict(check)
            full=native[unit].evaluate(beam,j,dim,dim['b'],cutback+par['fin_width_mm'],0,end,shift,False,receiver_web)
            if 'hold' not in full:
                hold('Flange conflict remains after independent lowering of the fully supported fin',relief_check=pending)
                check=full
                features=[]
                relief=False
            elif rejected_alternatives is not None:
                rejected_alternatives.append(dict(**identity,scope='Full original beam flange with lowered fin only',
                                                   result=full))
        if 'hold' in check:
            hold(check.pop('hold'),**check)
            continue
        if lowered is not None:
            j['parts']=lowered['parts']
            for bore in beam['member_voids']:
                if bore['kind']=='bore' and bore['connection']==j['id']:
                    for p in (bore['start'],bore['end']):
                        p[2]=round(p[2]+shift,5)
            par['fin_vertical_offset_mm']=shift
        beam.setdefault('member_voids',[]).extend(features)
        key=j['id']+'-FLANGE-END'
        utilization=max(check[k] for k in ('strength','deflection','net_section','block_shear','cjp_DC'))
        section_note=(f"Bottom flange retained width {2*half:g} mm." if relief and bottom_only else
                      f"Paired flange relief, retained width {2*half:g} mm." if relief else
                      "Full beam flange retained. Beam/column fit remains open.")
        data['checks'].append(dict(id=key,status='pass',utilization=utilization,
            description=f"{beam['id']} supported fin. {section_note} Strength {check['strength']:.3f}, deflection {check['deflection']:.3f}, net section {check['net_section']:.3f}, block shear {check['block_shear']:.3f}, CJP root {check['cjp_DC']:.3f}.",
            reference='IS 800:2007 Tables 2, 3, 6 and sections 6–10. Governing native force combinations and per-occurrence weld calculations in the fin end detail record.'))
        j.setdefault('checks',[]).append(key)
        beam.setdefault('checks',[]).append(key)
        if relief:
            par.update(retained_flange_width_mm=2*half,relief_constant_to_mm=stop,relief_transition_mm=taper,
                       receiver_fit_clearance_mm=5.,relieved_flange='bottom' if bottom_only else 'both')
            j['description']=('Released shear fin. Both outstands of the bottom flange are relieved.' if bottom_only else
                              'Released shear fin with paired flange outstand reliefs.')
            j['description']+=' Machine smooth tangent transitions beyond the column.'
        else:
            j['description']='Released roof shear fin with corrected column-web support. The outstanding beam flange and column still require a coordinated end detail.'
        if shift:
            j['description']+=f' The fin and its complete bolt pattern are lowered {abs(shift):g} mm, giving a fully supported weld root under vertical shear. Match-drill the web at the dimensioned centers.'
        result['installed'].append(dict(**identity,relief=relief,retained_width_mm=2*half if relief else dim['b'],
                                   constant_to_mm=stop if relief else 0,transition_mm=taper if relief else 0,
                                   fin_vertical_offset_mm=shift,fin_root_coverage=roots,**check))
    return result


def bind(path, job, report):
    """Bind the additional element force files and occurrence calculations to the saved native handoff."""
    if not report['installed']:
        return
    report['scope']='Roof fins under vertical shear. Local receiver web/panel behaviour, shop weld preparation and inspection remain engineering hold points.'
    report_path=Path(job)/'design'/'fin_end_details.json'
    report_path.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    obj=json.loads(path.read_bytes())
    files=obj['source_evidence']['files']
    files.update(report['force_files'])
    files[report_path.relative_to(job).as_posix()]=sha(report_path)
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',newline='\n',dir=path.parent,delete=False) as output:
        json.dump(obj,output,allow_nan=False,ensure_ascii=False,separators=(',',':'))
        output.write('\n')
    os.replace(output.name,path)
