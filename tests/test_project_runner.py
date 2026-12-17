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
    restarted = ProjectRunner(store, intent, policy, lambda *_: pytest.fail('must not replay'), verify)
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

@pytest.mark.parametrize(('flags', 'live_env'), [([], '1'), (['--live'], '0')])
def test_live_run_requires_both_switches(tmp_path, monkeypatch, flags, live_env):
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', live_env)
    with pytest.raises(SystemExit) as error:
        main(['run', '--root', str(tmp_path), '--policy', str(tmp_path / 'absent'), *flags])
    assert error.value.code == 2
