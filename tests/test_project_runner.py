import subprocess
import time

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.harness.project_runner import ACTOR, UNIT, ProjectRunner, candidate, main


def fixture(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    source = root / 'source.py'
    source.write_text('original\n')
    subprocess.run(['git', 'add', 'source.py'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=root, check=True)
    store = OutcomeStore(root, state_dir=tmp_path / 'state', actor=ACTOR)
    intent = store.submit_intent('Qualify local updates')['intent_id']
    revision = store.inspect(intent)['intent']['revision_hash']
    first = store.add_work(intent, 'Update first')['work_id']
    second = store.add_work(intent, 'Update second', depends_on=[first])['work_id']
    milestone = store.add_work(intent, 'Both verified', kind='milestone', depends_on=[first, second])['work_id']
    now = time.time_ns() // 1_000_000
    policy = {'revision': revision, 'baseline': candidate(root), 'policy_id': 'test-policy',
              'milestone': milestone, 'max_attempts': 2, 'verify_sha256': 'test-verifier',
              'tasks': {key: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 1}
                        for key in (first, second)},
              'window': {'window_id': 'runner-test', 'starts_at_ms': now - 1000,
                         'ends_at_ms': now + 60000, 'limit_units': 20, 'consumed_units': 0,
                         'uncertainty_units': 0, 'settled_units_included': 0,
                         'source_ref': 'operator', 'unit': UNIT, 'mode': 'hard', 'enforcement': 'local_admission'}}
    store.append_event(intent, 'project.runner.authorization', {'policy': 'test-policy'})
    return store, intent, policy, first, second, milestone, source


def test_runner_advances_native_frontier_and_pins_receipts(tmp_path):
    store, intent, policy, first, second, milestone, source = fixture(tmp_path)
    executed = []

    def execute(row, _config, _paused):
        executed.append(row['work_id'])
        source.write_text(row['title'] + '\n')

    def verify(row, _config):
        return (0 if source.read_text() == row['title'] + '\n' else 1), 'independent test output'

    runner = ProjectRunner(store, intent, policy, execute, verify)
    assert runner.tick() == 'advanced'
    assert runner.tick() == 'advanced'
    assert runner.tick() == 'complete'
    assert executed == [first, second]
    detail = store.inspect(intent)
    assert {r['work_id']: r['state'] for r in detail['work']} == dict.fromkeys([first, second, milestone], 'completed')
    assert len(detail['evidence']) == 2
    assert len(store.materialize().quota_settlements) == 3
    reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    replayed = reopened_store.inspect(intent)
    assert replayed['cursor'] == store.inspect(intent)['cursor']
    assert {row['work_id']: row['state'] for row in replayed['work']} == dict.fromkeys(
        [first, second, milestone], 'completed')
    restarted = ProjectRunner(reopened_store, intent, policy,
                              lambda *_: pytest.fail('must not replay'), verify)
    assert restarted.tick() == 'complete'


def test_unapproved_policy_and_out_of_scope_edit_cannot_progress(tmp_path):
    store, intent, policy, first, second, _, source = fixture(tmp_path)
    policy['policy_id'] = 'unapproved'
    runner = ProjectRunner(store, intent, policy, lambda *_: pytest.fail('not admitted'),
                           lambda *_: pytest.fail('not admitted'))
    with pytest.raises(ValueError, match='not been approved'):
        runner.tick()
    assert not store.inspect(intent)['attempts']
    policy['policy_id'] = 'test-policy'
    policy['tasks'][first]['paths'] = ['other.py']
    runner.execute = lambda *_: source.write_text('outside policy\n')
    assert runner.tick() == 'advanced'
    assert runner.tick().startswith('blocked:')
    attempt, = store.inspect(intent)['attempts']
    assert attempt['outcome'] == 'failed' and 'allowlist' in attempt['detail']
    assert second not in {r['work_id'] for r in store.ready_work(intent)['items']}


def test_failed_verification_blocks_dependency_and_preserves_candidate(tmp_path):
    store, intent, policy, first, second, _, source = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, lambda *_: source.write_text('unverified\n'),
                           lambda *_: (1, 'failed assertion'))
    assert runner.tick() == 'advanced'
    assert runner.tick().startswith('blocked:')
    assert source.read_text() == 'unverified\n'
    detail = store.inspect(intent)
    assert {r['work_id']: r['state'] for r in detail['work']}[first] == 'failed'
    assert not any(r['work_id'] == second for r in detail['attempts'])
    assert detail['attempts'][0]['evidence_refs']
    assert 'failed assertion' in runner.prior_verification(first)
    artifact, = runner.artifacts.glob('*.log')
    artifact.write_text('changed')
    assert runner.prior_verification(first) == ''


def test_verifier_mutation_is_not_accepted_as_verified_candidate(tmp_path):
    store, intent, policy, first, _, _, source = fixture(tmp_path)

    def verify(_row, _config):
        source.write_text('verifier mutation\n')
        return 0, 'verifier reported success after changing the candidate'

    runner = ProjectRunner(store, intent, policy,
                           lambda *_: source.write_text('worker candidate\n'), verify)
    assert runner.tick() == 'advanced'
    attempt, = store.inspect(intent)['attempts']
    assert attempt['work_id'] == first and attempt['outcome'] == 'failed'
    assert 'Candidate changed during independent verification.' in attempt['detail']
    assert source.read_text() == 'verifier mutation\n'
    assert not attempt['evidence_refs']
    assert runner.tick() == 'blocked: workspace differs from last verified candidate'


def test_no_change_reports_no_change_and_never_launches_verification(tmp_path):
    store, intent, policy, first, _, _, _ = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, lambda *_: None,
                           lambda *_: pytest.fail('unchanged checkout must not be verified'))
    assert runner.tick() == 'advanced'
    attempt, = store.inspect(intent)['attempts']
    assert attempt['work_id'] == first and attempt['outcome'] == 'failed'
    assert attempt['detail'] == 'Worker produced no new changes relative to the prepared checkout.'
    assert not attempt['evidence_refs']


def test_runner_reconciles_abandoned_lease_without_replaying_and_obeys_pause(tmp_path):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, lambda *_: None, lambda *_: (0, 'unused'))
    abandoned, reservation = runner.claim(first, 3)
    source.write_text('partial\n')
    runner.control('pause')
    assert runner.tick() == 'paused'
    runner.control('resume')
    assert runner.tick().startswith('blocked:')
    detail = store.inspect(intent)
    assert len(detail['attempts']) == 1 and detail['attempts'][0]['attempt_id'] == abandoned['attempt_id']
    assert detail['attempts'][0]['outcome'] == 'failed'
    assert reservation in store.materialize().quota_settlements
    assert source.read_text() == 'partial\n'


def test_pause_stops_worker_calls_and_reconciles_interrupted_work_without_replay(tmp_path):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    calls = []

    def execute(row, _config, _paused):
        calls.append(('execute', row['work_id']))
        source.write_text(row['title'] + '\n')

    def verify(row, _config):
        calls.append(('verify', row['work_id']))
        return 0, 'verified'

    runner = ProjectRunner(store, intent, policy, execute, verify)
    guard = runner.pack_worker_guard()
    guard()
    operator = ProjectRunner(OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR),
                             intent, policy, None, None)
    operator.control('pause')
    with pytest.raises(ValueError, match='Paused'):
        runner.pack_worker_guard()
    with pytest.raises(ValueError, match='interrupted'):
        guard()
    assert runner.tick() == 'paused'
    assert runner.tick() == 'paused'
    assert calls == []
    assert not store.inspect(intent)['attempts']
    runner.control('resume')

    with pytest.raises(ValueError, match='interrupted'):
        guard()
    runner.pack_worker_guard()()
    abandoned, reservation = runner.claim(first, 3)
    source.write_text('partial\n')
    runner.control('pause')
    assert runner.tick() == 'paused'
    assert calls == []
    runner.control('resume')
    assert runner.tick().startswith('blocked:')
    assert calls == []
    detail = store.inspect(intent)
    assert len(detail['attempts']) == 1
    assert detail['attempts'][0]['attempt_id'] == abandoned['attempt_id']
    assert detail['attempts'][0]['outcome'] == 'failed'
    assert reservation in store.materialize().quota_settlements
    assert source.read_text() == 'partial\n'


