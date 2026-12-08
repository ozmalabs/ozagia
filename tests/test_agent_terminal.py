"""Exercise the terminal with a headless backend, without a live provider."""
import json
import errno
import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import termios
import time
from hashlib import sha256
from pathlib import Path

from ozagia.harness import terminal
from ozagia.harness.coordinator import Assignment, Continuation, Coordinator, Plan, WorkerCancellation
from ozagia.harness.coordinator_admission import Admission, forecast_for_goal, recorded_duration, review_if_needed
from ozagia.core.project_registry import add_project
from ozagia.core.outcomes import OutcomeStore
from ozagia.harness.terminal_catalog import Catalog
from ozagia.harness.terminal_workspace import Workspace
from ozagia.integrations.outcomes.tracker import TrackerError, TrackerItem


def test_full_screen_terminal(tmp_path):
    backend = tmp_path / 'backend'
    backend.write_text(f'''#!{sys.executable}
import json, sys, time
text = sys.stdin.read()
if text.startswith('Plan the requested outcome'):
    assert '--agent' in sys.argv and sys.argv[-1].endswith('-plan')
    if 'Request:\\nstop me' in text:
        time.sleep(30)
    plan = {{'goal': 'Find the source', 'workers': [{{'title':'Inspect A','task':'Read A', 'steps':8}},
            {{'title':'Inspect B','task':'Read B'}}], 'follow_up':{{'title':'Cross-check','task':'Compare the reports'}}}}
    if 'Request:\\nfind source' in text:
        plan['workers'][0]['steps'] = 4
    else:
        plan['boundary'] = 'Requires external access.'
    print(json.dumps({{'type':'text','part':{{'text':json.dumps(plan)}}}}), flush=True)
elif text.startswith('Investigate and report findings'):
    assert '--agent' in sys.argv and not sys.argv[-1].endswith('-plan')
    print(json.dumps({{'type':'tool_use','part':{{'tool':'read','state':{{'title':'worker private trace'}}}}}}), flush=True)
    print(json.dumps({{'type':'text','sessionID':'ses_worker','part':{{'text':'Finding at fixture.py:1'}}}}), flush=True)
else:
    raise AssertionError('Ordinary requests must not bypass coordination')
''')
    backend.chmod(0o755)
    workspace = tmp_path / 'repo'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), '-c', 'user.name=Fixture', '-c',
                    'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture', '--allow-empty'], check=True)
    state = tmp_path / 'state'
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 27, 110, 0, 0))
    env = dict(os.environ, TERM='xterm-256color', OZAGIA_STATE_DIR=str(state),
               PYTHONPATH=str(Path(terminal.__file__).resolve().parents[2]))
    proc = subprocess.Popen([sys.executable, '-m', 'ozagia.harness.terminal', str(backend)],
                            cwd=workspace, stdin=slave, stdout=slave, stderr=slave, env=env)
    os.close(slave)
    output = bytearray()

    def until(text):
        deadline = time.monotonic() + 5
        while text not in output and time.monotonic() < deadline:
            if select.select([master], [], [], .1)[0]:
                try:
                    output.extend(os.read(master, 65536))
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
        assert text in output, bytes(output)[-1500:]

    try:
        until(b'What would you like to do?')
        assert b'\x1b[?1049h' in output
        os.write(master, b'/')
        until(b'Enter select')
        os.write(master, b'\x1b')
        os.write(master, b'\x1b[200~one\ntwo\x1b[201~')
        until(b'two')
        assert b'multiline received' not in output
        os.write(master, b'\r')
        until(b'Needs a scope decision')
        until(b'No workers started')
        os.write(master, b'stop me\r')
        until(b'stop me')
        os.write(master, b'\x1b')
        until(b'Request interrupted.')
        output.clear()
        os.write(master, b'find source\r')
        until(b'Continue now')
        assert b'TOOL REPORT' not in output
        assert b'worker private trace' not in output
        assert len(list(state.glob('outcomes/coordinator-workers/*.json'))) == 2
        os.write(master, b'\r')
        until(b'Continue: Cross-check')
        until(b'Cross-check \xc2\xb7 Reported')
        os.write(master, b'\x17')
        until(b'WORKER SESSIONS')
        until(b'Session: ses_worker')
        until(b'worker private trace')
        assert len(list(state.glob('outcomes/coordinator-workers/*.json'))) == 3
        journal = OutcomeStore(workspace, state_dir=state / 'outcomes').materialize()
        assert len(journal.intents) == 1
        assert len(journal.attempts) == 3
        assert all(attempt.outcome == 'succeeded' for attempt in journal.attempts.values())
        os.write(master, b'\x1b\t')
        until(b'Enter Open')
        os.write(master, b'n')
        until(b'New session attached')
        os.write(master, b'\x11')
        until(b'\x1b[?1049l')
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        os.close(master)


