"""Bengaluru PV replacement set-out and additional permanent load."""

SECTION = "Z280X75X25X3.0-G350"
ORIGINAL = "LZ280X75X20X2.55"
MATERIAL = "IS277-GP350-Z275"
# Fixed design envelope, checked against a per-piece and whole-roof take-off after detailing.
ADDED_PERMANENT_KPA = 0.035
COVERED_PV_KPA = 0.15
LOCAL_NET_UPLIFT_KPA = 1.25
SPAN = 7500.
SPACING = 1500.
BEARING = 70.

from functools import lru_cache
import csv
import math
import sys
from pathlib import Path


STAY_HOLD_ID = "Main-RAFTER-FLY-TOE-HOLD"
STAY_INSTALLER_NOTE = ("INSTALLATION HOLD. Keep this rafter stay and its receiving purlin in place until temporary "
                       "restraint and the permanent toe connection have engineer-of-record release. See solar-fly-stay-hold.csv.")


def held_stay_pairs():
    """The engineer's registered disposition is an input to the next IFC issue."""
    with Path(__file__).with_name('solar-stay-pairs.csv').open(newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    pairs=[(r['rafter_stay_id'],r['receiving_purlin_id']) for r in rows]
    if len(pairs)!=66 or len({s for s,_ in pairs})!=66 or len({p for _,p in pairs})!=66:
        raise ValueError('HR5 requires the 66 individually reviewed stay and purlin pairs')
    return pairs


def add_stay_hold(data,members):
    from handoff import check
    pairs=held_stay_pairs()
    check(data['checks'],STAY_HOLD_ID,STAY_INSTALLER_NOTE,status='review',
          reference='HR5 stay survey and connection register, solar-fly-stay-hold.csv. IS 800:2007 clause 8.3.2.')
    for stay_id,purlin_id in pairs:
        stay,purlin=members[stay_id],members[purlin_id]
        if (stay['role']!='rafter flange brace' or purlin['role']!='purlin' or
            not stay.get('basis','').split(';')[0].endswith(' of '+purlin_id)):
            raise ValueError(f'{stay_id} and {purlin_id} no longer share the reviewed stay workpoint')
        for member in (stay,purlin):
            member.setdefault('checks',[]).append(STAY_HOLD_ID)
    data['assumptions'].insert(0,'HR5 INSTALLATION HOLD. Keep the 66 marked rafter stays and their receiving purlins in place. '
        'Obtain engineer-of-record release of temporary restraint and the permanent toe detail before removal or installation. '
        'See solar-fly-stay-hold.csv and page 3 of solar-installer-note.pdf.')


def slope_normal_force(cfg):
    return cfg['D_roof']+cfg['D_roof_collateral']+cfg['Lr']


def require_native_retrofit(cfg,snapshot):
    selected=snapshot.get('pv_purlin_retrofit',{})
    quantities=sorted((r.get('section'),r.get('quantity'),r.get('span_mm')) for r in snapshot.get('peb_secondary',[]) if r.get('kind')=='roof purlin')
    if (selected.get('section')!=SECTION or selected.get('added_permanent_kNm2')!=ADDED_PERMANENT_KPA or
        quantities!=[(SECTION,20,SPAN),(SECTION,160,SPAN)] or
        any(k not in snapshot or not math.isclose(snapshot[k],cfg[k],abs_tol=1e-10) for k in ('D_roof','D_roof_pv','D_roof_collateral','Lr'))):
        raise ValueError('HR5 replacement handoff requires the completed native run with matching purlin and additional permanent/seismic loading')


@lru_cache(maxsize=4)
def section_data(cfs):
    path=str(Path(cfs)/'steel_engine')
    if path not in sys.path:
        sys.path.append(path)
    import cfs_generic_sections as generic
    import is811_sections as catalogue
    return generic.props(SECTION),catalogue.props(ORIGINAL)


def section_checks(cfs,cfg,pv,*,profile=None):
    selected,_=section_data(cfs)
    p=selected if profile is None else profile
    import is801_members as c
    adverse=max([0.]+[max(row['roof_leeward_kNm2'],row['roof_windward_kNm2']) for row in cfg['load_plan']['member_wind']])
    suction=max(LOCAL_NET_UPLIFT_KPA,*[-min(row['roof_leeward_kNm2'],row['roof_windward_kNm2']) for row in cfg['load_plan']['member_wind']])
    # The native frame receives the full replacement/hardware allowance. Keeping it here
    # as an additional permanent action as well as the section self-weight is conservative.
    gravity=(slope_normal_force(cfg)+pv+adverse)*SPACING/1000+p['mass_kg_m']*9.81/1000
    wind=suction*SPACING/1000  # no stabilising weight credited
    fy=p['Fy']
    down=c.bending_allowable(p,fy,SPAN,compression_flange_restrained=True,
        zed_basis='Provide continuous verified positive sheet restraint to the outside flange.')
    up=c.bending_allowable(p,fy,SPAN/3,wind_eq=True,
        zed_basis='Provide positive torsional bridging to both flanges at both third points of each span.')
    deflection=lambda load:5*load*SPAN**4/(384*200000*p['Ix'])
    # Four equal module/rail tributaries at the eighth-points. These have the
    # same midspan M as the equivalent uniform action and a slightly higher deflection.
    pv_line=pv*SPACING/1000
    def at_mid(point,offset):
        a=min(offset,SPAN-offset)
        return point*a*(3*SPAN**2-4*a**2)/(48*200000*p['Ix'])
    pv_point=pv_line*SPAN/4
    pv_deflection=sum(at_mid(pv_point,SPAN*k/8) for k in (1,3,5,7))
    gravity_deflection=deflection(gravity-pv_line)+pv_deflection
    wind_deflection=max(deflection(wind),sum(at_mid(wind*SPAN/4,SPAN*k/8) for k in (1,3,5,7)))
    ratios={'IS 801 gravity bending':gravity*SPAN**2/8/down['Ma_Nmm'],
            'IS 801 wind reversal bending':wind*SPAN**2/8/up['Ma_Nmm'],
            'Gravity deflection L/150':gravity_deflection/(SPAN/150),
            'Wind deflection L/150':wind_deflection/(SPAN/150),
            'IS 801 web shear':c.web_shear_64(p,fy,max(gravity,wind)*SPAN/2)['dc'],
            'IS 801 end web crippling at 70 mm':c.web_crippling_65(p,fy,gravity*SPAN/2,BEARING)['dc'],
            'IS 801 rail point web crippling at 50 mm':c.web_crippling_65(p,fy,pv_point,50,end=False)['dc']}
    # Throughout a simply supported beam M is parabolic by load interval and V is
    # linear. For this four-point arrangement check the exact load jumps and both
    # sides plus the shear/moment envelope. Using simultaneous maxima bounds every section.
    for name,load,storm in [('gravity',gravity,False),('uplift',wind,True)]:
        result=c.web_bending_shear_643(p,fy,load*SPAN**2/8,load*SPAN/2,wind_eq=storm)
        ratios['IS 801 combined web bending and shear, '+name]=result['combined']['dc']
    # Check drilled section near each support using a lower bound on remaining Ix
    # and the smallest native permissible bending stress for either load direction.
    ix_net=p['Ix']-2*(18*p['t'])*((p['h']/2)**2+18**2/12)
    ratios['Bending at the two 18 mm web holes per end']=max(gravity,wind)*32*(SPAN-32)/2/(ix_net*min(up['Fb_design_MPa'],down['Fb_design_MPa'])/(p['h']/2))
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>=0 for v in ratios.values()):
        raise ValueError('Incomplete IS 801 retrofit section checks')
    return dict(section=p['label'],checks=ratios,governing=max(ratios,key=ratios.get),dc=max(ratios.values()),
        gravity_line_N_mm=gravity,net_uplift_line_N_mm=wind,gravity_reaction_kN=gravity*SPAN/2000,
        uplift_reaction_kN=wind*SPAN/2000,gravity_deflection_mm=gravity_deflection,uplift_deflection_mm=wind_deflection,
        allowable_deflection_mm=SPAN/150,gravity_moment_capacity_kNm=down['Ma_kNm'],uplift_moment_capacity_kNm=up['Ma_kNm'],
        local_net_uplift_kPa=suction,positive_wind_in_gravity_kPa=adverse,rail_pv_service_vertical_kN=pv_point/1000,rail_service_net_uplift_kN=wind*SPAN/4000,
        section_properties={k:p[k] for k in ('A','Ix','Iy','mass_kg_m','h','b','c','t','Ri','Fy')},
        dimensions_mm=dict(d=p['h'],b=p['b'],tw=p['t'],tf=p['t'],lip=p['c'],r=p['Ri']))


