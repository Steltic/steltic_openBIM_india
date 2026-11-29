"""Regression coverage for a finer cladding grid meeting native rounded column axes."""
import copy
import gzip
import json
from pathlib import Path
import sys

from steltic_openbim_india.geometry import frame


ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'validation/cfs'))
from verify_wall_interfaces import verify


def test_issued_fabrication_note_and_receipts_use_registered_end_planes():
    base=ROOT/'validation/cfs'
    proof=json.loads((base/'fabrication-note-reissue.json').read_bytes())
    assert len(proof['cases'])==15
    for row in proof['cases']:
        issue=json.loads((base/row['case']/'result.json').read_bytes())
        assert row['issued']['reissued_handoff_sha256']==issue['handoff_sha256']
        assert row['issued']['all_other_handoff_bytes_identical']
        assert row['replay']['all_other_handoff_bytes_identical']
        assert row['permanent_load_application_and_capacity_identical']
        assert not any('untrimmed member ends' in text.lower() for text in issue['assumptions'])
        assert any('registered end planes' in text and 'M-series member preparations' in text for text in issue['assumptions'])


def test_displaced_column_face_fails_actual_support_check():
    with gzip.open(ROOT/'validation/cfs/IN_CFS_Ex1/handoff.json.gz','rt',encoding='utf-8') as source:
        case=json.load(source)
    joint=next(j for j in case['connections'] if j['type']=='Girt packed shear cleat')
    members={m['id']:m for m in case['members']}
    girt,column=(copy.deepcopy(members[k]) for k in joint['members'])
    interface=dict(members=[girt,column],connections=[joint],profiles=case['profiles'])
    assert verify(interface)['passed']
    # A 0.05 mm coordinate mismatch previously survived matching rounded grid
    # keys. The girt and its clip still line up with each other in this example.
    axis=frame(girt['start'],girt['end'],girt.get('ref_direction'))[2]
    for end in ('start','end'):
        column[end]=[a+.05*d for a,d in zip(column[end],axis)]
    receipt=verify(interface)
    assert not receipt['passed']
    assert any('actual receiving section' in row['reason'] for row in receipt['first_issues'])