def test_project_catalog_uses_journal_guards(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    add_project(tmp_path, 'release', 'Release', tmp_path)
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent('Prepare release')['intent_id']
    store.link_project(intent, 'release')
    prerequisite = store.add_work(intent, 'Collect evidence')['work_id']
    store.add_work(intent, 'Review evidence', depends_on=[prerequisite])
    catalog = Catalog(Workspace(tmp_path))
    project, = catalog.projects()
    goal, = catalog.goals(project)
    first, second = (dict(row, intent_id=intent) for row in goal['current_revision_work'])
    assert second['blocked_by'] == [first['work_id']]
    assert catalog.priority(project, second, 'High') == 'High'
    assert catalog.priority(project, second) == 'High'
    import pytest
    from ozagia.core.outcomes import OutcomeError
    with pytest.raises(OutcomeError):
        catalog.start_manual(project, second)
    assert catalog.start_manual(project, first)['attempt_id']
    session_id = 'a' * 32
    lock = catalog.lock_session(session_id)
    assert lock is not None and catalog.session_active(session_id)
    lock.close()
    assert not catalog.session_active(session_id)


def test_continuation_consumes_once_and_respects_pause_and_revision():
    step = Assignment('Check', 'Read the source')
    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    assert timer.take(b'rev1', now=lambda: 9) is None
    assert timer.take(b'rev1', now=lambda: 10) == step
    assert timer.take(b'rev1', immediate=True) is None

    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    timer.pause()
    assert timer.take(b'rev1', now=lambda: 10) is None

    timer = Continuation.arm(step, b'rev1', now=lambda: 0)
    assert timer.take(b'rev2', immediate=True) is None
    assert timer.take(b'rev1', immediate=True) is None


def test_requested_deliverables_use_different_worker_permissions(tmp_path):
    coordinator = Coordinator('opencode', [], lambda *_: None, WorkerCancellation(), tmp_path)
    assignment = {'title': 'Work', 'task': 'Deliver the requested outcome', 'steps': 6}
    for kind, may_edit in [('estimate', False), ('implementation', True)]:
        plan = Plan.parse(json.dumps({'goal': 'Requested outcome', 'kind': kind, 'workers': [assignment]}))
        assert plan.steps == 6
        config = coordinator.environment('worker', plan.workers[0].steps, kind=kind)
        worker = json.loads(config['OPENCODE_CONFIG_CONTENT'])['agents']['worker']
        allowed = {rule['action'] for rule in worker['permissions'] if rule['effect'] == 'allow'}
        assert ('edit' in allowed) == may_edit
        assert not {'shell', 'external_directory', 'subagent'} & allowed


def test_coordinator_admission_respects_canonical_quota_and_gate(tmp_path):
    import pytest
    from ozagia.core.outcomes import OutcomeError
    from ozagia.core.outcomes.quota import admit_work

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work')
    intent, revision = goal['intent_id'], goal['revision_hash']
    bootstrap = store.add_work(intent, 'Existing reservation')['work_id']
    now = int(time.time() * 1000)
    window = {'window_id': 'steps', 'starts_at_ms': now - 1000, 'ends_at_ms': now + 60_000,
              'limit_units': 5, 'consumed_units': 0, 'uncertainty_units': 0, 'settled_units_included': 0,
              'observed_at_ms': now, 'source_ref': 'fixture', 'unit': 'worker-steps',
              'mode': 'hard', 'enforcement': 'local_admission'}
    admit_work(store, intent, bootstrap, 'existing', 1, unit='worker-steps',
               windows=[window], required_window_ids=['steps'])
    admission = Admission(store, intent, revision)
    with pytest.raises(OutcomeError, match='exceeds'):
        admission.start('worker', Assignment('Too large', 'Check', 5), 'investigation')
    check = Assignment('Check', 'Read the source', 4)
    attempt = admission.start('worker', check, 'investigation')
    admission.finish(attempt, check, 'Reported')
    with pytest.raises(OutcomeError, match='exceeds'):
        admission.start('worker', Assignment('No room', 'Check', 1), 'investigation')
    store.record_gate(intent, 'fixture-gate')
    with pytest.raises(OutcomeError, match='fixture-gate'):
        admission.check()


def test_recorded_estimate_uses_replayed_forecast(tmp_path):
    from ozagia.core.outcomes.forecast import record_forecast

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    submitted = store.submit_intent('Estimate this work')
    goal = submitted['intent_id']
    assert recorded_duration(forecast_for_goal(store, goal)) is None
    record_forecast(store, goal, forecast_id='baseline', revision_hash=submitted['revision_hash'], observations=[
        {'run_id': f'run-{n}', 'status': 'verified', 'elapsed_ms': n * 1000}
        for n in range(1, 6)
    ], deadline_ms=10_000)
    assert 'median 3s; n=5' in recorded_duration(forecast_for_goal(store, goal))


def test_independent_budget_review_replans_and_cannot_raise_cap(tmp_path):
    from types import SimpleNamespace

    from ozagia.core.outcomes.quota import admit_work

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work', criteria=['Keep the outcome'])
    intent, revision = goal['intent_id'], goal['revision_hash']
    work = store.add_work(intent, 'Existing reservation')['work_id']
    now = int(time.time() * 1000)
    window = {'window_id': 'steps', 'starts_at_ms': now - 1000, 'ends_at_ms': now + 60_000,
              'limit_units': 6, 'consumed_units': 0, 'uncertainty_units': 0, 'settled_units_included': 0,
              'observed_at_ms': now, 'source_ref': 'fixture', 'unit': 'worker-steps',
              'mode': 'hard', 'enforcement': 'local_admission'}
    admit_work(store, intent, work, 'existing', 1, unit='worker-steps', windows=[window],
               required_window_ids=['steps'])
    admission = Admission(store, intent, revision)
    plan = Plan('Work', (Assignment('Investigate', 'Read the source', 8),), None)
    seen = []

    def review(context):
        seen.append(context)
        return {'decision': 'replan', 'reason': 'Use a targeted read',
                'plan': {'goal': 'Work', 'kind': 'investigation',
                         'workers': [{'title': 'Read', 'task': 'Read the relevant file', 'steps': 3}]}}

    coordinator = SimpleNamespace(reviewer='independent-budget-reviewer', review_budget=review,
                                  cancellation=WorkerCancellation())
    assert review_if_needed(coordinator, admission, plan, lambda *_: None).steps == 3
    assert seen[0]['criteria'] == ['Keep the outcome']
    assert seen[0]['assessment']['remaining'] == 5
    coordinator.review_budget = lambda _: {'decision': 'approve', 'reason': 'Keep the original'}
    assert review_if_needed(coordinator, admission, plan, lambda *_: None) is None
    records = store.inspect(intent)['events']
    decisions = [row['payload']['data'] for row in records
                 if row['payload'].get('kind') == 'terminal.budget_review_decided']
    assert [row['decision'] for row in decisions] == ['replan', 'escalate']


def test_review_checks_observed_overrun_before_follow_up(tmp_path):
    from types import SimpleNamespace

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'outcomes')
    goal = store.submit_intent('Work')
    admission = Admission(store, goal['intent_id'], goal['revision_hash'])
    plan = Plan('Follow up', (Assignment('Read', 'Check result', 1),), None)
    called = []

    def review(context):
        called.append(context['actual_steps'])
        return {'decision': 'approve', 'reason': 'One step remains useful'}

    coordinator = SimpleNamespace(reviewer='reviewer', review_budget=review, cancellation=WorkerCancellation())
    assert review_if_needed(coordinator, admission, plan, lambda *_: None, observed=5, prior_upper=3) == plan
    assert called == [5]



