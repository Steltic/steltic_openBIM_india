"""Carry the HR5 cold-formed calculation into the native PEB report and assets."""
import csv
import hashlib
import json
import math
import re
from pathlib import Path

from solar_retrofit import COVERED_PV_KPA,SECTION,SPAN,SPACING,section_checks


def calculate(pipeline,name,cfg,job):
    # The native report displays roof dead components at three decimal places.
    # Render this exact four-decimal tributary input in both native report passes.
    import report_first_wave as report_inputs
    standard_rows=report_inputs.dead_load_rows
    def pv_rows(source):
        table=standard_rows(source)
        values=[row for row in table if row[0]=='Rooftop solar PV (modules, rails, clamps)']
        if len(values)!=1:raise ValueError('Native PV gravity table is incomplete')
        values[0][1]=f"{source['D_roof_pv']:.4f}"
        return table
    report_inputs.dead_load_rows=pv_rows
    try:
        result=pipeline.design_and_report(name,cfg)
    finally:
        report_inputs.dead_load_rows=standard_rows
    if not result.get('blocked') and not result.get('error'):
        complete_assets(job,cfg)
    return result


def records(cfg,cfs,job):
    records=[]
    evidence={}
    for name,pv,quantity in [('PV tributary',COVERED_PV_KPA,160),('clear roof',0.,20)]:
        result=section_checks(cfs,cfg,pv)
        label=f'Roof purlins ({name}, {quantity} pieces)'
        evidence[label]=result
        checks=[dict(name=k,value=v,limit=1.,dc=v,ok=v<=1.,clause=k,combo='Roof service envelope') for k,v in result['checks'].items()]
        records.append(dict(id=label,kind='roof purlin',group='secondary',section=SECTION,checks=checks,
            mass_kg=quantity*SPAN/1000*result['section_properties']['mass_kg_m'],quantity=quantity,span_mm=SPAN,spacing_mm=SPACING,
            continuity='Simply supported 7.5 m cut lengths with individually bolted ends',
            design_basis='IS 801:1975 on the computed GP350 lipped Z section. Base-metal thickness 3.0 mm.',
            source=f'IS 801 GP350 Z275. {quantity} replacement pieces. {pv:g} kN/m² local PV. 70 mm end bearing. Frame PV average {cfg["D_roof_pv"]:.4f} kN/m².'))
    source=job/'inputs/solar-secondary.json'
    raw=(json.dumps(evidence,indent=2)+'\n').encode('utf-8')
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(raw)
    for row in records:
        row.update(file=str(source.resolve()),sha256=hashlib.sha256(raw).hexdigest())
    cfg['peb_secondary']=records
    cfg['name']='IN_Ex5 Bengaluru factory rooftop PV retrofit'
    return records


