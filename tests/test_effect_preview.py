from dataclasses import replace
from hashlib import sha256
import json
import subprocess

import pytest

from ozagia.core.outcomes import EffectAdapter, EffectRequest, EffectUncertainError, OutcomeStore
from ozagia.integrations.ozma.effect_preview import preview


@pytest.fixture
def edit(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    subprocess.run(['git','init','--template=','-q'],cwd=root,check=True)
    file = root / 'example.py'
    file.write_bytes(b'\xef\xbb\xbfvalue = 1\n')
    store = OutcomeStore(root)
    intent = store.submit_intent('Change one assignment', criteria=['value is two'], context_refs=['workspace:local'],
                                 project_ref='project:local', interpretation='one file change')['intent_id']
    work = store.add_work(intent, 'Change value')
    attempt = store.start_attempt(intent, work['work_id'])
    return store, file, EffectRequest(intent, attempt['attempt_id'], file.name,
                                     sha256(file.read_bytes()).hexdigest(), 'value = 2\n')


def test_preview_matches_transaction_and_reopens_without_appending(edit):
    store, file, request = edit
    before = store.journal.read_bytes(), file.read_bytes()
    plan = preview(store, request, lambda: None)
    assert not plan['blockers'] and not plan['write_authorized'] and 'value =' not in json.dumps(plan)
    assert before == (store.journal.read_bytes(), file.read_bytes())
    result = EffectAdapter(store).apply(request)
    assert result.new_hash == plan['proposed_hash'] and result.action_digest == plan['action_digest']
    assert result.effect_key == plan['effect_key'] and file.read_bytes().startswith(b'\xef\xbb\xbf')
    after = store.journal.read_bytes()
    recorded = preview(OutcomeStore(store.root), request, lambda: None)
    assert recorded['status'] == 'recorded' and recorded['receipt'] == result.effect_ref
    other = replace(request, effect_key=result.effect_key, new_text='value = 3\n')
    assert preview(store, other, lambda: None)['status'] == 'conflict'
    file.write_text('value = 4\n')
    assert preview(store, request, lambda: None)['status'] == 'drift'
    assert store.journal.read_bytes() == after


def test_uncertain_requires_explicit_reconciliation(edit):
    store, file, request = edit
    def lost(_):
        raise EffectUncertainError('lost response')
    with pytest.raises(EffectUncertainError):
        EffectAdapter(store).apply(request, before_write=lost)
    initial = store.journal.read_bytes(), file.read_bytes()
    report = preview(OutcomeStore(store.root), request, lambda: None)
    assert report['status'] == 'reconcile' and report['blockers'] == ['reconcile']
    assert initial == (store.journal.read_bytes(), file.read_bytes())
    result = EffectAdapter(store).reconcile(request.intent_id, request.attempt_id, report['effect_key'], 'failed')
    final = preview(store, request, lambda: None)
    assert final['receipt'] == result.effect_ref and final['status'] == 'terminal_failure'
    assert file.read_bytes() == initial[1]


def test_revocation_remains_visible_on_preview(edit):
    from ozagia.core.outcomes import revoke_pilot
    store, file, request = edit
    revoke_pilot(store, request.intent_id, targets=[file.name])
    after = store.journal.read_bytes()
    assert preview(store, request, lambda: None)['blockers'] == ['revoked']
    assert store.journal.read_bytes() == after


@pytest.mark.parametrize('fault', ['stop', 'policy', 'change', 'torn', 'lease', 'base', 'link'])
def test_preview_refuses_unstable_or_unavailable_inputs(edit, fault):
    store, file, request = edit
    if fault == 'stop':
        (store.root/'STOP').touch()
    if fault == 'torn':
        with store.journal.open('ab') as f:
            f.write(b'{')
    if fault == 'link':
        file.rename(store.root/'original.py')
        file.symlink_to(store.root/'original.py')
    if fault == 'lease':
        request = replace(request, lease_generation=999)
    if fault == 'base':
        file.write_text('value = 9\n')
    count = 0
    def check():
        nonlocal count
        count += 1
        if fault == 'policy':
            raise PermissionError()
        if fault == 'change' and count == 4:
            file.write_text('value = 5\n')
    before = store.journal.read_bytes()
    if fault in ('base','lease'):
        assert 'stale_'+fault in preview(store,request,check)['blockers']
    else:
        with pytest.raises(PermissionError):
            preview(store,request,check)
    assert before == store.journal.read_bytes()