def test_retry_keys_are_generation_scoped_and_do_not_unpause(tmp_path):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    policy['max_attempts'] = 3
    runner = ProjectRunner(store, intent, policy, lambda *_: source.write_text('unverified\n'),
                           lambda *_: (1, 'failure'))
    for _ in range(2):
        assert runner.tick() == 'advanced'
        runner.control('pause')
        with pytest.raises(ValueError, match='last verified candidate'):
            runner.retry(first)
        source.write_text('original\n')
        runner.retry(first, 'Preserve explicit null versus absence')
        assert runner.tick() == 'paused'
        assert runner.approval_note(first) == 'Preserve explicit null versus absence'
        runner.control('resume')
    assert runner.tick() == 'advanced'
    source.write_text('original\n')
    with pytest.raises(ValueError, match='attempt limit'):
        runner.retry(first)
    assert [a['lease_generation'] for a in store.inspect(intent)['attempts']] == [1, 2, 3]



def test_overlapping_task_paths_require_dependency_order():
    from ozagia.harness.project_runner import validate_conflicting_task_paths

    tasks = {
        'writer-a': {'paths': ['src/lib.rs']},
        'writer-b': {'paths': ['src/lib.rs/module']},
    }
    work = [
        {'work_id': 'writer-a', 'depends_on': []},
        {'work_id': 'writer-b', 'depends_on': []},
    ]
    with pytest.raises(ValueError, match='one-way dependency ordering'):
        validate_conflicting_task_paths(tasks, work)

    work[1]['depends_on'] = ['writer-a']
    validate_conflicting_task_paths(tasks, work)

    work[0]['depends_on'] = ['writer-b']
    with pytest.raises(ValueError, match='one-way dependency ordering'):
        validate_conflicting_task_paths(tasks, work)


def test_overlapping_task_paths_accept_transitive_dependency_order():
    from ozagia.harness.project_runner import validate_conflicting_task_paths

    tasks = {
        'writer-a': {'paths': ['src/lib.rs']},
        'writer-b': {'paths': ['src/lib.rs/module']},
    }
    work = [
        {'work_id': 'writer-a', 'depends_on': []},
        {'work_id': 'bridge', 'depends_on': ['writer-a']},
        {'work_id': 'writer-b', 'depends_on': ['bridge']},
    ]
    validate_conflicting_task_paths(tasks, work)


def test_policy_refuses_identical_worker_and_verifier_bytes(tmp_path):
    from ozagia.harness.project_runner import validate_distinct_worker_verifier
    import hashlib

    root = tmp_path / 'checkout'
    root.mkdir()
    worker = tmp_path / 'worker'
    verifier = tmp_path / 'verifier'
    worker.write_bytes(b'one executable used for both roles')
    verifier.write_bytes(b'one executable used for both roles')
    worker.chmod(0o700)
    verifier.chmod(0o700)
    policy = {
        'worker': str(worker),
        'worker_sha256': hashlib.sha256(worker.read_bytes()).hexdigest(),
        'verify': str(verifier),
        'verify_sha256': hashlib.sha256(verifier.read_bytes()).hexdigest(),
    }

    with pytest.raises(ValueError, match='must be different approved executables'):
        validate_distinct_worker_verifier(policy, root)

    verifier.write_bytes(b'different verifier executable')
    policy['verify_sha256'] = hashlib.sha256(verifier.read_bytes()).hexdigest()
    validate_distinct_worker_verifier(policy, root)


def test_approve_rejects_same_worker_verifier_before_journal_authorization(tmp_path, monkeypatch):
    import hashlib
    import json
    import ozagia.harness.project_runner as module

    root = tmp_path / 'checkout'
    root.mkdir()
    worker, verifier = tmp_path / 'worker', tmp_path / 'verifier'
    worker.write_bytes(b'worker bytes')
    verifier.write_bytes(b'worker bytes')
    worker.chmod(0o700)
    verifier.chmod(0o700)
    baseline = {'head': 'fixture-head', 'patch': hashlib.sha256(b'').hexdigest()}
    task_id, sibling_id, milestone_id = 'task-1', 'task-2', 'milestone-1'
    sibling_dependencies = [task_id]
    policy = {
        'root': str(root), 'revision': 'fixture-revision', 'intent': 'intent-1',
        'baseline': baseline, 'worker': str(worker),
        'worker_sha256': hashlib.sha256(worker.read_bytes()).hexdigest(),
        'verify': str(verifier), 'verify_sha256': hashlib.sha256(verifier.read_bytes()).hexdigest(),
        'milestone': milestone_id, 'max_attempts': 1,
        'tasks': {
            task_id: {'paths': ['source.py'], 'edit_seconds': 1, 'verify_seconds': 1},
            sibling_id: {'paths': ['source.py'], 'edit_seconds': 1, 'verify_seconds': 1},
        },
    }
    policy_path = tmp_path / 'policy.json'
    policy_path.write_text(json.dumps(policy), encoding='utf-8')
    policy_path.chmod(0o600)

    class Store:
        directory = tmp_path / 'state'
        events = []

        def __init__(self, *_args, **_kwargs):
            self.directory = type(self).directory

        def inspect(self, _intent):
            rows = [
                {'work_id': task_id, 'kind': 'task', 'project_ref': 'project-1',
                 'details': {'milestone_id': milestone_id}, 'depends_on': []},
                {'work_id': sibling_id, 'kind': 'task', 'project_ref': 'project-1',
                 'details': {'milestone_id': milestone_id}, 'depends_on': sibling_dependencies},
                {'work_id': milestone_id, 'kind': 'milestone', 'project_ref': 'project-1',
                 'depends_on': [task_id, sibling_id]},
            ]
            for row in rows:
                row.update(title=row['work_id'], revision_hash=policy['revision'])
                row.setdefault('details', {})
            return {'work': rows, 'attempts': [], 'intent': {'revision_hash': policy['revision'],
                                                           'requested_outcome': 'fixture'}}

        def append_event(self, *_args, **_kwargs):
            self.events.append(_args)

    monkeypatch.setattr(module, 'OutcomeStore', Store)
    monkeypatch.setattr(module, 'candidate', lambda _root: baseline)
    monkeypatch.chdir(tmp_path)
    Store.events.clear()

    with pytest.raises(ValueError, match='must be different approved executables'):
        module.main(['approve', '--root', str(root), '--policy', str(policy_path)])
    assert Store.events == []

    verifier.write_bytes(b'different verifier bytes')
    policy['verify_sha256'] = hashlib.sha256(verifier.read_bytes()).hexdigest()
    policy_path.write_text(json.dumps(policy), encoding='utf-8')
    policy_path.chmod(0o600)
    sibling_dependencies.clear()
    with pytest.raises(ValueError, match='one-way dependency ordering'):
        module.main(['approve', '--root', str(root), '--policy', str(policy_path)])
    assert Store.events == []

    sibling_dependencies.append(task_id)
    assert module.main(['approve', '--root', str(root), '--policy', str(policy_path)]) == 0
    assert Store.events and Store.events[-1][1] == 'project.runner.authorization'