def complete_assets(job,cfg):
    """Complete the native asset exchange before source fingerprints are issued."""
    from viewer3d import _render,_saved_geometry
    job=Path(job)
    package=json.loads((job/'design/calc_package.json').read_bytes())
    selected={r['id']:r for r in cfg['peb_secondary']}
    actual={r['id']:r for r in package['secondary_members'] if r['id'] in selected}
    if actual.keys()!=selected.keys() or any(actual[k]['section']!=SECTION or actual[k]['file_sha256']!=v['sha256']
        or abs(actual[k]['DC']-max(c['dc'] for c in v['checks']))>1e-8 for k,v in selected.items()):
        raise ValueError('Native HR5 secondary-member import did not retain the selected section, checks and source')
    # The native PEB importer sizes custom Zs, but its legacy BOM assigns every
    # imported row the same catalogue/lap text. Bind these columns to the actual
    # analysed lengths, coating, bill quantity and individual, simply supported ends.
    path=job/'design/bom.csv'
    with path.open(encoding='utf-8',newline='') as stream:
        rows=list(csv.reader(stream))
    found=set()
    for row in rows:
        if row and row[0] in selected:
            design=selected[row[0]]
            if row[0] in found or row[2]!=SECTION or abs(float(row[6])-design['mass_kg'])>.051:
                raise ValueError('Native PEB bill differs from the calculated replacement inventory')
            found.add(row[0])
            row[3:6]=['Roll-formed GP350 Z275, 3.0 mm base metal','7500, simply supported cut length',str(design['quantity'])]
    if found!=set(selected):raise ValueError('Missing HR5 native purlin BOM group')
    with path.open('w',encoding='utf-8',newline='') as stream:
        csv.writer(stream).writerows(rows)
    viewer=job/'viewer_3d.html'
    data=_saved_geometry(viewer)
    inputs=[['Cold-formed roof purlins',f'180 × {SECTION}, 7.5 m simply supported'],
            ['Roof permanent load','0.195 kN/m² including 0.035 kN/m² additional replacement steel and end fittings'],
            ['PV load','0.1125 kN/m² primary frame average and 0.15 kN/m² on 160 covered purlins']]
    data['meta']['stats']=[r for r in data['meta']['stats'] if r[0] not in {x[0] for x in inputs}]+inputs
    # The standalone native rebuilder recalculates its analytical statistics.
    # Its persistent model line is displayed in both the original and rebuilt viewer.
    line=f"HR5 roof system · 180 × {SECTION} · 0.195 kN/m² roof dead · 0.1125 kN/m² PV average (0.15 covered)"
    original=data['meta'].get('model_line','').partition('HR5 roof system')[0].rstrip(' ·')
    data['meta']['model_line']=' · '.join(x for x in (original,line) if x)
    data['meta']['secondary_members']={r['id']:dict(section=r['section'],quantity=r['quantity'],dc=actual[r['id']]['DC'],
        mass_kg=r['mass_kg'],span_mm=r['span_mm']) for r in selected.values()}
    viewer.write_bytes(_render(data,data['meta']['title']).encode('utf-8'))
    std=job/'model.std'
    text=std.read_bytes()
    old_title=b'Dead TITLE COLLATERAL 0.150 + SOLAR PV '+f"{cfg['D_roof_pv']:.3f}".encode()+b' kN/m2 ON THE ROOF'
    new_title=old_title.replace(f"{cfg['D_roof_pv']:.3f} kN/m2".encode(),f"{cfg['D_roof_pv']:.4f} kN/m2".encode())
    if old_title not in text and new_title not in text:raise ValueError('Unrecognized native HR5 collateral/PV loadcase')
    text=text.replace(old_title,new_title)
    marker=b'* HR5 replacement roof purlins'
    if marker not in text:
        newline=b'\r\n' if b'\r\n' in text else b'\n'
        header,rest=text.split(newline,1)
        if header!=b'STAAD SPACE':raise ValueError('Unexpected native STAAD header')
        comment=[b'* HR5 replacement roof purlins (separately checked to IS 801):',
                 b'* 180 x Z280X75X25X3.0-G350, span 7500 mm, restraint at thirds.',
                 b'* Roof dead 0.195 kN/m2 includes 0.035 replacement/connection allowance.',
                 b'* DL2 PV frame average 0.1125 kN/m2. Local covered PV 0.15 kN/m2.',
                 b'* Primary model carries these purlins as tributary load and restraints.']
        text=newline.join([header,*comment,rest])
    std.write_bytes(text)


def staad_dead_loads(job):
    """Sum exported member and joint actions independently in the primary vertical direction."""
    loads={}
    text=(job/'model.std').read_text(encoding='utf-8-sig')
    for block in re.split(r'^LOAD (?=\d+ LOADTYPE )',text,flags=re.M)[1:3]:
        case=int(block.split(' ',1)[0])
        total=0.
        for line in block.splitlines():
            words=line.split()
            if len(words)>5 and words[1:3]==['UNI','GY']:
                total+=float(words[3])*(float(words[5])-float(words[4]))
            elif len(words)>3 and words[1:3]==['CON','GY']:
                total+=float(words[3])
            elif len(words)>2 and words[0].isdigit() and 'FY' in words:
                total+=float(words[words.index('FY')+1])
        declared=re.search(r'^\* resultant of this case .*?:\s+([-+.e\d]+)\s+([-+.e\d]+)\s+([-+.e\d]+)',block,re.M)
        if not declared:raise ValueError(f'Missing native STAAD resultant for dead-load case {case}')
        loads[case]=dict(unrounded_resultant_kN=-float(declared[3]),summed_printed_statement_kN=-total)
    if set(loads)!={1,2}:raise ValueError('Both native permanent load cases are required')
    return loads