def test_conversation_continues_until_new(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    backend = tmp_path / 'backend.py'
    backend.write_text('''import json, sys
prompt = sys.stdin.read()
assert '--auto' not in sys.argv
assert ('--session' in sys.argv) == (prompt == 'follow up')
print(json.dumps({'type': 'text', 'sessionID': 'ses_test', 'part': {'text': 'reply: ' + prompt}}))
''')
    backend.chmod(0o755)
    backend.write_text('#!' + sys.executable + '\n' + backend.read_text())
    inputs = iter(['first', 'follow up', '/new', 'another', '/quit'])
    monkeypatch.setattr('builtins.input', lambda _: next(inputs))
    assert terminal.main([str(backend)]) == 0
    output = capsys.readouterr().out
    assert all('reply: ' + text in output for text in ('first', 'follow up', 'another'))


def test_review_save_link_and_resume(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    add_project(tmp_path, 'release', 'Release', tmp_path)
    workspace = Workspace(tmp_path)
    workspace.request = 'What is holding up the release?'
    workspace.session = 'ses_release'
    answers = iter(['n', 'y', 'n', 'y', 'github', 'example/app#42',
                    'https://github.com/example/app/pull/42', 'rev1', 'y'])
    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    workspace.review_scope()
    workspace.save()
    assert not workspace.store.journal.exists()
    workspace.save()
    goal = workspace.intent
    assert goal is not None
    workspace.link('release')
    assert not workspace.store.inspect(goal)['project_links']
    workspace.link('release')
    workspace.add_reference('release')
    workspace.reset()
    workspace.command('/work', '')
    workspace.command('/open', goal)
    workspace.review_scope()
    assert workspace.session == 'ses_release'
    detail = workspace.store.inspect(goal)
    assert len(detail['revisions']) == 1
    assert detail['project_links'][0]['project_id'] == 'release'
    mapping = detail['backend_mappings'][0]
    assert mapping['backend_ref'] == 'example/app#42'
    assert mapping['backend_revision'] == 'rev1'
    assert mapping['sync_status'] == 'unknown'
    assert not mapping['capabilities']['write']
    assert 'Projects: release' in capsys.readouterr().out

    monkeypatch.setattr('builtins.input', lambda _: 'y')
    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item',
                        lambda *_: TrackerItem('42', 'Release fix', 'open', 'rev2'))
    mapping_id = mapping['mapping_id']
    workspace.refresh_reference(mapping_id)
    assert workspace.tracker_mapping(mapping_id)['sync_status'] == 'current'

    def offline(*_):
        raise TrackerError('Unavailable')

    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item', offline)
    workspace.refresh_reference(mapping_id)
    stale = workspace.tracker_mapping(mapping_id)
    assert stale['sync_status'] == 'stale'
    assert stale['backend_revision'] == 'rev2'

    evidence = workspace.store.record_evidence(goal, source='release-check')
    answers = iter([evidence['record_id'], 'The release fix is ready for review.', '.', 'y'])
    monkeypatch.setattr('builtins.input', lambda *_: next(answers))
    workspace.draft_update(mapping_id)
    draft, = (workspace.store.directory / 'tracker-drafts').glob('*.json')
    data = json.loads(draft.read_text())
    assert data['backend_revision'] == 'rev2'
    assert data['url'] == 'https://github.com/example/app/pull/42'
    assert data['status'] == 'draft'
    assert data['evidence_refs'] == [evidence['record_id']]
    monkeypatch.setattr('builtins.input', lambda _: 'y')
    monkeypatch.setattr('ozagia.harness.terminal_workspace.read_item',
                        lambda *_: TrackerItem('42', 'Release fix', 'closed', 'rev3'))
    workspace.refresh_reference(mapping_id)
    workspace.list_drafts()
    output = capsys.readouterr().out
    assert 'Destination or revision changed' in output
    assert 'Post status: no reported comments.' in output
    workspace.review_draft(draft.stem)
    output = capsys.readouterr().out
    assert 'Revision changed: rev2 → rev3' in output
    assert 'State changed: open → closed' in output
    assert evidence['record_id'] in output
    assert 'Post status: no reported comments.' in output

    # Older drafts did not store a provider.
    data.pop('provider')
    draft.write_text(json.dumps(data))

    comment = data['url'] + '#issuecomment-123'
    answers = iter([data['url'] + '?token=secret', comment, 'n', comment, 'y', comment, 'y'])
    monkeypatch.setattr('builtins.input', lambda *_: next(answers))
    workspace.record_post(draft.stem)
    workspace.record_post(draft.stem)
    assert len(workspace.store.inspect(goal)['evidence']) == 1
    workspace.record_post(draft.stem)
    workspace.record_post(draft.stem)
    reports = [row for row in workspace.store.inspect(goal)['evidence']
               if row['source'] == 'manual-tracker-post']
    assert len(reports) == 1
    receipt = reports[0]
    assert receipt['refs'] == [f'draft:{draft.stem}', f'mapping:{mapping_id}', comment]
    other_comment = data['url'] + '#issuecomment-456'
    answers = iter([other_comment, 'y'])
    workspace.record_post(draft.stem)
    capsys.readouterr()

    def assert_post_status(status):
        for command, argument in (('/drafts', ''), ('/review-draft', draft.stem)):
            workspace.command(command, argument)
            lines = [line for line in capsys.readouterr().out.splitlines()
                     if line.startswith('Operator-reported post:')]
            assert lines == [f'Operator-reported post: {comment} · {status}',
                             f'Operator-reported post: {other_comment} · not yet checked']

    assert_post_status('not yet checked')

    # A legacy matching check used a key based on the body and coverage alone.
    digest = sha256(data['text'].encode()).hexdigest()
    coverage = 'matched saved draft'
    workspace.store.record_evidence(
        goal, source='tracker-comment-check', method='read-only-tracker-api', coverage=coverage,
        artifact_digest=f'sha256:{digest}', refs=[*receipt['refs'][:-1], receipt['record_id'], comment],
        idempotency_key='terminal.check:' + sha256(
            f'{receipt["record_id"]}\0{digest}\0{coverage}'.encode()).hexdigest())
    assert_post_status('latest check: matched saved draft')

    monkeypatch.setattr('builtins.input', lambda _: '1')
    for body, coverage in (('Different public text', 'differs from saved draft'),
                           (data['text'], 'matched saved draft'),
                           ('Different public text', 'differs from saved draft')):
        monkeypatch.setattr('ozagia.harness.terminal_workspace.read_comment', lambda *_: body)
        workspace.verify_post(draft.stem)
        workspace.verify_post(draft.stem)
        capsys.readouterr()
        assert_post_status('latest check: ' + coverage)
    checks = [row for row in workspace.store.inspect(goal)['evidence']
              if row['source'] == 'tracker-comment-check']
    assert [row['coverage'] for row in checks] == [
        'matched saved draft', 'differs from saved draft', 'matched saved draft', 'differs from saved draft']