def test_worker_telemetry_reads_only_summary_fields(tmp_path):
    import json
    from ozagia.harness.project_runner import worker_telemetry

    directory = tmp_path / 'workers'
    directory.mkdir()
    (directory / 'worker-1.json').write_text(json.dumps({
        'model': 'fixture/model', 'model_turns': 2, 'tokens_in': 20,
        'tokens_out': 4, 'input_usage_observations': 1,
        'output_usage_observations': 1, 'calls': 1, 'failed_calls': 0,
        'failed_turns': 0, 'tools_by_name': {'edit': 1}, 'elapsed_ms': 7,
        'transcript': ['must not persist'], 'detail': 'must not persist',
        'cost_usd': 10.0,
    }), encoding='utf-8')

    assert worker_telemetry(directory, 'worker-1', 'done') == {
        'worker_id': 'worker-1', 'status': 'done', 'model': 'fixture/model',
        'model_turns': 2, 'tokens_in': 20, 'tokens_out': 4,
        'input_usage_observations': 1, 'output_usage_observations': 1,
        'calls': 1, 'failed_calls': 0, 'failed_turns': 0,
        'tools_by_name': {'edit': 1}, 'elapsed_ms': 7,
    }
    assert worker_telemetry(directory, 'missing-worker', 'done') is None

    (directory / 'large-worker.json').write_bytes(b' ' * 65_537)
    assert worker_telemetry(directory, 'large-worker', 'done') is None

    (directory / 'invalid-utf8-worker.json').write_bytes(b'\xff')
    assert worker_telemetry(directory, 'invalid-utf8-worker', 'done') is None

@pytest.mark.parametrize(('flags', 'live_env'), [([], '1'), (['--live'], '0')])
def test_live_run_requires_both_switches(tmp_path, monkeypatch, flags, live_env):
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', live_env)
    with pytest.raises(SystemExit) as error:
        main(['run', '--root', str(tmp_path), '--policy', str(tmp_path / 'absent'), *flags])
    assert error.value.code == 2


def test_plan_pack_batch_returns_only_ready_approved_first(tmp_path):
    from ozagia.harness.project_runner import plan_pack_batch

    store, intent, policy, first, second, _, _ = fixture(tmp_path)
    cursor_before = store.inspect(intent)['cursor']
    result = plan_pack_batch(
        store, intent, revision=policy['revision'], generation='a' * 64,
        tasks={first: 'source.py', second: 'source.py'})
    assert result == {
        'intent_id': intent,
        'revision_hash': policy['revision'],
        'generation': 'a' * 64,
        'items': [{'work_id': first, 'path': 'source.py'}],
        'authority': 'none',
    }
    assert second not in {item['work_id'] for item in result['items']}
    assert store.inspect(intent)['cursor'] == cursor_before
    assert plan_pack_batch(
        store, intent, revision=policy['revision'], generation='a' * 64,
        tasks={first: 'source.py', second: 'source.py'}, slots=6) == result


def test_plan_pack_batch_unapproved_first_is_absent(tmp_path):
    from ozagia.harness.project_runner import plan_pack_batch

    store, intent, policy, first, second, _, _ = fixture(tmp_path)
    options = dict(revision=policy['revision'], generation='a' * 64)
    assert not plan_pack_batch(store, intent, tasks={second: 'next.py'}, **options)['items']
    third = store.add_work(intent, 'Independent task')['work_id']
    tasks = {first: 'source.py', third: 'other.py'}
    both = plan_pack_batch(store, intent, tasks=tasks, **options)['items']
    assert {item['work_id'] for item in both} == set(tasks)
    assert plan_pack_batch(store, intent, tasks=tasks, slots=1, **options)['items'] == both[:1]
    shared = dict.fromkeys(tasks, 'source.py')
    assert len(plan_pack_batch(store, intent, tasks=shared, **options)['items']) == 1


@pytest.mark.parametrize('override', [
    {'slots': True}, {'slots': 0}, {'slots': 7}, {'revision': 'stale'},
    {'generation': 'a' * 63}, {'generation': 'A' * 64}, {'generation': 'g' * 64},
    {'tasks': {'other': '../source.py'}}, {'tasks': {'other': 'a/../../source.py'}},
])
def test_plan_pack_batch_invalid_inputs(tmp_path, override):
    from ozagia.harness.project_runner import plan_pack_batch

    store, intent, policy, first, *_ = fixture(tmp_path)
    options = dict(revision=policy['revision'], generation='a' * 64, tasks={first: 'source.py'})
    with pytest.raises(ValueError):
        plan_pack_batch(store, intent, **(options | override))


def test_preflight_pack_batch_preview_is_read_only_and_validates_pack(tmp_path):
    from ozagia.harness.project_runner import preflight_pack_batch
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    store, intent, policy, first, _, _, source = fixture(tmp_path)
    third = store.add_work(intent, 'Independent task')['work_id']
    cursor_before = store.inspect(intent)['cursor']
    repo = source.parent
    (repo / 'other.py').write_text('second\n')
    bridge.git(repo, 'add', 'other.py')
    bridge.git(repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
               'commit', '-qm', 'second resource')
    target = tmp_path / 'source.ozma'
    info = bridge.snapshot(repo, target)
    tasks = {first: 'source.py', third: 'other.py'}
    with bridge.Package.open(target) as pack:
        revisions = {path: pack.resolve('file:' + path).revision for path in tasks.values()}
        options = dict(revision=policy['revision'], generation=info['head'], tasks=tasks,
                       approved=dict(tasks), revisions=revisions, commit=info['commit'], tree=info['tree'])
        result = preflight_pack_batch(store, intent, pack, **options)
        assert result['authority'] == 'none'
        assert {item['work_id']: item['path'] for item in result['items']} == tasks
        last = result['items'][-1]['path']
        for override in ({'revisions': revisions | {last: '0' * 64}},
                         {'approved': {first: 'source.py'}}, {'commit': '9' * 40},
                         {'tree': '9' * 40}, {'generation': 'a' * 64}):
            with pytest.raises(ValueError):
                preflight_pack_batch(store, intent, pack, **(options | override))
        assert store.inspect(intent)['cursor'] == cursor_before
        assert not store.inspect(intent)['attempts']
        store.start_attempt(intent, first, revision_hash=policy['revision'])
        with pytest.raises(ValueError):
            preflight_pack_batch(store, intent, pack, **options)
        assert len(store.inspect(intent)['attempts']) == 1


def test_verify_pack_receipt_accepts_exact_receipt_and_rejects_mutations(tmp_path):
    import hashlib
    import json
    from ozagia.harness.project_runner import verify_pack_receipt

    store, intent, policy, first, second, _, _ = fixture(tmp_path)
    generation = 'a' * 64
    tree = 'b' * 40
    report = b'passed'
    aid = store.start_attempt(intent, first, worker_ref='worker', baseline_ref=generation,
                              revision_hash=policy['revision'])['attempt_id']
    receipt = {
        'intent_id': intent,
        'revision_hash': policy['revision'],
        'attempt_id': aid,
        'work_id': first,
        'generation': generation,
        'tree': tree,
        'verifier': 'ci',
        'report_sha256': hashlib.sha256(report).hexdigest(),
        'exit_code': 0,
    }
    cursor_before = store.inspect(intent)['cursor']
    returned = verify_pack_receipt(store, intent, receipt, attempt_id=aid, work_id=first,
                                  generation=generation, tree=tree, report=report, verifier='ci')
    assert returned == hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert store.inspect(intent)['cursor'] == cursor_before

    def attempt(receipt_mutation=None, **kwargs):
        mutated = dict(receipt)
        if receipt_mutation:
            mutated.update(receipt_mutation)
        args = dict(attempt_id=aid, work_id=first, generation=generation, tree=tree,
                    report=report, verifier='ci')
        args.update(kwargs)
        return verify_pack_receipt(store, intent, mutated, **args)

    with pytest.raises(ValueError):
        attempt({'work_id': second})
    with pytest.raises(ValueError):
        attempt({'attempt_id': 'changed-attempt'})
    with pytest.raises(ValueError):
        attempt({'generation': 'c' * 64})
    with pytest.raises(ValueError):
        attempt({'tree': 'c' * 40})
    with pytest.raises(ValueError):
        attempt(report=b'changed')
    with pytest.raises(ValueError):
        attempt({'verifier': 'worker'}, verifier='worker')
    with pytest.raises(ValueError):
        attempt({'exit_code': False})
    with pytest.raises(ValueError):
        attempt({'exit_code': 1})
    with pytest.raises(ValueError):
        attempt({'extra': 'unexpected'})
    assert store.inspect(intent)['cursor'] == cursor_before

    store.record_evidence(intent, source='ci', artifact_digest=receipt['report_sha256'],
                          method='shared-test-log', refs=[aid, first])
    assert attempt() == returned
    store.record_evidence(intent, source='ci', artifact_digest=returned,
                          method='independent-test-exit', refs=[aid, first])
    with pytest.raises(ValueError):
        verify_pack_receipt(store, intent, receipt, attempt_id=aid, work_id=first,
                            generation=generation, tree=tree, report=report, verifier='ci')