def support_checks(cfs,covered):
    section_data(cfs)
    import is801_members as c
    import india_connections as con
    # Service-load allowables for the 3 mm cold-formed sheet. 420 MPa is the
    # specified minimum Fu, so the native 7.5 Fu/1.35 reduction applies.
    force=max(covered['gravity_reaction_kN'],covered['uplift_reaction_kN'])*1000
    lateral=covered['gravity_reaction_kN']*1000*.1
    v=1.5*force
    h=1.5*lateral
    bolts=c.bolted_connection_75(350,3,16,force/2,2,30,60,bolt_class='4.6',Fu_MPa=420)
    # Extra conservative net section across one 18 mm hole at the 32 mm end.
    # Two bolts are stacked vertically. Only 60 mm of sheet width is credited.
    sheet_allow=0.6*min(350,420/1.35)
    checks={k:r['dc'] for k,r in bolts['checks'].items()}
    checks['Cold-formed web net strip']=force/((60-18)*3*sheet_allow)
    checks['Downslope pull-through at 40 mm square washer']=lateral/2/(4*40*3*.4*(420/1.35))
    thru=con.bolt_capacity_is800(16,'4.6',nn=1,t_mm=3,fu_plate_MPa=420,e_mm=30,p_mm=60,d0_mm=18,lg_mm=32)
    vcap=thru['Vdb_N'];tcap=thru['Tdb_N']
    checks['IS 800 bolt shear and tension']=(v/2/vcap)**2+(h/2/tcap)**2
    # One 25 x 60 mm fin per end, two 6 mm continuous site fillets (48 mm
    # effective per side), max height to load 375 mm. The 25 mm non-sheet
    # plate and 10 mm backing stiffener use E250 B0 with Fu >= 410 MPa.
    plate_t=25.; width=60.; weld=6.; effective=width-2*weld
    height=260+115
    eccentricity=(plate_t+3)/2
    moment=h*height+v*eccentricity
    section=width*plate_t**2/6
    checks['IS 800 fin axial stress plus out-of-plane bending']=(v/(width*plate_t)+moment/section)/(250/1.1)
    # Compression is delivered by the original seat. For redundancy the fin is
    # also checked in compression as a cantilever with effective length 2H.
    from math import pi,sqrt
    euler=pi**2*200000*(width*plate_t**3/12)/(2*height)**2
    chi_input=math.sqrt(width*plate_t*250/euler)
    phi=.5*(1+.76*(chi_input-.2)+chi_input**2)
    chi=min(1.,1/(phi+sqrt(phi**2-chi_input**2)))
    checks['IS 800 fin compression and bending, column curve d']=v/(chi*width*plate_t*250/1.1)+moment/(section*250/1.1)
    w=con.fillet_weld_capacity_is800_N(size_mm=weld,length_mm=effective,fu_MPa=410,n_sides=1,site=True)
    weld_line=math.hypot(v/2+moment/plate_t,h/2)
    checks['IS 800 fin to rafter flange, two site fillets']=weld_line/w['capacity_N']
    # A transverse 10 mm stiffener backs each fin beneath the rafter flange.
    # Bound short transverse cantilever with lever arm 14 mm, width 48 mm.
    checks['Receiving flange local transverse bending']=v*14/((48*25**2/6)*250/1.1)
    stiffener_force=math.hypot(v,h)
    checks['Backing stiffener direct stress and shear']=stiffener_force/(10*60*(250/(math.sqrt(3)*1.1)))
    # A 32 mm outstand eccentricity gives moment on each pair of web welds.
    webw=con.fillet_weld_capacity_is800_N(size_mm=6,length_mm=76,fu_MPa=410,n_sides=2,site=True)
    checks['Backing stiffener web weld group']=math.hypot(v,6*v*32/76+h)/webw['capacity_N']
    topw=con.fillet_weld_capacity_is800_N(size_mm=6,length_mm=48,fu_MPa=410,n_sides=2,site=True)
    checks['Backing stiffener top flange weld group']=stiffener_force/topw['capacity_N']
    seatw=con.fillet_weld_capacity_is800_N(size_mm=6,length_mm=48,fu_MPa=410,n_sides=2,site=True)
    checks['Seat pack welds under downslope service action']=h/seatw['capacity_N']
    checks['Receiving rafter web shear increment']=stiffener_force/(12*76*(250/(math.sqrt(3)*1.1)))
    return dict(checks=checks,max_dc=max(checks.values()),governing=max(checks,key=checks.get),
                gravity_kN=covered['gravity_reaction_kN'],uplift_kN=covered['uplift_reaction_kN'],
                service_downslope_kN=lateral/1000,bolt_group_allowable_kN=bolts['capacity_per_bolt_N']*2/1000,
                limit_state_force_kN=v/1000,local_net_uplift_kPa=covered['local_net_uplift_kPa'])


