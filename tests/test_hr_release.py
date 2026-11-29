from pathlib import Path
import json
import math

import pytest


def test_slot_probes_cover_concave_vertices_and_islands_inside_the_cut():
    from shapely.geometry import Point, Polygon
    from steltic_openbim_india.audit_features import slot_probes
    cut=Polygon([(0,0),(10,0),(10,3),(3,3),(3,10),(0,10)],
                [[(.5,1),(.5,2),(1.5,2),(1.5,1)]])
    probes=[Point(p) for p in slot_probes(cut)]
    assert all(cut.contains(p) for p in probes)
    for ring in (cut.exterior,*cut.interiors):
        for vertex in ring.coords[:-1]:
            assert min(Point(vertex).distance(p) for p in probes)<.5


def test_roof_fin_holes_follow_lowered_bolts_and_only_cut_the_bottom_flange():
    directory=Path(__file__).resolve().parents[1]/'validation/hr/IN_Ex11'
    source=json.loads((directory/'handoff.json').read_bytes())
    evidence=json.loads((directory/'evidence.json').read_bytes())['fin_end_details']
    members={m['id']:m for m in source['members']}
    joints={j['id']:j for j in source['connections']}
    assert len(evidence['installed'])==18
    for change in evidence['installed']:
        member=members[change['beam']]
        joint=joints[change['joint']]
        receiver=members[change['receivers'][0]]
        assert change['fin_vertical_offset_mm']<0
        assert all(change[k]<=1 for k in ('strength','deflection','net_section','block_shear','cjp_DC'))
        assert change['fin_root_coverage'][0]['supported_mm']==change['fin_root_coverage'][0]['root_height_mm']
        bores=[v for v in member['member_voids'] if v['connection']==joint['id'] and v['kind']=='bore']
        bolts=[p for p in joint['parts'] if p['kind']=='bolt']
        assert len(bores)==len(bolts)==joint['parameters']['bolt_count']
        for hole,bolt in zip(bores,bolts):
            direction=[b-a for a,b in zip(bolt['start'],bolt['end'])]
            length=math.hypot(*direction)
            unit=[v/length for v in direction]
            delta=[v-a for v,a in zip(hole['start'],bolt['start'])]
            along=sum(a*b for a,b in zip(unit,delta))
            assert math.hypot(*(q-along*n for q,n in zip(delta,unit)))<.02
        plate=next(p for p in joint['parts'] if p['kind']=='plate')
        assert max(p[2] for p in plate['outline'])<=max(receiver['start'][2],receiver['end'][2])-9.99
        slots=[v for v in member['member_voids'] if v['connection']==joint['id'] and v['kind']=='slot']
        assert len(slots)==2 and change['relief']
        assert all(max(p[2] for p in slot['outline'])+slot['thickness_mm']<joint['at'][2] for slot in slots)


def test_hr_audit_requires_each_units_finished_native_report(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'validation' / 'hr'))
    from run_case import require_finished_reports

    units = ('Office', 'Workshop')
    (tmp_path / 'STATUS.engine.md').write_text('Composite status')
    for unit in units:
        folder = tmp_path / 'units' / unit
        (folder / 'design').mkdir(parents=True)
        (folder / 'design' / 'calc_package.json').write_text('{}')
        (folder / 'report.html').write_text('<html><body>Analysis</body></html>')
        (folder / 'STATUS.engine.md').write_text('Final status')

    folder = tmp_path / 'units' / 'Workshop'
    (folder / 'report.html').write_text('<html><body>Analysis in progress')
    with pytest.raises(ValueError, match='native HTML report is unfinished'):
        require_finished_reports(tmp_path, units)
    (folder / 'report.html').write_text('<html><body>Analysis complete</body></html>')
    (folder / 'STATUS.engine.md').unlink()
    with pytest.raises(ValueError, match='STATUS.engine.md'):
        require_finished_reports(tmp_path, units)
    (folder / 'STATUS.engine.md').write_text('Final status')
    require_finished_reports(tmp_path, units)