def test_pack_restart_status_clear_reconcile_and_paused(tmp_path):
    store, intent, policy, first, _, _, _ = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, None, None)
    cursor_before = store.inspect(intent)['cursor']
    assert runner.pack_restart_status(remaining=1) == {
        'status': 'clear', 'outstanding': (), 'with_evidence': (), 'authority': 'none'}
    assert runner.pack_restart_status(remaining=0)['status'] == 'exhausted'
    for remaining in (None, False, True, -1, 1.0):
        assert runner.pack_restart_status(remaining=remaining)['status'] == 'unknown'
    stale_runner = ProjectRunner(store, intent, dict(policy, revision='stale'), None, None)
    assert stale_runner.pack_restart_status(remaining=1)['status'] == 'stale'
    assert store.inspect(intent)['cursor'] == cursor_before
    assert not store.inspect(intent)['attempts']

    aid = store.start_attempt(intent, first, worker_ref='worker',
                              revision_hash=policy['revision'])['attempt_id']
    reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    restarted = ProjectRunner(reopened_store, intent, policy, None, None)
    cursor_after_start = reopened_store.inspect(intent)['cursor']
    assert restarted.pack_restart_status(remaining=1) == {
        'status': 'reconcile', 'outstanding': (aid,), 'with_evidence': (), 'authority': 'none'}
    assert reopened_store.inspect(intent)['cursor'] == cursor_after_start

    reopened_store.record_evidence(intent, source='ci', artifact_digest='a' * 64,
                                   method='independent-test-exit', refs=[aid, first])
    assert restarted.pack_restart_status(remaining=1) == {
        'status': 'reconcile', 'outstanding': (aid,), 'with_evidence': (aid,), 'authority': 'none'}

    restarted.control('pause')
    reopened_again = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    paused_runner = ProjectRunner(reopened_again, intent, policy, None, None)
    assert paused_runner.pack_restart_status(remaining=0) == {
        'status': 'paused', 'outstanding': (aid,), 'with_evidence': (aid,), 'authority': 'none'}
    paused_runner.control('resume')
    assert paused_runner.pack_restart_status(remaining=1) == {
        'status': 'reconcile', 'outstanding': (aid,), 'with_evidence': (aid,), 'authority': 'none'}
    cursor_before_status = reopened_again.inspect(intent)['cursor']
    paused_runner.pack_restart_status(remaining=1)
    paused_runner.pack_restart_status(remaining=0)
    assert reopened_again.inspect(intent)['cursor'] == cursor_before_status
    assert len(reopened_again.inspect(intent)['attempts']) == 1

    other = store.add_work(intent, 'Independent queued task')['work_id']
    queued = store.queue_attempt(intent, other, worker_ref='second')['attempt_id']
    status = paused_runner.pack_restart_status(remaining=1)
    assert status['status'] == 'reconcile'
    assert set(status['outstanding']) == {aid, queued}
    assert status['with_evidence'] == (aid,)


def test_reconcile_pack_publication_verified_and_unverified_states(tmp_path):
    from ozagia.harness.project_runner import reconcile_pack_publication

    store, _, _, _, _, _, source = fixture(tmp_path)
    root = store.root

    def run_git(*args):
        return subprocess.run(['git', *args], cwd=root, check=True, text=True,
                              capture_output=True).stdout.strip()

    prior_head = run_git('rev-parse', 'HEAD')
    source.write_text('published\n')
    run_git('add', 'source.py')
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-q', '-m',
                    'publish\n\nOzmaPack-Generation: ' + 'a' * 64],
                   cwd=root, check=True)
    sha = run_git('rev-parse', 'HEAD')
    tree_sha = run_git('rev-parse', sha + '^{tree}')
    generation = 'a' * 64

    def reconcile(**overrides):
        kwargs = {'base': prior_head, 'tree': tree_sha, 'generation': generation,
                  'commit': sha, 'remote_head': sha,
                  'ci': {'headSha': sha, 'status': 'completed', 'conclusion': 'success'}}
        kwargs.update(overrides)
        return reconcile_pack_publication(store.root, **kwargs)

    assert reconcile() == {'status': 'verified', 'authority': 'none'}
    assert reconcile(remote_head=None)['status'] == 'unknown'
    assert reconcile(remote_head=prior_head)['status'] == 'diverged'
    assert reconcile(ci=None)['status'] == 'pending'
    assert reconcile(ci={'headSha': sha, 'status': 'in_progress', 'conclusion': None})['status'] == 'pending'
    assert reconcile(ci={'headSha': prior_head, 'status': 'completed', 'conclusion': 'success'})['status'] == 'stale'
    assert reconcile(ci={'headSha': sha, 'status': 'completed', 'conclusion': 'failure'})['status'] == 'failed'

    with pytest.raises(ValueError):
        reconcile(base='0' * 40)
    with pytest.raises(ValueError):
        reconcile(tree='0' * 40)
    with pytest.raises(ValueError):
        reconcile(generation='b' * 64)

    for invalid in ({'remote_head': 'short'}, {'ci': {}},
                    {'ci': dict(headSha=sha, status='completed', conclusion=None)},
                    {'ci': dict(headSha=sha, status='unsupported', conclusion='success')}):
        with pytest.raises(ValueError):
            reconcile(**invalid)
    assert run_git('rev-parse', 'HEAD') == sha
    assert run_git('status', '--porcelain') == ''

    source.write_text('duplicate\n')
    run_git('add', 'source.py')
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-q', '-m',
                    'duplicate\n\nOzmaPack-Generation: ' + generation + '\nozmapack-generation: ' + generation],
                   cwd=root, check=True)
    duplicate_sha = run_git('rev-parse', 'HEAD')
    duplicate_tree = run_git('rev-parse', duplicate_sha + '^{tree}')
    with pytest.raises(ValueError):
        reconcile_pack_publication(
            store.root, base=sha, tree=duplicate_tree, generation=generation,
            commit=duplicate_sha, remote_head=duplicate_sha,
            ci={'headSha': duplicate_sha, 'status': 'completed', 'conclusion': 'success'})
    assert run_git('rev-parse', 'HEAD') == duplicate_sha
    assert run_git('status', '--porcelain') == ''