def verify_outputs(job,original_pv,base):
    from viewer3d import _saved_geometry
    cfg=json.loads((job/'design/cfg_snapshot.json').read_bytes())
    calc=json.loads((job/'design/calc_package.json').read_bytes())
    report=(job/'report.html').read_text(encoding='utf-8-sig')
    if not re.search(r'Rooftop solar PV \(modules, rails, clamps\)</td>\s*<td>0\.1125</td>',report):
        raise ValueError('Native gravity table lost the four-decimal PV input')
    viewer=_saved_geometry(job/'viewer_3d.html')
    bill=list(csv.DictReader((job/'design/bom.csv').read_text(encoding='utf-8-sig').splitlines()))
    rows=[r for r in bill if r['kind']=='roof purlin']
    solver_rows=list(csv.DictReader((job/'design/member_schedule.csv').read_text(encoding='utf-8-sig').splitlines()))
    expected={r['id']:r for r in cfg['peb_secondary']}
    for r in rows:
        spec=expected[r['item']]
        if (r['section']!=spec['section'] or int(r['qty'])!=spec['quantity'] or abs(float(r['mass_kg'])-spec['mass_kg'])>.051 or
            r['size_mm']!='7500, simply supported cut length' or 'lapped' in r['size_mm'] or r['item'] not in report or SECTION not in report):
            raise ValueError('Native bill or design report differs from the selected HR5 purlins')
    if (sorted(int(r['qty']) for r in rows)!=[20,160] or viewer['meta']['secondary_members'].keys()!=expected.keys() or
        not all(s in viewer['meta']['model_line'] for s in (SECTION,'0.195','0.1125','0.15 covered'))):
        raise ValueError('Native HR5 bill and analytical viewer must show both groups of replacement purlins')
    if any(v['section']!=SECTION or v['quantity']!=expected[k]['quantity'] for k,v in viewer['meta']['secondary_members'].items()):
        raise ValueError('The primary model viewer has a different replacement purlin schedule')
    if any(r['section'] in (SECTION,'LZ280X75X20X2.55') for r in solver_rows):
        raise ValueError('The primary finite-element schedule double-models cold-formed purlins already represented by tributary loading')
    if 'LZ280X75X20X2.55' in report or 'LZ280X75X20X2.55' in (job/'design/bom.csv').read_text(encoding='utf-8-sig'):
        raise ValueError('A current HR5 native table has the superseded section')
    totals=[staad_dead_loads(p) for p in (base,original_pv,job)]
    seismic=[json.loads((p/'design/cfg_snapshot.json').read_bytes())['load_plan']['seismic_summary']['W_kN'] for p in (base,original_pv,job)]
    engine_weights=[json.loads((p/'design/calc_package.json').read_bytes())['seismic_calc']['W_engine_kN'] for p in (base,original_pv,job)]
    if any(not math.isclose(engine,round(design,1),abs_tol=.001) for engine,design in zip(engine_weights,seismic)):
        raise ValueError('Native analysis engine seismic weight differs from the design at its published 0.1 kN precision')
    measured={}
    for k,case,steps,action in [('replacement',1,(1,2),.035*2250),('pv',2,(0,1),.1125*2250)]:
        lo,hi=steps
        measured[k]={key:round(totals[hi][case][key]-totals[lo][case][key],4) for key in totals[hi][case]}
        measured[k].update(seismic_weight_delta_kN=round(seismic[hi]-seismic[lo],4),design_kN=action)
        measured[k]['analysis_engine_weight_delta_kN']=round(engine_weights[hi]-engine_weights[lo],4)
        if (not math.isclose(measured[k]['unrounded_resultant_kN'],action,abs_tol=.002) or
            not math.isclose(measured[k]['seismic_weight_delta_kN'],action,abs_tol=.002) or
            not math.isclose(measured[k]['analysis_engine_weight_delta_kN'],round(seismic[hi],1)-round(seismic[lo],1),abs_tol=.001) or
            not math.isclose(measured[k]['summed_printed_statement_kN'],action,abs_tol=.12)):
            raise ValueError(f'HR5 {k} dead load must be counted once in the native gravity, STAAD and seismic models')
    if totals[1][2]!=totals[2][2]:raise ValueError('The PV permanent-load case changed when adding the replacement steel')
    mass=sum(r['mass_kg'] for r in cfg['peb_secondary'])
    tonnage=calc['peb']['tonnage']['kg']['secondary']
    if not math.isclose(mass,tonnage,abs_tol=.051):raise ValueError('Native secondary tonnage differs from the issued cut-length bill')
    itemized=next(float(r['mass_kg']) for r in bill if r['item']=='TOTAL')
    classified=next(float(r['mass_kg']) for r in bill if r['item']=='TOTAL (take-off)')
    if not math.isclose(classified,calc['peb']['tonnage']['total_kg'],abs_tol=.051):raise ValueError('Native BOM category total differs from its calculation package')
    return dict(status='pass',actual_cut_length_mass_kg=round(mass,3),native_secondary_tonnage_kg=tonnage,
        native_itemized_bill_total_kg=itemized,native_category_takeoff_total_kg=classified,
        covered_bill_quantity=160,clear_bill_quantity=20,primary_finite_element_schedule_rows=len(solver_rows),
        analytic_viewer_primary_elements=len(viewer['elements']),as_built_seismic_weight_kN=seismic[0],
        as_built_with_pv_seismic_weight_kN=seismic[1],replacement_seismic_weight_kN=seismic[2],incremental_load_checks=measured,
        primary_model='Purlins are separately checked simply supported pieces. Loads and restraints act on the primary frame. The bill contains the full installed cut-length mass. The frame and seismic models receive the incremental replacement allowance once.')
