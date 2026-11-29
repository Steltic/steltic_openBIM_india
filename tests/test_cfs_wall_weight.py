"""Keep the permanent-load supplement bound to each frozen physical CFS issue."""
import gzip
import hashlib
import json
from pathlib import Path

import pytest


BASE=Path(__file__).resolve().parents[1]/'validation/cfs'


def test_permanent_load_summary_binds_every_case_receipt():
    summary=json.loads((BASE/'wall-weight-summary.json').read_bytes())
    assert len(summary['buildings'])==15
    for row in summary['buildings']:
        report=BASE/row['evidence_file']
        assert hashlib.sha256(report.read_bytes()).hexdigest()==row['evidence_sha256']
        result=json.loads(report.read_bytes())
        assert row['net_kg']==pytest.approx(result['steel_mass_kg']['net_kg'])
        assert row['largest_additional_single_joint_force_N']==result['clip_root_gravity']['max_force_N']


@pytest.mark.parametrize('number',range(1,16))
def test_frozen_wall_weight_companion(number):
    case=BASE/f'IN_CFS_Ex{number}'
    result=json.loads((case/'wall-weight-result.json').read_bytes())
    issued=json.loads((case/'result.json').read_bytes())
    assert result['issued_handoff_sha256']==issued['handoff_sha256']
    expected={
        'wall-weight-loads.json.gz':result['applied_load_file_sha256'],
        'wall-weight-native.json.gz':result['native_evidence_sha256'],
        'wall-weight-span-checks.json.gz':result['additional_span_checks']['source_sha256'],
    }
    for filename,sha in expected.items():
        assert hashlib.sha256((case/filename).read_bytes()).hexdigest()==sha
    with gzip.open(case/'wall-weight-loads.json.gz','rt',encoding='utf-8') as stream:
        loads=json.load(stream)
    mass=result['steel_mass_kg']
    assert mass['net_kg']==pytest.approx(mass['gross_kg']-mass['endcut_kg']-mass['web_bore_kg'])
    assert sum(r['gross_kg'] for r in loads['receivers'])==pytest.approx(mass['gross_kg'])
    assert result['passed_native_and_frozen_section_gates']
    assert not any(result['frozen_schedule_changes'].values())
    assert result['seismic_increment_kN']+.002>=result['gross_added_kN']
    if number==3:
        assert 'nodal_dead_loads' not in loads['application']
        assert loads['application']['clad_increment_kNm2']>0
    else:
        nodal=sum(-r['Fz_N'] for r in loads['application']['nodal_dead_loads'])
        assert nodal/1000==pytest.approx(result['gross_added_kN'],abs=1e-5)
        assert all(level['covered'] for level in result['weight_by_level'])