def test_preview_pack_handoff_preview_is_read_only_and_guarded(tmp_path):
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    store, intent, policy, first, _, _, source = fixture(tmp_path)
    root = store.root
    prior_head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, check=True,
                                text=True, capture_output=True).stdout.strip()
    source.write_text('published\n')
    subprocess.run(['git', 'add', 'source.py'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-q', '-m',
                    'publish\n\nOzmaPack-Generation: ' + 'a' * 64],
                   cwd=root, check=True)
    target = tmp_path / 'source.ozma'
    info = bridge.snapshot(root, target)
    tasks = {first: 'source.py'}
    policy = dict(policy, tasks=tasks)
    runner = ProjectRunner(store, intent, policy, None, None)
    publication = dict(base=prior_head, tree=info['tree'], generation='a' * 64,
                       commit=info['commit'], remote_head=info['commit'],
                       ci=dict(headSha=info['commit'], status='completed', conclusion='success'))
    cursor_before = store.inspect(intent)['cursor']
    with bridge.Package.open(target) as pack:
        revisions = {path: pack.resolve('file:' + path).revision for path in tasks.values()}

        def preview(runner_obj=runner, **overrides):
            kwargs = dict(remaining=1, publication=publication, generation=info['head'],
                          approved=tasks, revisions=revisions)
            kwargs.update(overrides)
            return runner_obj.preview_pack_handoff(pack, **kwargs)

        assert info['head'] != publication['generation']
        with pytest.raises(ValueError):
            preview(generation=publication['generation'])
        source.write_text('dirty\n')
        with pytest.raises(ValueError, match='clean published checkout'):
            preview()
        source.write_text('published\n')
        result = preview()
        assert result['authority'] == 'none'
        assert result['items'] == [{'work_id': first, 'path': 'source.py'}]
        assert store.inspect(intent)['cursor'] == cursor_before
        assert not store.inspect(intent)['attempts']

        with pytest.raises(ValueError):
            preview(publication=dict(publication, ci=None))
        with pytest.raises(ValueError):
            preview(remaining=0)
        assert store.inspect(intent)['cursor'] == cursor_before
        assert not store.inspect(intent)['attempts']

        runner.control('pause')
        reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
        paused_runner = ProjectRunner(reopened_store, intent, policy, None, None)
        with pytest.raises(ValueError):
            preview(paused_runner)
        paused_runner.control('resume')
        resumed = preview(paused_runner)
        assert resumed['authority'] == 'none'
        assert resumed['items'] == [{'work_id': first, 'path': 'source.py'}]

        reopened_store.start_attempt(intent, first, revision_hash=policy['revision'])
        with pytest.raises(ValueError):
            preview(paused_runner)
        assert len(reopened_store.inspect(intent)['attempts']) == 1


def test_plan_pack_jobs_returns_exact_reviewed_briefs(tmp_path):
    import hashlib
    from ozagia.harness.project_runner import plan_pack_jobs

    store, intent, policy, *_ = fixture(tmp_path)
    specs = [
        ('Plan alpha task', 'alpha.py', 'Describe alpha work.'),
        ('Plan beta task', 'beta.py', 'Describe β work.'),
    ]
    work_ids = []
    tasks = {}
    brief_digests = {}
    for title, path, description in specs:
        work_id = store.add_work(
            intent, title, details={'path': path, 'description': description})['work_id']
        work_ids.append(work_id)
        tasks[work_id] = path
        brief_digests[work_id] = hashlib.sha256(
            (title + '\n' + description).encode('utf-8')).hexdigest()
    expected_jobs = {path: title + '\n' + desc for title, path, desc in specs}
    cursor_before = store.inspect(intent)['cursor']
    options = dict(revision=policy['revision'], generation='a' * 64,
                   tasks=tasks, brief_digests=brief_digests)
    result = plan_pack_jobs(store, intent, **options)
    assert result['authority'] == 'none'
    assert [item['work_id'] for item in result['items']] == work_ids
    assert [item['path'] for item in result['items']] == [tasks[work_id] for work_id in work_ids]
    assert result['jobs'] == expected_jobs
    assert list(result['jobs']) == [item['path'] for item in result['items']]
    assert store.inspect(intent)['cursor'] == cursor_before

    first_only = plan_pack_jobs(store, intent, slots=1, **options)
    assert first_only['authority'] == 'none'
    assert [item['work_id'] for item in first_only['items']] == work_ids[:1]
    assert first_only['jobs'] == {'alpha.py': expected_jobs['alpha.py']}
    assert store.inspect(intent)['cursor'] == cursor_before

    with pytest.raises(ValueError):
        plan_pack_jobs(store, intent, **(options | {
            'tasks': {work_ids[0]: 'wrong.py', work_ids[1]: tasks[work_ids[1]]}}))
    with pytest.raises(ValueError):
        plan_pack_jobs(store, intent, **(options | {
            'brief_digests': brief_digests | {work_ids[0]: '0' * 64}}))
    with pytest.raises(ValueError):
        plan_pack_jobs(store, intent, **(options | {
            'brief_digests': {work_ids[1]: brief_digests[work_ids[1]]}}))
    assert store.inspect(intent)['cursor'] == cursor_before

    store.start_attempt(intent, work_ids[0], revision_hash=policy['revision'])
    remaining = plan_pack_jobs(store, intent, **options)
    assert remaining['authority'] == 'none'
    assert [item['work_id'] for item in remaining['items']] == work_ids[1:]
    assert remaining['jobs'] == {'beta.py': expected_jobs['beta.py']}
    store.start_attempt(intent, work_ids[1], revision_hash=policy['revision'])
    assert plan_pack_jobs(store, intent, **options)['jobs'] == {}


def test_supervised_verification_resumes_from_persisted_attempt_evidence_after_restart(tmp_path):
    import json
    from ozagia.harness.project_runner import digest, verify_pack_receipt

    store, intent, policy, first, *_ = fixture(tmp_path)
    generation = 'a' * 64
    aid = store.start_attempt(intent, first, worker_ref='worker', baseline_ref=generation,
                              revision_hash=policy['revision'])['attempt_id']
    pins = dict(attempt_id=aid, work_id=first, generation=generation, tree='b' * 40, verifier='ci')
    report = b'independent results'
    receipt = dict(pins, intent_id=intent, revision_hash=policy['revision'],
                   report_sha256=digest(report), exit_code=0)
    artifact = verify_pack_receipt(store, intent, receipt, report=report, **pins)
    evidence = dict(source='ci', method='independent-test-exit', artifact_digest=artifact,
                    refs=[aid, first], detail=json.dumps(receipt))

    def reopen():
        reopened = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
        return ProjectRunner(reopened, intent, policy, None, None)

    with pytest.raises(ValueError, match='Missing'):
        reopen().persisted_pack_verification(receipt, report=report, **pins)
    ref = store.record_evidence(intent, **evidence)['evidence_ref']
    cursor = store.inspect(intent)['cursor']
    restarted = reopen()
    assert restarted.persisted_pack_verification(receipt, report=report, **pins) == ref
    with pytest.raises(ValueError):
        restarted.persisted_pack_verification(receipt, report=b'changed', **pins)
    with pytest.raises(ValueError):
        restarted.persisted_pack_verification(receipt, report=report, **(pins | {'tree': 'c' * 40}))
    with pytest.raises(ValueError, match='replay'):
        verify_pack_receipt(store, intent, receipt, report=report, **pins)
    assert store.inspect(intent)['cursor'] == cursor
    restarted.control('pause')
    with pytest.raises(ValueError, match='Paused'):
        reopen().persisted_pack_verification(receipt, report=report, **pins)
    restarted.control('resume')
    store.record_evidence(intent, **(evidence | {'artifact_digest': 'd' * 64}))
    with pytest.raises(ValueError, match='ambiguous'):
        reopen().persisted_pack_verification(receipt, report=report, **pins)
    attempt, = store.inspect(intent)['attempts']
    assert attempt['attempt_id'] == aid and attempt['state'] == 'running'


def test_pack_next_action_stops_for_paused_exhausted_unknown_and_stale(tmp_path):
    store, intent, policy, first, _, _, _ = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, None, None)
    cursor_before = store.inspect(intent)['cursor']
    assert runner.pack_next_action(remaining=0) == {'action': 'stop', 'authority': 'none'}
    for remaining in (None, False, True, -1, 1.0):
        assert runner.pack_next_action(remaining=remaining) == {
            'action': 'stop', 'authority': 'none'}
    stale_runner = ProjectRunner(store, intent, dict(policy, revision='stale'), None, None)
    assert stale_runner.pack_next_action(remaining=1) == {'action': 'stop', 'authority': 'none'}
    assert store.inspect(intent)['cursor'] == cursor_before
    assert not store.inspect(intent)['attempts']

    runner.control('pause')
    reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    paused_runner = ProjectRunner(reopened_store, intent, policy, None, None)
    cursor_before = reopened_store.inspect(intent)['cursor']
    assert paused_runner.pack_next_action(remaining=1) == {'action': 'stop', 'authority': 'none'}
    assert paused_runner.pack_next_action(remaining=0) == {'action': 'stop', 'authority': 'none'}
    assert reopened_store.inspect(intent)['cursor'] == cursor_before
    assert not reopened_store.inspect(intent)['attempts']
    paused_runner.control('resume')
    assert paused_runner.pack_next_action(remaining=1) == {'action': 'plan', 'authority': 'none'}


