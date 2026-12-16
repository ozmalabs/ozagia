import json

import pytest

from ozagia.eval import restored_receipt
from ozagia.eval.restored_receipt import next_action


def test_next_action_varies_only_the_receipt_and_counterbalances(monkeypatch):
    prompts = []

    def call(method, url, **kwargs):
        body = kwargs['body']
        prompts.append(body)
        shown = '[ozagia]' in body['messages'][-1]['content']
        message = ({'content': 'Verified.'} if shown else
                   {'tool_calls': [{'function': {'name': 'read'}}]})
        return {'choices': [{'message': message, 'finish_reason': 'stop' if shown else 'tool_calls'}]}

    monkeypatch.setattr('ozagia.eval.restored_receipt.http_json', call)
    source = [{'role': 'user', 'content': 'Repair it'}, {'role': 'tool', 'content': 'Restored'}]
    rows = next_action(source, {'verified': True, 'cached': True}, base_url='http://example.invalid',
                       key=None, repeats=2)
    assert source[-1]['content'] == 'Restored'
    assert [row['finished'] for row in rows] == [False, True, True, False]
    assert [row['tools'] for row in rows] == [['read'], [], [], ['read']]
    assert all(body['messages'][0] == source[0] for body in prompts)
    assert prompts[0] == prompts[3]
    assert prompts[1] == prompts[2]


def test_clarification_option_preserves_search_evidence_in_both_arms(monkeypatch):
    prompts = []

    def call(method, url, **kwargs):
        prompts.append(kwargs['body']['messages'][-1]['content'])
        return {'choices': [{'message': {'content': 'Which planner?'}, 'finish_reason': 'stop'}]}

    monkeypatch.setattr(restored_receipt, 'http_json', call)
    original = 'Search result' + restored_receipt.INVENTORY_CLUE
    messages = [{'role': 'tool', 'content': original}]
    rows = next_action(messages, {}, base_url='http://example.invalid', key=None, repeats=2,
                       search_note='\n\nOne repeated search.', clarification_option=True)
    baseline = original + '\n\nOne repeated search.'
    treatment = baseline + restored_receipt.CLARIFICATION_OPTION
    assert prompts == [baseline, treatment, treatment, baseline]
    assert [row['arm'] for row in rows] == ['search-note', 'clarification-option', 'clarification-option', 'search-note']
    assert messages[-1]['content'] == original


def test_release_plan_history_withholds_only_passing_receipt(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    (run / 'agent').mkdir(parents=True)
    (run / 'workspace').mkdir()
    (run / 'initial-searches.json').write_text('[]')
    monkeypatch.setattr(restored_receipt, 'prepare_repair', lambda *args, **kwargs: None)
    monkeypatch.setattr(restored_receipt, 'transaction_edit', lambda *args: {'is_error': False})

    receipts = [
        dict(tree_sha256=str(step), verified=step == 2, checks={'test': status},
             exit_code=2 - step, checked_step=step, cached=False, seconds=0.1)
        for step, status in enumerate(('FAIL', 'ok'), 1)
    ]
    turns = [dict(step=step, verification_receipt=receipt, tools=[{
        'id': str(step), 'name': 'edit', 'input': {'path': 'SPEC.md'}, 'edit_receipt': {'applied': True},
        'output': 'Edited.' + restored_receipt.RECEIPT_PREFIX + json.dumps(receipt),
    }]) for step, receipt in enumerate(receipts, 1)]
    transcript = run / 'agent/transcript.jsonl'
    transcript.write_text('\n'.join(map(json.dumps, turns)))

    def verifier(*args):
        return lambda step, remaining: dict(receipts[step - 1], seconds=0.2)

    monkeypatch.setattr(restored_receipt, 'verification_feedback', verifier)
    case = restored_receipt.RELEASE_CASE
    messages, receipt = restored_receipt.history(run, case, limit=2, profile='release-plan')
    assert receipt == receipts[1]
    assert messages[3]['content'] == turns[0]['tools'][0]['output']
    assert messages[-1]['content'] == 'Edited.'

    search = dict(step=3, tools=[{'id': '3', 'name': 'glob', 'input': {'pattern': '*.py'}, 'output': 'planner.py'}])
    transcript.write_text('\n'.join(map(json.dumps, [*turns, search])))
    extended, same_receipt = restored_receipt.history(run, case, limit=2, profile='release-plan', through=3)
    assert same_receipt == receipt
    assert extended[-3]['content'] == turns[-1]['tools'][0]['output']
    assert extended[-1]['content'] == 'planner.py'

    turns[-1]['verification_receipt'] = dict(receipts[-1], tree_sha256='wrong')
    transcript.write_text('\n'.join(map(json.dumps, turns)))
    with pytest.raises(RuntimeError, match='tree_sha256'):
        restored_receipt.history(run, case, limit=2, profile='release-plan')
