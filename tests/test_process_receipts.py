import pytest

from ozagia.eval.process_receipts import receipt_shape, replay


def test_receipt_slot_does_not_read_ambiguous_or_non_numeric_metadata():
    assert receipt_shape('kiro', 'Output:\n[redacted output]\nExit Code: 17') == ('kiro exit code colon last true', 17)
    assert receipt_shape('kiro', 'Exit Code: 17\nCounter: 1') == (None, None)
    assert receipt_shape('opencode', 'Tool status: completed') == (None, None)


def test_receipt_replay_requires_distinct_earlier_projects():
    fixture = {'teaching': [{'session': 'a', 'project': 'shared', 'date': '2026-01-01'}],
               'held_out': [{'session': 'b', 'project': 'shared', 'date': '2026-02-01'}]}
    with pytest.raises(ValueError, match='share a project'):
        replay(fixture, None)


def test_native_receipt_rule_learns_a_slot_not_the_example_values():
    pytest.importorskip('substrate_rs._native')
    teaching = [dict(source='kiro', session=session, project='train', date='2026-01-01',
                     frame=f'Output:\n[redacted output]\nExit Code: {code}', value=code)
                for session, code in [('a', 0), ('b', 1)]]
    fixed = dict(project='test', date='2026-02-01')
    cases = [dict(fixed, id='code', source='kiro', session='c', frame='Output:\n[redacted output]\nExit Code: 9', value=9),
             dict(fixed, id='opaque', source='opencode', session='d', frame='Tool status: completed', open='evidence')]
    def model(_):
        return {'open': 'evidence'}, {'input_tokens': 10}

    result = replay(dict(teaching=teaching, held_out=cases), model)['summary']
    assert result['learned']['before_receipt']['outcomes'] == {'correct_held_open': 2}
    assert result['learned']['after_receipt']['outcomes'] == {'correct_effect': 1, 'correct_held_open': 1}
    assert result['learned']['after_receipt']['consultations'] == 1
    assert result['frozen']['after_receipt']['consultations'] == 2