def test_pack_next_action_reconcile_and_review_evidence_after_restart(tmp_path):
    store, intent, policy, first, _, _, _ = fixture(tmp_path)
    aid = store.start_attempt(intent, first, worker_ref='worker',
                              revision_hash=policy['revision'])['attempt_id']
    reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    restarted = ProjectRunner(reopened_store, intent, policy, None, None)
    cursor_before = reopened_store.inspect(intent)['cursor']
    assert restarted.pack_next_action(remaining=1) == {'action': 'reconcile', 'authority': 'none'}
    assert reopened_store.inspect(intent)['cursor'] == cursor_before
    assert len(reopened_store.inspect(intent)['attempts']) == 1

    other = store.add_work(intent, 'Independent queued task')['work_id']
    queued = store.queue_attempt(intent, other, worker_ref='second')['attempt_id']
    reopened_store.record_evidence(intent, source='ci', artifact_digest='a' * 64,
                                   method='independent-test-exit', refs=[aid, first])
    # Only one of the two outstanding attempts is evidenced, so this is
    # still a reconcile, not a review.
    assert restarted.pack_next_action(remaining=1) == {'action': 'reconcile', 'authority': 'none'}

    reopened_store.record_evidence(intent, source='ci', artifact_digest='b' * 64,
                                   method='independent-test-exit', refs=[queued, other])
    cursor_before = reopened_store.inspect(intent)['cursor']
    assert restarted.pack_next_action(remaining=1) == {
        'action': 'review_evidence', 'authority': 'none'}
    assert reopened_store.inspect(intent)['cursor'] == cursor_before
    assert len(reopened_store.inspect(intent)['attempts']) == 2

    restarted.control('pause')
    assert restarted.pack_next_action(remaining=1) == {'action': 'stop', 'authority': 'none'}
    assert len(reopened_store.inspect(intent)['attempts']) == 2


def test_pack_next_action_plan_blocked_and_complete_from_journal_state(tmp_path):
    store, intent, policy, first, second, milestone, source = fixture(tmp_path)

    def execute(row, _config, _paused):
        source.write_text(row['title'] + '\n')

    def verify(row, _config):
        return (0 if source.read_text() == row['title'] + '\n' else 1), 'independent test output'

    runner = ProjectRunner(store, intent, policy, execute, verify)
    cursor_before = store.inspect(intent)['cursor']
    result = runner.pack_next_action(remaining=1)
    assert result == {'action': 'plan', 'authority': 'none'}
    assert store.inspect(intent)['cursor'] == cursor_before
    assert not store.inspect(intent)['attempts']

    # Partial completion: first task done, second ready, so still plan.
    assert runner.tick() == 'advanced'
    assert runner.pack_next_action(remaining=1) == {'action': 'plan', 'authority': 'none'}

    # Restart from a fresh store/runner must not replay or start anything.
    reopened_store = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    restarted = ProjectRunner(reopened_store, intent, policy,
                              lambda *_: pytest.fail('must not replay'), verify)
    cursor_before = reopened_store.inspect(intent)['cursor']
    assert restarted.pack_next_action(remaining=1) == {'action': 'plan', 'authority': 'none'}
    assert reopened_store.inspect(intent)['cursor'] == cursor_before

    # Both policy tasks done but milestone pending: not complete yet.
    assert runner.tick() == 'advanced'
    assert runner.pack_next_action(remaining=1) == {'action': 'blocked', 'authority': 'none'}

    assert runner.tick() == 'complete'
    assert runner.pack_next_action(remaining=1) == {'action': 'complete', 'authority': 'none'}
    reopened_again = OutcomeStore(store.root, state_dir=tmp_path / 'state', actor=ACTOR)
    restarted_again = ProjectRunner(reopened_again, intent, policy,
                                    lambda *_: pytest.fail('must not replay'), verify)
    assert restarted_again.pack_next_action(remaining=1) == {
        'action': 'complete', 'authority': 'none'}
    assert {row['work_id']: row['state'] for row in reopened_again.inspect(intent)['work']} == \
        dict.fromkeys([first, second, milestone], 'completed')


def test_pack_next_action_blocked_when_failed_task_leaves_no_ready_policy_task(tmp_path):
    store, intent, policy, first, second, _, source = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy,
                           lambda *_: source.write_text('unverified\n'),
                           lambda *_: (1, 'failed assertion'))
    assert runner.tick() == 'advanced'
    assert runner.tick().startswith('blocked:')
    cursor_before = store.inspect(intent)['cursor']
    assert runner.pack_next_action(remaining=1) == {'action': 'blocked', 'authority': 'none'}
    assert store.inspect(intent)['cursor'] == cursor_before
    assert len(store.inspect(intent)['attempts']) == 1
    assert second not in {row['work_id'] for row in store.ready_work(intent)['items']}


def test_pack_next_action_stops_if_frontier_changes(tmp_path, monkeypatch):
    store, intent, policy, *_ = fixture(tmp_path)
    runner = ProjectRunner(store, intent, policy, None, None)
    ready = store.ready_work

    def changed(*args, **kwargs):
        snapshot = ready(*args, **kwargs)
        runner.control('pause')
        runner.control('resume')
        return snapshot

    monkeypatch.setattr(store, 'ready_work', changed)
    assert runner.pack_next_action(remaining=1)['action'] == 'stop'
    assert not store.inspect(intent)['attempts']


def _prepare_pack_scenario(tmp_path):
    import hashlib
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    store, intent, policy, first, second, milestone, source = fixture(tmp_path)
    root = source.parent
    prior_head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, check=True,
                                text=True, capture_output=True).stdout.strip()
    specs = [
        ('Plan alpha task', 'alpha.py', 'Describe alpha work.'),
        ('Plan beta task', 'beta.py', 'Describe β work.'),
    ]
    work_ids = []
    tasks = {}
    brief_digests = {}
    expected_jobs = {}
    for title, path, description in specs:
        work_id = store.add_work(
            intent, title, details={'path': path, 'description': description})['work_id']
        work_ids.append(work_id)
        tasks[work_id] = path
        brief_digests[work_id] = hashlib.sha256(
            (title + '\n' + description).encode('utf-8')).hexdigest()
        expected_jobs[path] = title + '\n' + description
    (root / 'alpha.py').write_text('alpha\n')
    (root / 'beta.py').write_text('beta\n')
    subprocess.run(['git', 'add', 'alpha.py', 'beta.py'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-q', '-m',
                    'publish\n\nOzmaPack-Generation: ' + 'a' * 64],
                   cwd=root, check=True)
    target = tmp_path / 'source.ozma'
    info = bridge.snapshot(root, target)
    publication = dict(base=prior_head, tree=info['tree'], generation='a' * 64,
                       commit=info['commit'], remote_head=info['commit'],
                       ci=dict(headSha=info['commit'], status='completed',
                               conclusion='success'))
    return {'store': store, 'intent': intent, 'policy': dict(policy, tasks=tasks),
            'work_ids': work_ids, 'tasks': tasks, 'brief_digests': brief_digests,
            'expected_jobs': expected_jobs, 'publication': publication, 'info': info,
            'target': target, 'root': root, 'source': source}