def detail(model,regions):
    from handoff import check
    from native_joint_parts import bolt,location,plate
    from peb_envelope import contact
    from peb_takeoff import part_weight
    from steltic_openbim_india.geometry import cross,dot,frame,sub
    data=model.data
    covered=section_checks(model.cfs,model.cfg,COVERED_PV_KPA)
    clear=section_checks(model.cfs,model.cfg,0.)
    support=support_checks(model.cfs,covered)
    primary=max(r['DC'] for r in model.native['members'] if r['id'].startswith('roof-'))
    added=support['checks']['Receiving rafter web shear increment']+support['checks']['Receiving flange local transverse bending']
    support['checks']['Conservative rafter global plus local utilization sum']=primary+added
    support['max_dc']=max(support['checks'].values())
    support['governing']=max(support['checks'],key=support['checks'].get)
    ms={m['id']:m for m in data['members']}
    model.materials.setdefault('WELD410',dict(grade='E41, Fu 410 MPa minimum',standard='IS 814 and IS 800'))
    keys={}
    for stage,result in [('clear',clear),('supports',support)]:
        dc=result.get('dc',result.get('max_dc'))
        keys[stage]=check(data['checks'],model.pre+'Z-'+stage.upper(),f"PV retrofit {stage}, governing {result['governing']}.",
                'pass' if dc<=1 else 'fail',dc,'IS 801:1975 sections 5–7; IS 800:2007 sections 7 and 10')
    added_by_piece={}
    piece_count=covered_count=0
    for m in ms.values():
        if m['role']!='purlin':continue
        piece_count+=1
        station=model.peb_secondary_stations[m['id']][0]
        active=any(x0-SPACING/2<station<x1+SPACING/2 for x0,x1,_,_ in regions)
        covered_count+=active
        if not active:m['checks']=[keys['clear']]
        m['checks'].append(keys['supports'])
        m['basis']='Simply supported cut-to-length GP350 purlin. Positive sheet restraint and two third-point torsional bridges per span required.'
        added_by_piece[m['id']]=0.
    if (piece_count,covered_count)!=(180,160):
        raise ValueError(f'PV replacement count/coverage changed to {piece_count}/{covered_count}')
    worst_pack=worst_root_gap=0.
    ends=0
    for j in data['connections']:
        if j['type']!='purlin bearing':continue
        host=ms[j['members'][0]]
        host_dim=data['profiles'][host['profile']]['dimensions_mm']
        if host_dim['b']<180 or host_dim['tf']<25 or host_dim['tw']<12:
            raise ValueError(f"{j['id']}: revised rafter flange/web requires a new local check")
        _,primary_depth,_=frame(host['start'],host['end'],host.get('ref_direction'))
        if primary_depth[2]<0:primary_depth=tuple(-a for a in primary_depth)
        for serial,mid in enumerate(j['members'][1:],1):
            m=ms[mid]
            if m['role']!='purlin':raise ValueError(f'{mid}: unexpected bearing member')
            ends+=1
            x,n,run=frame(m['start'],m['end'],m['ref_direction'])
            if n[2]<=0 or run[1]<.999:raise ValueError('Unexpected roof purlin orientation')
            key=j['id']+'-P'+str(serial)
            at=min((m['start'],m['end']),key=lambda q:abs(q[1]-j['at'][1]))
            sign=1 if abs(at[1]-m['start'][1])<.01 else -1
            bottom=location(at,(n,-140),(x,1.5))
            def face(q):return contact(host,data['profiles'],q,n)
            gaps=[dot(sub(q,face(q)),n) for q in (bottom,location(bottom,(x,25)))]
            pack=min(gaps)
            worst_pack=max(worst_pack,max(gaps));worst_root_gap=max(worst_root_gap,max(gaps)-pack)
            if min(gaps)<0 or max(gaps)>260 or max(gaps)-pack>2:
                raise ValueError(f'{key}: packed support geometry outside checked height/root-gap envelope: {gaps}')
            # The cleat sits on the side opposite the lower Z outstand. Both
            # incoming pieces have their own 60 mm fin and backed load path.
            y0=2 if sign==1 else -62
            root=location(bottom,(n,-pack),(run,y0))
            holes=[(pack+height,30,9) for height in (55,115)]
            fin=plate(key+'-FIN',root,n,run,pack+145,60,25,'E250B0',holes)
            parts=[fin]
            # Cross-web stiffener lies directly below the cleat. Clip its root
            # 16 mm for the existing built-up rafter web/flange weld.
            s0=location(bottom,(x,7.5))
            def underside(q):
                shift=tuple(v*host_dim['tf'] for v in primary_depth)
                outer=face([v+v2 for v,v2 in zip(q,shift)])
                return [v-v2 for v,v2 in zip(outer,shift)]
            roots=[dot(sub(underside(q),q),n) for q in (s0,location(s0,(x,10)))]
            web=host_dim['tw']/2
            under=location(s0,(n,min(roots)))
            def q(distance,below):return location(under,(run,sign*distance),(n,-below))
            ring=[q(web+16,0),q(90,0),q(90,18),q(web+10,110),q(web,110),q(web,16)]
            if dot(cross(sub(ring[1],ring[0]),sub(ring[2],ring[0])),x)<0:ring.reverse()
            parts.append(dict(id=key+'-ST',kind='plate',material='E250B0',outline=ring,thickness_mm=10))
            for i,z in enumerate((55,115),1):
                at_bolt=location(bottom,(run,sign*32),(n,z))
                # One square washer on the sheet face prevents local pull-through.
                worg=location(at_bolt,(x,-7),(n,-20),(run,-20))
                parts.append(plate(key+f'-WASH{i}',worg,n,run,40,40,4,'E250B0',[(20,20,9)]))
                parts.append(bolt(model,key+f'-B{i}',at_bolt,x,-7,25,16,'4.6'))
                m.setdefault('member_voids',[]).append(dict(id=key+f'-WH{i}',connection=j['id'],kind='bore',
                    start=location(at_bolt,(x,-4)),end=location(at_bolt,(x,1)),diameter_mm=18))
            # Double continuous fillets on each recorded interface are specified by
            # their start, end and leg on the detail schedule. The mass allowance
            # includes their full lengths, rolled coating and unmodelled nuts/heads.
            parts_weight=sum(part_weight(part) for part in parts)
            # Charge the added heel-bearing strip at its maximum thickness and
            # split a shared seat between its two purlin ends.
            added_width=j['parameters']['bearing_width_mm']-40
            if added_width<=0 or added_width>30:raise ValueError('Retrofit pack fails to support the Z heel')
            pack_increment=added_width*140*j['parameters']['maximum_packing_mm']*7.85e-6*9.81/1000
            parts_weight+=pack_increment/(len(j['members'])-1)
            extra_weld_and_heads_kg=.65  # bounds 6 fillets and two M16 heads/nuts per end
            added_by_piece[mid]+=parts_weight+extra_weld_and_heads_kg*9.81/1000
            j['parts'].extend(parts)
        j['parameters'].update(purlin_end_fin_width_mm=60,purlin_end_fin_thickness_mm=25,
            purlin_end_fin_height_above_soffit_mm=145,fin_start_from_grid_mm=2,bolt_station_from_grid_mm=32,
            bolt_count_per_end=2,bolt_elevations_from_soffit_mm=[55,115],bolt_grade='4.6',bolt_diameter_mm=16,
            hole_diameter_mm=18,sheet_washer_mm='40 x 40 x 4',under_flange_stiffener_mm='10 thick, 90 outstand from grid, 110 deep, 16 root cope',
            welds='6 mm continuous site fillets both sides of fin foot and both sides of stiffener at flange and rafter web. Weld heel-bearing pack to rafter with two 60 mm long 6 mm fillets per purlin end, E41 minimum.',
            calculated_dc=round(support['max_dc'],6))
        j['description']='GR5. Seat carries compression. Two M16 class 4.6 web bolts at each purlin end transfer reversal and downslope action to the welded 25 mm fin. Align the 10 mm clipped rafter stiffener below it. See HR5 retrofit attachment calculation and installer detail for weld lengths, washer, inspection and erection restraints.'
    if ends!=360:raise ValueError('Each replacement purlin requires two scheduled end attachments')
    new,old=section_data(model.cfs)
    # Project includes 10% extra on section weight for procurement/secondary allowances
    # and a conservative 0.65 kg/end for welds, nuts and heads.
    section_increase=(new['mass_kg_m']-old['mass_kg_m'])*SPAN/1000*1.1*9.81/1000
    extras=[v+section_increase for v in added_by_piece.values()]
    unit_allowance=ADDED_PERMANENT_KPA*SPAN*SPACING/1e6
    roof_allowance=ADDED_PERMANENT_KPA*2250
    ratio=max(max(extras)/unit_allowance,sum(extras)/roof_allowance)
    check(data['checks'],model.pre+'PV-RETROFIT-MASS',f'Added steel and attachment weight {sum(extras):.2f} kN against {roof_allowance:.2f} kN on the native roof. Heaviest span {max(extras):.3f} kN against {unit_allowance:.3f} kN.', 'pass' if ratio<=1 else 'fail',ratio,'IS 875 Part 1 permanent actions; measured occurrence take-off')
    data['assumptions'].append('HR5 uses 180 cut-to-length 7.5 m replacement purlins, 360 independently supported ends and 720 M16 bolts. Provide positive sheet restraint and torsional bridging of both flanges at both third points of each span. Supplier to confirm stiffness, rail/clamp reactions and local wind pressures within the calculated envelope, coating repair and attachment of retained rafter fly braces. Erection requires engineer-approved temporary restraint.')
    add_stay_hold(data,ms)
    return dict(section=SECTION,original_section=ORIGINAL,max_purlin_dc=covered['dc'],covered=covered,clear=clear,
                support=support,support_check_max_dc=support['max_dc'],replaced_purlins=piece_count,covered_purlins=covered_count,
                clear_purlins=piece_count-covered_count,ends=ends,bolts=2*ends,max_packing_mm=worst_pack,
                max_root_gap_mm=worst_root_gap,added_weight_kN=sum(extras),max_piece_weight_increment_kN=max(extras),
                applied_weight_kN=roof_allowance,applied_increment_kPa=ADDED_PERMANENT_KPA,per_piece_allowance_kN=unit_allowance,
                added_weight_dc=ratio,failing_purlins=sum(v['dc']>1 for v in [covered]*covered_count+[clear]*(piece_count-covered_count)),
                scope='All 180 main roof purlins and both attachments of each purlin')
