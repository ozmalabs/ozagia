import json
import pytest

from ozagia.eval.competing_receipts import description_replay, review_packet, window_sample


def test_claude_review_links_result_and_collects_only_visible_prose(tmp_path):
    session = '.claude/projects/sample/run.jsonl'
    path = tmp_path / session
    path.parent.mkdir(parents=True)
    rows = [
        {'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'id': 'one', 'name': 'Bash', 'input': {'command': 'pytest -q'}},
        ]}},
        {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'one', 'content': [{'type': 'text', 'text': '12 passed'}]},
        ]}},
        {'type': 'assistant', 'message': {'content': [
            {'type': 'thinking', 'thinking': 'Unpublished reasoning'},
            {'type': 'text', 'text': 'The unit suite passed.'},
        ]}},
    ]
    path.write_text('\n'.join(map(json.dumps, rows)))
    case = {'id': 'window', 'source': 'claude', 'session': session,
            'receipts': [{'result_line': 2, 'call_id': 'one'}]}
    fixture = {'cases': [case], 'coverage': {}}
    result, = review_packet(fixture, tmp_path)['candidates']
    assert result['followup'] == 'The unit suite passed.'
    assert result['receipts'][0]['payload']['content'] == '12 passed'
    assert [(event['line'], event['payload']['toolCallId']) for event in result['anchor_calls']] == [(1, 'one')]

    rows[1]['message']['content'].append({'type': 'tool_result', 'tool_use_id': 'two', 'content': '13 passed'})
    path.write_text('\n'.join(map(json.dumps, rows)))
    assert review_packet(fixture, tmp_path)['review_coverage']['invalid_result_boundary'] == 1


def test_competing_receipt_sample_preserves_only_frames_and_requires_distinct_calls():
    def call(index, code):
        return json.dumps(dict(source='kiro', session='private-session', cwd='/private/project',
                               timestamp='2026-11-01', call_id=str(index), command='private command',
                               result={'output': f'Output:\nprivate result\nExit Code: {code}', 'success': code == 0}))

    teaching = [{'date': '2026-09-01', 'project': 'earlier', 'session': 'earlier'}]
    assert not window_sample([call(1, 0), call(1, 2), call(3, 0)], teaching)['cases']
    result = window_sample([call(1, 0), call(2, 2), call(3, 0)], teaching)
    assert result['cases'][0]['value'] == 2
    assert 'private' not in json.dumps(result)


def test_count_review_accepts_same_exit_codes_but_excludes_previous_sessions():
    corpus = [json.dumps(dict(source='kiro', session=session, cwd='/project', timestamp='2026-11-01',
                              call_id=str(index), result={'line': index, 'success': True,
                                                         'output': f'Output:\n{index} tests passed\nExit Code: 0'}))
              for session in ('previous', 'fresh') for index in range(1, 4)]
    teaching = [{'date': '2026-09-01', 'project': 'earlier', 'session': 'earlier'}]
    fixture = window_sample(corpus, teaching, for_review=True, count_windows=True, excluded_sessions={'previous'})
    assert [case['session'] for case in fixture['cases']] == ['fresh']


def test_count_review_can_include_unframed_results_without_inventing_exit_codes():
    teaching = [{'date': '2026-09-01', 'project': 'earlier', 'session': 'earlier'}]
    corpus = [json.dumps(dict(source='kiro', session='fresh', cwd='/project', timestamp='2026-11-01',
                              call_id=str(index), result={'line': index, 'output': '12 tests passed'}))
              for index in range(1, 4)]
    assert not window_sample(corpus, teaching, for_review=True, count_windows=True)['cases']
    result = window_sample(corpus, teaching, for_review=True, count_windows=True, allow_unframed=True)
    case, = result['cases']
    assert [receipt['frame'] for receipt in case['receipts']] == [None, None, None]
    assert result['coverage']['kiro_eligible_unframed_results'] == 3


def test_same_description_with_different_codes_leaves_binding_open():
    pytest.importorskip('substrate_rs._native')
    teaching = [{'date': '2026-09-01', 'project': 'earlier', 'session': 'earlier',
                 'source': 'kiro', 'frame': 'Output:\n[redacted output]\nExit Code: 1'}]
    corpus = [json.dumps(dict(source='kiro', session='held-out', cwd='/private/project',
                              timestamp='2026-11-01', call_id=str(index), model_description=description,
                              result={'output': f'Output:\npayload\nExit Code: {code}', 'success': code == 0}))
              for index, (description, code) in enumerate((('same job', 0), (' SAME   job ', 2), ('different job', 0)))]
    fixture = window_sample(corpus, teaching, descriptions=True)
    assert 'same job' not in json.dumps(fixture).lower()
    assert fixture['cases'][0]['open'] == 'evidence'
    row = description_replay(fixture, teaching)['rows'][0]
    assert not row['bound']
    assert row['answer'] == {'open': 'evidence'}


def test_review_packet_skips_reasoning_and_leaves_visible_prose_unlabeled(tmp_path):
    session = '.kiro/sessions/sample/messages.jsonl'
    path = tmp_path / session
    path.parent.mkdir(parents=True)
    payloads = [
        {'type': 'tool_result', 'toolCallId': 'one'},
        {'type': 'assistant', 'operationType': 'Reasoning', 'content': 'Private reasoning about a failed call.'},
        {'type': 'assistant', 'operationType': 'Say', 'content': 'The build check failed.'},
    ]
    path.write_text('\n'.join(json.dumps({'payload': payload}) for payload in payloads))
    case = {'id': 'window', 'session': session, 'receipts': [{'result_line': 1, 'call_id': 'one'}]}
    fixture = {'cases': [case], 'coverage': {}}
    packet = review_packet(fixture, tmp_path)
    assert [(row['followup'], row['label']) for row in packet['candidates']] == [('The build check failed.', None)]
    case['receipts'][0]['call_id'] = 'wrong'
    packet = review_packet(fixture, tmp_path)
    assert not packet['candidates']
    assert packet['review_coverage']['invalid_result_boundary'] == 1


def test_later_followup_keeps_intervening_results_and_merges_overlapping_windows(tmp_path):
    session = '.kiro/sessions/sample/messages.jsonl'
    path = tmp_path / session
    path.parent.mkdir(parents=True)
    payloads = [
        {'type': 'tool_result', 'toolCallId': 'one'},
        {'type': 'turn_end'},
        {'type': 'tool_call', 'toolCallId': 'two'},
        {'type': 'tool_result', 'toolCallId': 'two', 'content': 'result two'},
        {'type': 'assistant', 'operationType': 'Say', 'content': 'The check passed.'},
    ]
    path.write_text('\n'.join(json.dumps({'payload': payload}) for payload in payloads))
    cases = [{'id': 'later', 'session': session, 'receipts': [{'result_line': 4, 'call_id': 'two'}]},
             {'id': 'earlier', 'session': session, 'receipts': [{'result_line': 1, 'call_id': 'one'}]}]
    packet = review_packet({'cases': cases, 'coverage': {}}, tmp_path, followup_lines=4)
    candidate, = packet['candidates']
    assert candidate['id'] == 'earlier-l5'
    assert candidate['window_id'] == 'earlier'
    assert candidate['overlapping_windows'] == ['later']
    assert candidate['intervening'][-1]['payload']['content'] == 'result two'
    assert candidate['label'] is None