def test_prepare_pack_jobs_returns_jobs_and_preview_without_dispatch(tmp_path):
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    scenario = _prepare_pack_scenario(tmp_path)
    store, intent, policy = scenario['store'], scenario['intent'], scenario['policy']
    runner = ProjectRunner(store, intent, policy,
                           lambda *_: pytest.fail('prepare must not dispatch'),
                           lambda *_: pytest.fail('prepare must not dispatch'))
    cursor_before = store.inspect(intent)['cursor']
    assert runner.pack_next_action(remaining=1) == {'action': 'plan', 'authority': 'none'}
    with bridge.Package.open(scenario['target']) as pack:
        revisions = {path: pack.resolve('file:' + path).revision
                     for path in scenario['expected_jobs']}
        kwargs = dict(remaining=1, publication=scenario['publication'],
                      generation=scenario['info']['head'], revisions=revisions,
                      brief_digests=scenario['brief_digests'])
        result = runner.prepare_pack_jobs(pack, **kwargs)
        assert result['authority'] == 'none'
        assert result['jobs'] == scenario['expected_jobs']
        assert list(result['jobs']) == ['alpha.py', 'beta.py']
        assert result['preview']['authority'] == 'none'
        assert result['preview']['items'] == [
            {'work_id': scenario['work_ids'][0], 'path': 'alpha.py'},
            {'work_id': scenario['work_ids'][1], 'path': 'beta.py'},
        ]
        first_only = runner.prepare_pack_jobs(pack, **(kwargs | {'revisions': {'alpha.py': revisions['alpha.py']}}), slots=1)
        assert first_only['jobs'] == {'alpha.py': scenario['expected_jobs']['alpha.py']}
        assert first_only['preview']['items'] == [
            {'work_id': scenario['work_ids'][0], 'path': 'alpha.py'}]
        assert store.inspect(intent)['cursor'] == cursor_before
        assert not store.inspect(intent)['attempts']
        assert runner.pack_next_action(remaining=1) == {'action': 'plan', 'authority': 'none'}


def test_prepare_pack_jobs_requires_plan_and_rejects_paused(tmp_path):
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    scenario = _prepare_pack_scenario(tmp_path)
    store, intent, policy = scenario['store'], scenario['intent'], scenario['policy']
    runner = ProjectRunner(store, intent, policy,
                           lambda *_: pytest.fail('prepare must not dispatch'),
                           lambda *_: pytest.fail('prepare must not dispatch'))
    with bridge.Package.open(scenario['target']) as pack:
        revisions = {path: pack.resolve('file:' + path).revision
                     for path in scenario['expected_jobs']}
        kwargs = dict(remaining=1, publication=scenario['publication'],
                      generation=scenario['info']['head'], revisions=revisions,
                      brief_digests=scenario['brief_digests'])
        with pytest.raises(ValueError):
            runner.prepare_pack_jobs(pack, **{**kwargs, 'remaining': 0})
        with pytest.raises(ValueError):
            runner.prepare_pack_jobs(pack, **{**kwargs, 'remaining': None})
        stale_runner = ProjectRunner(store, intent, dict(policy, revision='stale'),
                                     None, None)
        with pytest.raises(ValueError):
            stale_runner.prepare_pack_jobs(pack, **kwargs)
        runner.control('pause')
        with pytest.raises(ValueError):
            runner.prepare_pack_jobs(pack, **kwargs)
        runner.control('resume')
        assert runner.prepare_pack_jobs(pack, **kwargs)['jobs'] == scenario['expected_jobs']
        store.start_attempt(intent, scenario['work_ids'][0],
                            revision_hash=policy['revision'])
        with pytest.raises(ValueError):
            runner.prepare_pack_jobs(pack, **kwargs)
        assert len(store.inspect(intent)['attempts']) == 1


def test_prepare_pack_jobs_rejects_partial_approvals_and_invalidations(tmp_path):
    from ozagia.integrations.ozma._delta import ozmapack_git as bridge

    scenario = _prepare_pack_scenario(tmp_path)
    store, intent, policy = scenario['store'], scenario['intent'], scenario['policy']
    runner = ProjectRunner(store, intent, policy,
                           lambda *_: pytest.fail('prepare must not dispatch'),
                           lambda *_: pytest.fail('prepare must not dispatch'))
    with bridge.Package.open(scenario['target']) as pack:
        revisions = {path: pack.resolve('file:' + path).revision
                     for path in scenario['expected_jobs']}
        kwargs = dict(remaining=1, publication=scenario['publication'],
                      generation=scenario['info']['head'], revisions=revisions,
                      brief_digests=scenario['brief_digests'])
        first = scenario['work_ids'][0]
        pins = scenario['brief_digests']
        publication = scenario['publication']
        for change in (
            {'brief_digests': {first: pins[first]}},
            {'brief_digests': pins | {first: '0' * 64}},
            {'brief_digests': pins | {'unknown': '0' * 64}},
            {'slots': 0}, {'slots': 7}, {'slots': 1},
            {'revisions': {'alpha.py': revisions['alpha.py']}},
            {'revisions': revisions | {'alpha.py': '0' * 64}},
            {'generation': publication['generation']},
            {'publication': dict(publication, ci=None)},
            {'publication': dict(publication, generation='b' * 64)},
        ):
            with pytest.raises(ValueError):
                runner.prepare_pack_jobs(pack, **(kwargs | change))
        (scenario['root'] / 'alpha.py').write_text('dirty\n')
        with pytest.raises(ValueError, match='clean published checkout'):
            runner.prepare_pack_jobs(pack, **kwargs)
        (scenario['root'] / 'alpha.py').write_text('alpha\n')
        assert runner.prepare_pack_jobs(pack, **kwargs)['jobs'] == scenario['expected_jobs']
        assert not store.inspect(intent)['attempts']


def _ready_pack_inputs():
    return (
        {'alpha': 'a' * 40, 'beta': 'b' * 40, 'gamma': 'c' * 40},
        {'alpha': (), 'beta': ('alpha',), 'gamma': ('alpha', 'beta')},
        {'alpha': 'a' * 40},
    )


def test_ready_pack_projects_diamond_requires_transitive_verified_prerequisites():
    from ozagia.harness.project_runner import ready_pack_projects

    heads = {'base': 'a' * 40, 'left': 'b' * 40, 'right': 'c' * 40, 'top': 'd' * 40}
    dependencies = {
        'base': (),
        'left': ('base',),
        'right': ('base',),
        'top': ('left', 'right'),
    }
    # Only the shared prerequisite is verified: both branches are ready,
    # but the diamond top still waits on both branches.
    assert ready_pack_projects(heads, dependencies, {'base': 'a' * 40}) == ('left', 'right')
    # One branch verified: the other branch is ready, the top is not.
    assert ready_pack_projects(
        heads, dependencies, {'base': 'a' * 40, 'left': 'b' * 40}) == ('right',)
    # Both branches verified at their pinned heads: only the top is ready.
    assert ready_pack_projects(
        heads, dependencies,
        {'base': 'a' * 40, 'left': 'b' * 40, 'right': 'c' * 40}) == ('top',)
    # Everything verified: nothing is ready and verified projects are excluded.
    assert ready_pack_projects(
        heads, dependencies,
        {'base': 'a' * 40, 'left': 'b' * 40, 'right': 'c' * 40, 'top': 'd' * 40}) == ()


def test_ready_pack_projects_chain_requires_every_transitive_prerequisite():
    from ozagia.harness.project_runner import ready_pack_projects

    heads = {'a': 'a' * 40, 'b': 'b' * 40, 'c': 'c' * 40, 'd': 'd' * 40}
    dependencies = {'a': (), 'b': ('a',), 'c': ('b',), 'd': ('c',)}
    assert ready_pack_projects(heads, dependencies, {}) == ('a',)
    assert ready_pack_projects(heads, dependencies, {'a': 'a' * 40}) == ('b',)
    assert ready_pack_projects(
        heads, dependencies, {'a': 'a' * 40, 'b': 'b' * 40}) == ('c',)
    assert ready_pack_projects(
        heads, dependencies, {'a': 'a' * 40, 'b': 'b' * 40, 'c': 'c' * 40}) == ('d',)


def test_ready_pack_projects_sorted_lexically_and_excludes_verified():
    from ozagia.harness.project_runner import ready_pack_projects

    heads = {'zeta': 'a' * 40, 'alpha': 'b' * 40, 'mid': 'c' * 40, 'done': 'd' * 40}
    dependencies = {name: () for name in heads}
    result = ready_pack_projects(heads, dependencies, {'done': 'd' * 40})
    assert isinstance(result, tuple)
    assert result == ('alpha', 'mid', 'zeta')


def test_ready_pack_projects_slots_truncate_lexically_sorted_ready():
    from ozagia.harness.project_runner import ready_pack_projects

    heads = {name: f'{index:040x}'
             for index, name in enumerate(('g', 'f', 'e', 'd', 'c', 'b', 'a'))}
    dependencies = {name: () for name in heads}
    assert ready_pack_projects(heads, dependencies, {}) == ('a', 'b', 'c', 'd', 'e', 'f')
    assert ready_pack_projects(heads, dependencies, {}, slots=6) == ('a', 'b', 'c', 'd', 'e', 'f')
    assert ready_pack_projects(heads, dependencies, {}, slots=3) == ('a', 'b', 'c')
    assert ready_pack_projects(heads, dependencies, {}, slots=1) == ('a',)


@pytest.mark.parametrize('slots', [True, False, 0, 7, -1, 1.0, 2.5, '2', None, [2]])
def test_ready_pack_projects_rejects_non_int_or_out_of_range_slots(slots):
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, verified = _ready_pack_inputs()
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, verified, slots=slots)


def test_ready_pack_projects_slots_is_keyword_only():
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, verified = _ready_pack_inputs()
    with pytest.raises(TypeError):
        ready_pack_projects(heads, dependencies, verified, 2)


def test_ready_pack_projects_rejects_stale_attestations():
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, _verified = _ready_pack_inputs()
    # A well-formed but different commit is stale, not merely unverified.
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, {'alpha': 'b' * 40})
    # Stale attestation for a leaf project is still rejected.
    with pytest.raises(ValueError):
        ready_pack_projects({'solo': 'a' * 40}, {'solo': ()}, {'solo': 'b' * 40})
    # A stale parent invalidates a verified child even when the child matches.
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies,
                            {'alpha': 'b' * 40, 'beta': 'b' * 40})


def test_ready_pack_projects_rejects_verified_child_missing_verified_parent():
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, _verified = _ready_pack_inputs()
    # beta is attested at its own head, but its prerequisite alpha is not.
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, {'beta': 'b' * 40})
    # gamma needs both alpha and beta; verifying only gamma is not enough.
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, {'gamma': 'c' * 40})
    # Transitive closure: verifying c without a and b is rejected.
    chain_heads = {'a': 'a' * 40, 'b': 'b' * 40, 'c': 'c' * 40}
    chain_deps = {'a': (), 'b': ('a',), 'c': ('b',)}
    with pytest.raises(ValueError):
        ready_pack_projects(chain_heads, chain_deps, {'c': 'c' * 40})
    with pytest.raises(ValueError):
        ready_pack_projects(chain_heads, chain_deps,
                            {'a': 'a' * 40, 'c': 'c' * 40})


@pytest.mark.parametrize('dependencies', [
    {'a': ('b',), 'b': ('a',)},
    {'a': ('a',)},
    {'a': ('b',), 'b': ('c',), 'c': ('a',)},
    {'a': (), 'b': ('c',), 'c': ('b',)},
])
def test_ready_pack_projects_rejects_cycles(dependencies):
    from ozagia.harness.project_runner import ready_pack_projects

    heads = {name: f'{index:040x}'
             for index, name in enumerate(dependencies)}
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, {})
    # A cycle is rejected even when every project in it is verified.
    with pytest.raises(ValueError):
        ready_pack_projects(heads, dependencies, dict(heads))


def test_ready_pack_projects_rejects_malformed_inputs():
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, verified = _ready_pack_inputs()
    cases = [
        # Malformed heads.
        (dict(heads, alpha='A' * 40), dependencies, verified),
        (dict(heads, alpha='a' * 39), dependencies, verified),
        (dict(heads, alpha='a' * 41), dependencies, verified),
        (dict(heads, alpha='g' * 40), dependencies, verified),
        (dict(heads, alpha=123), dependencies, verified),
        (dict(heads, alpha=None), dependencies, verified),
        (dict(heads, **{'': 'd' * 40}), dependencies, verified),
        ({1: 'a' * 40, **heads}, dependencies, verified),
        (None, dependencies, verified),
        ([('alpha', 'a' * 40)], dependencies, verified),
        # Malformed dependencies: missing/extra projects, wrong container,
        # duplicates, unknown or malformed prerequisites.
        ({k: v for k, v in dependencies.items() if k != 'gamma'}, dependencies, verified),
        (heads, dict(dependencies, delta=()), verified),
        (heads, dict(dependencies, alpha=[]), verified),
        (heads, dict(dependencies, beta='alpha'), verified),
        (heads, dict(dependencies, beta={'alpha'}), verified),
        (heads, dict(dependencies, beta=('alpha', 'alpha')), verified),
        (heads, dict(dependencies, beta=('missing',)), verified),
        (heads, dict(dependencies, beta=('',)), verified),
        (heads, dict(dependencies, beta=(1,)), verified),
        (heads, None, verified),
        (heads, [('alpha', ())], verified),
        # Malformed verified: unknown project, bad or stale attestation.
        (heads, dependencies, {'unknown': 'a' * 40}),
        (heads, dependencies, {'alpha': 'A' * 40}),
        (heads, dependencies, {'alpha': 'a' * 39}),
        (heads, dependencies, {'alpha': 'g' * 40}),
        (heads, dependencies, {'alpha': 123}),
        (heads, dependencies, None),
        (heads, dependencies, [('alpha', 'a' * 40)]),
    ]
    for bad_heads, bad_dependencies, bad_verified in cases:
        with pytest.raises(ValueError):
            ready_pack_projects(bad_heads, bad_dependencies, bad_verified)


def test_ready_pack_projects_does_not_mutate_inputs():
    from ozagia.harness.project_runner import ready_pack_projects

    heads, dependencies, verified = _ready_pack_inputs()
    heads_before = dict(heads)
    dependencies_before = dict(dependencies)
    verified_before = dict(verified)
    assert ready_pack_projects(heads, dependencies, verified) == ('beta',)
    assert heads == heads_before
    assert dependencies == dependencies_before
    assert verified == verified_before


def test_project_wave_ranks_before_slot_limit_and_waits_for_exact_parent():
    from ozagia.harness.project_runner import plan_project_wave

    heads = {name: f'{index:040x}' for index, name in enumerate('abcdefgh')}
    dependencies = dict.fromkeys(heads, ())
    dependencies['h'] = ('a',)
    rows = [dict(project_id=name, intent_id='plan', work_id='task', kind='task', state='queued',
                 dependencies_ready=True, blocked=False, priority='normal') for name in heads]
    rows[-1]['priority'] = 'urgent'
    rows[-2]['priority'] = 'high'
    rows.append(dict(rows[-2], work_id='another'))
    options = dict(heads=heads, dependencies=dependencies, slots=2)
    before = plan_project_wave(rows, verified={}, **options)
    assert [row['project_id'] for row in before] == ['g', 'a']
    after = plan_project_wave(rows, verified={'a': heads['a']}, **options)
    assert [row['project_id'] for row in after] == ['h', 'g']
    with pytest.raises(ValueError):
        plan_project_wave(rows, verified={'a': heads['b']}, **options)
