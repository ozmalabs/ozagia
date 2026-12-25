import hashlib
import json
import multiprocessing
import subprocess
import sys
import threading
import time

import pytest

from ozagia.harness import parked_verifier
from ozagia.core.outcomes import OutcomeStore
from ozagia.harness.project_runner import ACTOR, candidate, git
from ozagia.harness.split_project_runner import SplitProjectRunner, now_ms
from test_project_runner import fixture



def test_worker_telemetry_bounds_and_filters_fields():
    from ozagia.harness.split_project_runner import worker_telemetry

    telemetry = worker_telemetry({
        'worker_id': 'worker-1', 'model': 'fixture/model', 'status': 'Needs review',
        'model_turns': 2, 'tokens_in': 100, 'tokens_out': None,
        'input_usage_observations': 1, 'output_usage_observations': 0,
        'calls': 3, 'failed_calls': 1, 'failed_turns': 1, 'elapsed_ms': 900,
        'tools_by_name': {'edit': 1, 'read': 2}, 'transcript': ['must not persist'],
        'raw_prompt': 'must not persist', 'cost_usd': 5.0,
    })
    assert telemetry == {
        'worker_id': 'worker-1', 'model': 'fixture/model', 'status': 'Needs review',
        'model_turns': 2, 'tokens_in': 100, 'input_usage_observations': 1,
        'output_usage_observations': 0, 'calls': 3, 'failed_calls': 1,
        'failed_turns': 1, 'elapsed_ms': 900, 'tools_by_name': {'edit': 1, 'read': 2},
    }
    assert worker_telemetry({'model': 'x' * 257}) is None
    assert worker_telemetry({'tokens_in': -1, 'tokens_out': True, 'calls': 1.5}) is None
    assert worker_telemetry({'tools_by_name': {'x' * 81: 1}}) is None

class Jobs:
    def __init__(self):
        self.receipts = {}
        self.launches = []

    def inspect(self, _directory, key, *, read_only=False):
        return self.receipts.get(key)

    def launch(self, _directory, key, argv, cwd, _timeout, *, executable_sha256):
        assert executable_sha256 == 'test-verifier'
        assert key not in self.receipts
        self.launches.append((key, argv, cwd))
        self.receipts[key] = {'status': 'running', 'started_ms': now_ms()}

    def finish(self, key, status='passed'):
        self.receipts[key].update(status=status, finished_ms=now_ms(), elapsed_ms=5,
                                  exit_code=0 if status == 'passed' else 1, output='test receipt')


@pytest.mark.parametrize(('code', 'repair_passes'), [(20, False), (20, True), (1, False), (-9, False), (None, False)])
def test_split_repairs_only_explicit_candidate_failures(tmp_path, monkeypatch, code, repair_passes):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1, repair_exit_code=20)
    jobs = Jobs()
    contexts = []

    def execute(row, _config, _paused, checkout):
        contexts.append(runner.prior_verification(row['work_id']))
        text = row['title'] + '\n'
        if row['work_id'] == first and contexts[-1]:
            text += 'repair\n'
        (checkout / source.name).write_text(text)

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(jobs.launches) == 1)
        key = jobs.launches[0][0]
        jobs.finish(key, 'failed' if code is not None else 'unknown')
        jobs.receipts[key]['exit_code'] = code
        if repair_passes:
            def interrupt(*_args):
                raise SystemExit('after failed receipt, before requeue')

            monkeypatch.setattr(runner, 'queue_repairs', interrupt)
            with pytest.raises(SystemExit, match='before requeue'):
                runner.tick()
            runner.close()
            runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
        if code != 20:
            status = runner.tick()
            assert status.startswith('blocked:')
            assert f'{first}: failed' in status and f'{dependent}: awaiting {first}' in status
            assert len(contexts) == 1
        else:
            drive(runner, lambda: len(jobs.launches) == 2)
            assert 'Diagnose the failed check' in contexts[1]
            assert 'test receipt' in contexts[1] and '+Update first' in contexts[1]
            retry = jobs.launches[1][0]
            jobs.finish(retry, 'passed' if repair_passes else 'failed')
            if not repair_passes:
                jobs.receipts[retry]['exit_code'] = 20
                assert runner.tick().startswith('blocked:')
            else:
                assert runner.tick() == 'waiting'
            attempts = [a for a in store.inspect(intent)['attempts'] if a['work_id'] == first]
            assert sorted(a['lease_generation'] for a in attempts) == [1, 2]
        assert (dependent in {a['work_id'] for a in store.inspect(intent)['attempts']}) == repair_passes
        from ozagia.integrations.ozma.project_delta import sync
        incident = sync(runner)['incidents'][key]
        assert incident['status'] == ('healthy' if repair_passes else 'violated')
        assert incident['requeue'] == ('finished' if code == 20 else None)
        assert incident['verified'] is (True if code == 20 else None)
        if code == 20:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from ozagia.integrations.ozma.incidents import signed_failure
            from ozagia.integrations.ozma._delta.delta_events import failure_notification
            notice, = incident['notifications']
            private = Ed25519PrivateKey.generate()
            envelope = signed_failure(store.directory, notice, signer='test', private_key=private)
            scope = f'attempt:{intent}:{runner.revision}:test-policy:{first}:{key}'
            verified = failure_notification(envelope, scope=scope, project=intent,
                                            signer='test', public_key=private.public_key())
            assert verified['exit'] == code and verified['signal'] == first
        else:
            assert not incident['notifications']
    finally:
        runner.close()


@pytest.mark.parametrize('expired', [False, True])
def test_interrupted_requeue_requires_readback(tmp_path, monkeypatch, expired):
    from ozagia.integrations.ozma import incidents, project_delta
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1, repair_exit_code=20)
    jobs = Jobs()

    def execute(row, config, paused, checkout):
        (checkout / source.name).write_text('candidate\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(jobs.launches) == 1)
        aid = jobs.launches[0][0]
        jobs.finish(aid, 'failed')
        jobs.receipts[aid]['exit_code'] = 20
        if expired:
            from types import SimpleNamespace
            monkeypatch.setattr(incidents, 'time', SimpleNamespace(time_ns=lambda: time.time_ns() + 86_401 * 10**9))
            with pytest.raises(ValueError, match='current failure'):
                runner.tick()
            assert store.materialize().work[first].state == 'failed'
            assert len(store.inspect(intent)['attempts']) == 1
            return
        retry = store.retry_work

        def interrupted(*args, **kwargs):
            retry(*args, **kwargs)
            raise OSError('lost acknowledgement')

        monkeypatch.setattr(store, 'retry_work', interrupted)
        with pytest.raises(OSError, match='acknowledgement'):
            runner.tick()
        report = project_delta.sync(runner)
        assert report['incidents'][aid]['requeue'] == 'uncertain'
        assert not report['ready'] and report['states'][first] == 'queued'
        assert incidents.reconcile(runner, aid)['verified'] is True
        assert project_delta.sync(runner)['ready'] == [first]
        assert len(store.inspect(intent)['attempts']) == 1
    finally:
        runner.close()


@pytest.mark.parametrize('observation', ['valid', 'unknown-case', 'unstructured'])
def test_structured_contract_and_repeated_candidate(tmp_path, observation):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1, repair_exit_code=20)
    policy['tasks'][first]['repair_contract'] = {
        'class': 'optional-field', 'rule': 'Distinguish absence from an explicit null.',
        'cases': [{'id': 'absent', 'input': 'key absent', 'expected': 'accept'},
                  {'id': 'null', 'input': 'key present with null', 'expected': 'reject'}],
    }
    jobs = Jobs()
    contexts = []

    def execute(row, _config, _paused, checkout):
        contexts.append(runner.prior_verification(row['work_id']))
        (checkout / source.name).write_text('identical wrong change\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: bool(jobs.launches))
        key = jobs.launches[0][0]
        jobs.finish(key, 'failed')
        case = 'absent' if observation == 'valid' else 'wrong'
        line = 'OZAGIA_CHECK_FAILURE ' + json.dumps({'case': case, 'actual': 'ValueError'})
        jobs.receipts[key].update(exit_code=20, output=line if observation != 'unstructured' else 'raw failure')
        if observation == 'valid':
            drive(runner, lambda: len(contexts) == 2)
            assert 'Structured verifier observations' in contexts[-1] and 'whole behavior class' in contexts[-1]
            drive(runner, lambda: any('reproduced a previously failed candidate' in (a['detail'] or '')
                                      for a in store.inspect(intent)['attempts']))
        else:
            assert runner.tick().startswith('blocked:')
            assert len(contexts) == 1
        assert len(jobs.launches) == 1
    finally:
        runner.close()


def drive(runner, predicate):
    deadline = time.monotonic() + 10
    while not predicate():
        assert time.monotonic() < deadline
        runner.tick()
        time.sleep(.01)


@pytest.mark.parametrize('first_status', ['passed', 'failed'])
def test_split_dispatch_and_restart_preserve_native_gates(tmp_path, first_status):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    independent = store.add_work(intent, 'Independent task')['work_id']
    policy['tasks'][independent] = policy['tasks'][first]
    # The fixture reserves 3 seconds per task, well inside the native quota.
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()
    entered = threading.Event()
    paths = {}

    def execute(row, _config, _paused, checkout):
        work = row['work_id']
        paths[work] = checkout
        target = checkout / source.name
        if work == dependent:
            assert target.read_text() == 'Update first\n'
        target.write_text(row['title'] + '\n')
        if work == independent:
            entered.set()

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: entered.is_set() and len(runner.events('parked')) == 2)
        assert len(jobs.launches) == 1
        assert (paths[first] / source.name).read_text() == 'Update first\n'
        assert paths[first] != paths[independent]
        assert dependent not in paths
    finally:
        runner.close()
    resumed = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        assert resumed.tick() == 'waiting'
        assert len(jobs.launches) == 1
        key = jobs.launches[0][0]
        jobs.finish(key, first_status)
        drive(resumed, lambda: len(jobs.launches) == 2)
        drive(resumed, lambda: dependent in paths or first_status == 'failed')
        if first_status == 'failed':
            assert dependent not in paths
        assert git(store.root, 'diff', 'HEAD') == b''
        assert source.read_text() == 'original\n'
        detail = store.inspect(intent)
        assert sum(row['work_id'] == first for row in detail['attempts']) == 1
        receipt, = detail['evidence']
        assert '"verification_ms": 5' in receipt['detail']
        assert '"inference_ms":' in receipt['detail']
        assert '"inference_slot_ms":' in receipt['detail']
        assert '"task_elapsed_ms":' in receipt['detail']
        if first_status == 'failed':
            context = resumed.prior_verification(first)
            assert 'test receipt' in context and '+Update first' in context
    finally:
        resumed.close()

def test_producer_consumer_candidate_is_projected_to_second_cli_client(tmp_path):
    store, intent, policy, producer, consumer, milestone, source = fixture(tmp_path)
    consumer_file = store.root / 'consumer.py'
    consumer_file.write_text('assert False\\n')
    git(store.root, 'add', 'consumer.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add disposable consumer fixture')
    policy['baseline'] = candidate(store.root)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 1},
        consumer: {'paths': ['consumer.py'], 'edit_seconds': 2, 'verify_seconds': 1},
    }
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()
    seen_consumer_base = []

    def execute(row, _config, _paused, checkout):
        target = checkout / source.name
        if row['work_id'] == producer:
            target.write_text('def ozma_api():\n    return "ready"\n')
        else:
            producer_text = target.read_text()
            seen_consumer_base.append(producer_text)
            assert 'def ozma_api()' in producer_text
            (checkout / 'consumer.py').write_text('assert ozma_api() == "ready"\n')

    def verify(row, _config):
        checkout = runner.checkout(row['attempt_id'])
        namespace = {}
        try:
            exec(compile((checkout / source.name).read_text(), source.name, 'exec'), namespace)
            if row['work_id'] == consumer:
                exec(compile((checkout / 'consumer.py').read_text(), 'consumer.py', 'exec'), namespace)
        except (AssertionError, NameError, SyntaxError, TypeError, ValueError) as exc:
            return 1, f'{type(exc).__name__}: {exc}'
        expected = ('producer contract passed' if row['work_id'] == producer
                    else 'consumer integration passed')
        return 0, expected

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        for work_id in (producer, consumer):
            drive(runner, lambda: any(
                row['work_id'] == work_id for row in runner.events('parked')))
            receipt = next(row for row in runner.events('parked') if row['work_id'] == work_id)
            job_id = receipt['attempt_id']
            assert jobs.receipts[job_id]['status'] == 'running'
            jobs.finish(job_id)
            runner.tick()
            if work_id == producer:
                # A separate CLI process and Rust reader observe the durable
                # producer completion while the consumer is still in flight.
                journal_bytes = store.journal.read_bytes()
                cli = subprocess.run(
                    [sys.executable, '-m', 'ozagia.outcomes_cli', 'show', intent,
                     '--root', str(store.root), '--state-dir', str(store.directory), '--json'],
                    cwd=store.root, capture_output=True, text=True, check=True)
                cli_view = json.loads(cli.stdout)
                rust = subprocess.run(
                    ['cargo', 'run', '--quiet', '--offline', '--locked', '--manifest-path',
                     'rust/noncore/portfolio-client/Cargo.toml', '--', 'work', intent],
                    input=journal_bytes, capture_output=True, check=True)
                rust_view = json.loads(rust.stdout)
                rust_work = {row['work_id']: row for row in rust_view['work']}
                assert cli_view['cursor'] == rust_view['cursor'] == store.materialize().cursor
                assert rust_view['authority'] == 'read_only_projection'
                assert rust_work[producer]['state'] == 'completed'
                assert rust_work[consumer]['state'] in {'queued', 'running'}
        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        assert work[producer]['state'] == 'completed'
        assert work[consumer]['state'] == 'completed'
        assert seen_consumer_base == ['def ozma_api():\n    return "ready"\n']
        assert source.read_text() == 'original\n'
        assert consumer_file.read_text() == 'assert False\\n'
    finally:
        runner.close()

    # A fresh CLI process is a separate reader of the canonical outcome journal.
    result = subprocess.run(
        [sys.executable, '-m', 'ozagia.outcomes_cli', 'show', intent,
         '--root', str(store.root), '--state-dir', str(store.directory), '--json'],
        cwd=store.root, capture_output=True, text=True, check=True)
    view = json.loads(result.stdout)
    assert view['schema'] == 'ozagia.outcomes.view.v1'
    assert view['cursor'] == store.materialize().cursor
    assert view['current_work']['state'] == 'completed'
    assert view['current_attempt']['state'] == 'terminal'
    assert view['current_attempt']['outcome'] == 'succeeded'
    sequence = [(row['type'], row['status']) for row in view['records']
                if row['display_type'] in {'work', 'attempt'}]
    assert sequence == [
        ('work.added', 'queued'),
        ('work.added', 'queued'),
        ('work.added', 'queued'),
        ('attempt.started', 'running'),
        ('work.transitioned', 'waiting'),
        ('attempt.finished', 'succeeded'),
        ('attempt.started', 'running'),
        ('work.transitioned', 'waiting'),
        ('attempt.finished', 'succeeded'),
        ('attempt.started', 'running'),
        ('attempt.finished', 'succeeded'),
    ]

    # A second implementation reads the exact same durable journal without
    # sharing the Python store or runner process.
    rust = subprocess.run(
        ['cargo', 'run', '--quiet', '--offline', '--locked', '--manifest-path',
         'rust/noncore/portfolio-client/Cargo.toml', '--', 'work', intent],
        input=store.journal.read_bytes(), capture_output=True, check=True)
    rust_view = json.loads(rust.stdout)
    assert rust_view['cursor'] == view['cursor']
    assert rust_view['authority'] == 'read_only_projection'
    rust_work = {row['work_id']: row for row in rust_view['work']}
    assert set(rust_work) == {producer, consumer, milestone}
    assert all(row['state'] == 'completed' and not row['stale'] for row in rust_work.values())

    journal = subprocess.run(
        ['cargo', 'run', '--quiet', '--offline', '--locked', '--manifest-path',
         'rust/noncore/portfolio-client/Cargo.toml', '--', 'journal'],
        input=store.journal.read_bytes(), capture_output=True, check=True)
    journal_view = json.loads(journal.stdout)
    expected_events = {}
    for line in store.journal.read_text().splitlines():
        event = json.loads(line)['event']
        expected_events[event] = expected_events.get(event, 0) + 1
    assert journal_view['cursor'] == view['cursor']
    assert journal_view['records'] == view['cursor']
    assert journal_view['events'] == expected_events


def test_native_verifier_process_checks_producer_before_consumer(tmp_path):
    store, intent, policy, producer, consumer, milestone, source = fixture(tmp_path)
    consumer_file = store.root / 'consumer.py'
    consumer_file.write_text('assert False\n')
    git(store.root, 'add', 'consumer.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add disposable consumer verifier fixture')
    policy['baseline'] = candidate(store.root)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 5},
        consumer: {'paths': ['consumer.py'], 'edit_seconds': 2, 'verify_seconds': 5},
    }
    policy.update(inference_slots=1, verifier_slots=1)

    executable = tmp_path / 'verify-projection'
    executable.write_text(f'''#!/bin/sh
set -eu
case "$1" in
  "{producer}")
    grep -Fxq 'def ozma_api():' source.py
    grep -Fxq '    return "ready"' source.py
    echo 'producer contract passed'
    ;;
  "{consumer}")
    grep -Fxq 'def ozma_api():' source.py
    grep -Fxq '    return "ready"' source.py
    grep -Fxq 'assert ozma_api() == "ready"' consumer.py
    echo 'consumer integration passed'
    ;;
  *) exit 64 ;;
esac
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    jobs = parked_verifier
    observed_consumer_source = []

    def execute(row, _config, _paused, checkout):
        if row['work_id'] == producer:
            (checkout / 'source.py').write_text('def ozma_api():\n    return "ready"\n')
        else:
            observed_consumer_source.append((checkout / 'source.py').read_text())
            (checkout / 'consumer.py').write_text('assert ozma_api() == "ready"\n')

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [str(executable), key], jobs)
    try:
        drive(runner, lambda: all(
            row['state'] == 'completed'
            for row in store.inspect(intent)['work']
            if row['work_id'] in {producer, consumer, milestone}))
        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        assert all(work[key]['state'] == 'completed' for key in (producer, consumer, milestone))
        assert observed_consumer_source == ['def ozma_api():\n    return "ready"\n']
        assert source.read_text() == 'original\n'
        assert consumer_file.read_text() == 'assert False\n'
        attempts = {row['attempt_id']: row for row in detail['attempts']}
        assert {row['work_id'] for row in attempts.values()} == {producer, consumer, milestone}
        receipts = [json.loads(row['detail']) for row in detail['evidence']]
        assert {receipt['status'] for receipt in receipts} == {'passed'}
        assert {receipt['job_id'] for receipt in receipts} == {
            row['attempt_id'] for row in attempts.values() if row['work_id'] in {producer, consumer}}
        assert any('producer contract passed' in (jobs.inspect(runner.job_dir, receipt['job_id']) or {}).get('output', '')
                   for receipt in receipts)
        assert any('consumer integration passed' in (jobs.inspect(runner.job_dir, receipt['job_id']) or {}).get('output', '')
                   for receipt in receipts)
    finally:
        runner.close()


def test_native_workers_complete_verified_producer_consumer_chain(tmp_path, monkeypatch):
    from test_harness_native import StubLLM, _run, final, reply, tool_call
    from ozagia.harness import coordinator as coordinator_module
    from ozagia.harness.coordinator import Assignment, Coordinator, WorkerCancellation
    from ozagia.harness.project_runner import worker_telemetry
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'native-state'))

    store, intent, policy, producer, consumer, milestone, source = fixture(tmp_path)
    consumer_file = store.root / 'consumer.py'
    consumer_file.write_text('assert False\n')
    git(store.root, 'add', 'consumer.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add native consumer work fixture')
    policy['baseline'] = candidate(store.root)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 10, 'verify_seconds': 5},
        consumer: {'paths': ['consumer.py'], 'edit_seconds': 10, 'verify_seconds': 5},
    }
    policy.update(inference_slots=1, verifier_slots=1)
    policy['window']['limit_units'] = 40

    executable = tmp_path / 'verify-native-chain'
    checked, release = tmp_path / 'native-verifier-checked', tmp_path / 'release-native-verifier'
    launches = tmp_path / 'native-verifier-launches'
    executable.write_text(f'''#!/bin/sh
set -eu
printf '%s\\n' "$1" >> "{launches}"
case "$1" in
  "{producer}")
    grep -Fxq 'def ozma_api():' source.py
    grep -Fxq '    return "ready"' source.py
    echo 'producer API independently verified'
    touch "{checked}"
    while [ ! -e "{release}" ]; do sleep 0.01; done
    ;;
  "{consumer}")
    grep -Fxq 'def ozma_api():' source.py
    grep -Fxq '    return "ready"' source.py
    grep -Fxq 'assert ozma_api() == "ready"' consumer.py
    echo 'consumer integration independently verified'
    ;;
  *) exit 64 ;;
esac
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    scripted_calls = []
    calls_file = tmp_path / 'native-worker-calls'

    def coordinator_turn(_state, _executable, _options, _prompt, emit, **_kwargs):
        emit('Step', {'tokens': {'input': 20, 'output': 4}})
        emit('Tool', {'name': 'edit', 'status': 'completed', 'title': 'scoped edit'})
        emit('Ozagia', 'Scripted coordinator receipt.')
        return 0

    monkeypatch.setattr(coordinator_module, 'run_turn', coordinator_turn)

    def execute(row, _config, _paused, checkout):
        if row['work_id'] == producer:
            edit_call = tool_call('edit', {
                'path': 'source.py', 'oldString': 'original',
                'newString': 'def ozma_api():\n    return "ready"'}, 'producer-edit')
        else:
            edit_call = tool_call('edit', {
                'path': 'consumer.py', 'oldString': 'assert False',
                'newString': 'assert ozma_api() == "ready"'}, 'consumer-edit')
        with StubLLM([reply(edit_call), final('Applied the scoped change.')]) as stub:
            result = _run(stub, checkout, tmp_path / 'native-logs' / row['work_id'],
                          allowed_tools={'edit'}, transactional_edits=True)
        scripted_calls.append((row['work_id'], result['stopped'], result['exit_code'],
                               result['tool_calls'], result['model'],
                               result['tokens_in'], result['tokens_out']))
        assert result['model'] == 'stub-model'
        assert result['tool_calls'] == 1
        assert result['tokens_in'] is not None and result['tokens_out'] is not None
        with calls_file.open('a') as stream:
            stream.write(f"{row['work_id']}\t{result['model']}\n")
        assert result['stopped'] == 'done' and result['exit_code'] == 0
        assert result['tool_calls'] == 1 and result['error'] is None
        coordinator = Coordinator(
            'fixture-worker', ['--model', 'stub-model'], lambda *_: None,
            WorkerCancellation(), store.directory / 'coordinator-workers')
        _, status, _, worker_id = coordinator.run(
            Assignment(row['title'], 'Script worker receipt', 2), '', 'implementation', None,
            bounded=True, edit_paths=tuple(_config['paths']), cwd=checkout)
        return worker_telemetry(
            store.directory / 'coordinator-workers', worker_id, status)

    def make_runner():
        return SplitProjectRunner(
            store, intent, policy, execute, lambda key: [str(executable), key], parked_verifier)

    def controller():
        active = make_runner()
        try:
            drive(active, lambda: all(
                row['state'] == 'completed'
                for row in store.inspect(intent)['work']
                if row['work_id'] in {producer, consumer, milestone}))
        finally:
            active.close()

    runner = make_runner()
    child = multiprocessing.get_context('fork').Process(target=controller)
    child.start()
    try:
        deadline = time.monotonic() + 5
        while not runner.events('parked'):
            assert child.is_alive() and time.monotonic() < deadline
            time.sleep(.01)
        producer_parked = next(row for row in runner.events('parked')
                               if row['work_id'] == producer)
        producer_attempt = producer_parked['attempt_id']
        deadline = time.monotonic() + 5
        while not checked.exists():
            assert time.monotonic() < deadline, 'verifier did not start before coordinator restart'
            time.sleep(.01)
        running = parked_verifier.inspect(runner.job_dir, producer_attempt)
        assert running['status'] == 'running' and running['started_ms'] is not None
        deadline = time.monotonic() + 5
        while child.is_alive() and not checked.exists():
            assert time.monotonic() < deadline, 'verifier did not start before controller kill'
            time.sleep(.01)
        assert checked.exists() and child.is_alive()
        assert calls_file.read_text().splitlines() == [f'{producer}\tstub-model']
        assert launches.read_text().splitlines() == [producer]
        child.kill()
        child.join(5)
        assert child.exitcode == -9
        runner.close()
        runner = make_runner()
        assert parked_verifier.inspect(runner.job_dir, producer_attempt) == running
        assert calls_file.read_text().splitlines() == [f'{producer}\tstub-model']
        assert launches.read_text().splitlines() == [producer]
        release.touch()
        drive(runner, lambda: all(
            row['state'] == 'completed'
            for row in store.inspect(intent)['work']
            if row['work_id'] in {producer, consumer, milestone}))
        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        assert all(work[key]['state'] == 'completed' for key in (producer, consumer, milestone))
        assert calls_file.read_text().splitlines() == [
            f'{producer}\tstub-model', f'{consumer}\tstub-model']
        assert all(call[:4] == (consumer, 'done', 0, 1) for call in scripted_calls)
        assert all(call[4:] == ('stub-model', 20, 4) for call in scripted_calls)
        assert source.read_text() == 'original\n'
        assert consumer_file.read_text() == 'assert False\n'
        assert len(detail['evidence']) == 2
        receipts = [json.loads(row['detail']) for row in detail['evidence']]
        assert {receipt['status'] for receipt in receipts} == {'passed'}
        telemetry = {receipt['worker_telemetry']['worker_id']: receipt['worker_telemetry']
                     for receipt in receipts}
        assert len(telemetry) == 2
        assert {item['model'] for item in telemetry.values()} == {'stub-model'}
        assert {item['model_turns'] for item in telemetry.values()} == {1}
        assert {item['tokens_in'] for item in telemetry.values()} == {20}
        assert {item['tokens_out'] for item in telemetry.values()} == {4}
        assert {item['calls'] for item in telemetry.values()} == {1}
        assert {item['failed_calls'] for item in telemetry.values()} == {0}
        assert all(item['tools_by_name'] == {'edit': 1} for item in telemetry.values())
        replay_store = OutcomeStore(store.root, state_dir=store.directory, actor=ACTOR)
        replay_receipts = [json.loads(row['detail']) for row in replay_store.inspect(intent)['evidence']]
        assert {row['worker_telemetry']['worker_id'] for row in replay_receipts} == set(telemetry)
        assert {row['worker_telemetry']['tokens_in'] for row in replay_receipts} == {20}
        assert {call[4] for call in scripted_calls} == {'stub-model'}
        assert all('independently verified' in (parked_verifier.inspect(
            runner.job_dir, receipt['job_id']) or {}).get('output', '') for receipt in receipts)
        assert launches.read_text().splitlines() == [producer, consumer]
        python_view = subprocess.run(
            [sys.executable, '-m', 'ozagia.outcomes_cli', 'show', intent,
             '--root', str(store.root), '--state-dir', str(store.directory), '--json'],
            cwd=store.root, capture_output=True, text=True, check=True)
        cli_projection = json.loads(python_view.stdout)
        assert cli_projection['schema'] == 'ozagia.outcomes.view.v1'
        assert cli_projection['cursor'] == detail['cursor']
        rust = subprocess.run(
            ['cargo', 'run', '--quiet', '--offline', '--locked', '--manifest-path',
             'rust/noncore/portfolio-client/Cargo.toml', '--', 'work', intent],
            input=store.journal.read_bytes(), capture_output=True, check=True)
        projection = json.loads(rust.stdout)
        assert projection['authority'] == 'read_only_projection'
        projected = {row['work_id']: row for row in projection['work']}
        assert all(projected[key]['state'] == 'completed' and not projected[key]['stale']
                   for key in (producer, consumer, milestone))
        rust_receipts = [json.loads(row['detail']) for row in projection['evidence']]
        rust_telemetry = {
            receipt['worker_telemetry']['worker_id']: receipt['worker_telemetry']
            for receipt in rust_receipts
        }
        assert len(rust_telemetry) == 2
        assert {item['tokens_in'] for item in rust_telemetry.values()} == {20}
        assert {item['tokens_out'] for item in rust_telemetry.values()} == {4}
        assert {item['model'] for item in rust_telemetry.values()} == {'stub-model'}
        cli_work = cli_projection['current_work']
        assert cli_work['state'] == 'completed'
        assert cli_work['work_id'] in {producer, consumer, milestone}
        assert projected[cli_work['work_id']]['state'] == cli_work['state']
    finally:
        if child.is_alive():
            child.kill()
        child.join(5)
        release.touch()
        runner.close()


def test_parallel_disjoint_native_workers_use_isolated_checkouts(tmp_path, monkeypatch):
    from test_harness_native import StubLLM, _run, final, reply, tool_call

    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'native-state'))
    store, intent, policy, first, dependent, milestone, source = fixture(tmp_path)
    second_path = store.root / 'other.py'
    second_path.write_text('assert False\n')
    git(store.root, 'add', 'other.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add native disjoint worker fixture')
    independent = store.add_work(intent, 'Update independent file')['work_id']
    policy['baseline'] = candidate(store.root)
    policy['tasks'] = {
        first: {'paths': ['source.py'], 'edit_seconds': 10, 'verify_seconds': 5},
        dependent: {'paths': ['source.py'], 'edit_seconds': 10, 'verify_seconds': 5},
        independent: {'paths': ['other.py'], 'edit_seconds': 10, 'verify_seconds': 5},
    }
    policy.update(inference_slots=2, verifier_slots=2)
    policy['window']['limit_units'] = 60

    executable = tmp_path / 'verify-disjoint-native'
    executable.write_text(f'''#!/bin/sh
set -eu
case "$1" in
  "{first}") grep -Fxq '    return "ready"' source.py ;;
  "{dependent}") grep -Fxq '    return "updated"' source.py ;;
  "{independent}") grep -Fxq 'assert independent_api()' other.py ;;
  *) exit 64 ;;
esac
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    barrier = threading.Barrier(2)
    native_calls = []
    call_lock = threading.Lock()
    checkouts = {}

    def execute(row, _config, _paused, checkout):
        checkouts[row['work_id']] = checkout
        if row['work_id'] in {first, independent}:
            assert barrier.wait(timeout=5) in (0, 1)
        if row['work_id'] == first:
            edit_call = tool_call('edit', {
                'path': 'source.py', 'oldString': 'original',
                'newString': 'def first_api():\n    return "ready"'}, 'first-edit')
        elif row['work_id'] == dependent:
            edit_call = tool_call('edit', {
                'path': 'source.py', 'oldString': 'return "ready"',
                'newString': 'return "updated"'}, 'dependent-edit')
        else:
            edit_call = tool_call('edit', {
                'path': 'other.py', 'oldString': 'assert False',
                'newString': 'assert independent_api()'}, 'independent-edit')
        with StubLLM([reply(edit_call), final('Applied the scoped change.')]) as stub:
            result = _run(stub, checkout, tmp_path / 'native-logs' / row['work_id'],
                          allowed_tools={'edit'}, transactional_edits=True)
        assert result['stopped'] == 'done' and result['exit_code'] == 0
        assert result['tool_calls'] == 1 and result['error'] is None
        with call_lock:
            native_calls.append((row['work_id'], result['model']))

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [str(executable), key], parked_verifier)
    try:
        # Separate the parallel producer phase from the dependent edit and
        # milestone. Each has the same bounded drive; the worker barrier above
        # still requires both independent edits to execute concurrently.
        drive(runner, lambda: {first, independent} <= {
            row['work_id'] for row in store.inspect(intent)['work'] if row['state'] == 'completed'})
        drive(runner, lambda: all(
            row['state'] == 'completed' for row in store.inspect(intent)['work']))
        assert {key for key, _model in native_calls} == {first, dependent, independent}
        assert {model for _key, model in native_calls} == {'stub-model'}
        assert checkouts[first] != checkouts[independent]
        assert (checkouts[first] / 'source.py').read_text() == 'def first_api():\n    return "ready"\n'
        assert (checkouts[independent] / 'other.py').read_text() == 'assert independent_api()\n'
        assert (checkouts[dependent] / 'source.py').read_text() == (
            'def first_api():\n    return "updated"\n')
        assert source.read_text() == 'original\n'
        assert second_path.read_text() == 'assert False\n'
        detail = store.inspect(intent)
        assert len(detail['attempts']) == 4 and len(detail['evidence']) == 3
        assert {row['work_id'] for row in detail['work']
                if row['state'] == 'completed'} == {first, dependent, independent, milestone}
    finally:
        runner.close()


def test_native_verifier_failure_keeps_dependent_consumer_gated(tmp_path):
    store, intent, policy, producer, consumer, _, source = fixture(tmp_path)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 5},
        consumer: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 5},
    }
    policy.update(inference_slots=1, verifier_slots=1)

    executable = tmp_path / 'verify-rejection'
    executable.write_text(f'''#!/bin/sh
set -eu
if [ "$1" = "{producer}" ]; then
  echo 'producer contract rejected'
  exit 1
fi
exit 64
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    attempted = []

    def execute(row, _config, _paused, checkout):
        attempted.append(row['work_id'])
        (checkout / 'source.py').write_text(row['title'] + '\\n')

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [str(executable), key], parked_verifier)
    try:
        drive(runner, lambda: store.inspect(intent)['work'][0]['state'] == 'failed')
        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        assert attempted == [producer]
        assert work[producer]['state'] == 'failed'
        assert work[consumer]['state'] == 'queued'
        assert consumer not in {row['work_id'] for row in detail['attempts']}
        assert len(detail['attempts']) == 1
        receipt, = detail['evidence']
        verdict = json.loads(receipt['detail'])
        process_receipt = parked_verifier.inspect(runner.job_dir, verdict['job_id'])
        assert verdict['status'] == 'failed'
        assert process_receipt['status'] == 'failed' and process_receipt['exit_code'] == 1
        assert 'producer contract rejected' in process_receipt['output']
        assert source.read_text() == 'original\n'
    finally:
        runner.close()


def test_native_verifier_pass_is_refused_after_candidate_drift(tmp_path):
    store, intent, policy, producer, consumer, _, source = fixture(tmp_path)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 2, 'verify_seconds': 10},
        consumer: {'paths': ['consumer.py'], 'edit_seconds': 2, 'verify_seconds': 10},
    }
    policy.update(inference_slots=1, verifier_slots=1)
    executable = tmp_path / 'verify-pinned-candidate'
    checked, release = tmp_path / 'candidate-checked', tmp_path / 'release-verifier'
    executable.write_text(f'''#!/bin/sh
set -eu
grep -Fxq 'Update first' source.py
touch "{checked}"
while [ ! -e "{release}" ]; do sleep 0.01; done
echo 'verified original candidate'
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    attempts = []

    def execute(row, _config, _paused, checkout):
        attempts.append(row['work_id'])
        if row['work_id'] == producer:
            (checkout / 'source.py').write_text('Update first\n')
        else:
            (checkout / 'consumer.py').write_text('consumer change\n')

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [str(executable), key], parked_verifier)
    try:
        drive(runner, lambda: bool(runner.events('parked')))
        parked = next(row for row in runner.events('parked') if row['work_id'] == producer)
        job_id = parked['attempt_id']
        deadline = time.monotonic() + 5
        while not checked.exists():
            assert time.monotonic() < deadline, 'verifier did not reach the pinned candidate'
            time.sleep(.01)
        receipt = parked_verifier.inspect(runner.job_dir, job_id)
        assert receipt['status'] == 'running' and receipt['started_ms'] is not None
        checkout = runner.checkout(job_id)
        (checkout / 'source.py').write_text('Drifted after verifier check\\n')
        release.touch()
        drive(runner, lambda: store.inspect(intent)['work'][0]['state'] == 'failed')

        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        process_receipt = parked_verifier.inspect(runner.job_dir, job_id)
        assert process_receipt['status'] == 'passed' and process_receipt['exit_code'] == 0
        assert attempts == [producer]
        assert work[producer]['state'] == 'failed'
        assert work[consumer]['state'] == 'queued'
        assert consumer not in {row['work_id'] for row in detail['attempts']}
        assert not detail['evidence']
        assert 'candidate, delta or policy has drifted' in detail['attempts'][0]['detail']
        assert source.read_text() == 'original\n'
    finally:
        release.touch()
        runner.close()


@pytest.mark.parametrize('revoke', [False, True])
def test_native_passed_verifier_receipt_requires_current_candidate_and_authority(tmp_path, monkeypatch, revoke):
    from test_harness_native import StubLLM, _run, final, reply, tool_call

    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path / 'native-state'))
    store, intent, policy, producer, consumer, _, source = fixture(tmp_path)
    consumer_file = store.root / 'consumer.py'
    consumer_file.write_text('assert False\n')
    git(store.root, 'add', 'consumer.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add stale native consumer fixture')
    policy['baseline'] = candidate(store.root)
    policy['tasks'] = {
        producer: {'paths': ['source.py'], 'edit_seconds': 10, 'verify_seconds': 10},
        consumer: {'paths': ['consumer.py'], 'edit_seconds': 10, 'verify_seconds': 10},
    }
    policy.update(inference_slots=1, verifier_slots=1)
    policy['window']['limit_units'] = 50
    executable = tmp_path / 'verify-native-candidate'
    checked, release = tmp_path / 'native-candidate-checked', tmp_path / 'release-native-candidate'
    launches = tmp_path / 'native-verifier-launches'
    executable.write_text(f'''#!/bin/sh
set -eu
printf '%s\\n' "$1" >> "{launches}"
if [ "$1" = "{producer}" ]; then
  grep -Fxq '    return "ready"' source.py
  touch "{checked}"
  while [ ! -e "{release}" ]; do sleep 0.01; done
fi
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()
    calls = []

    def execute(row, _config, _paused, checkout):
        if row['work_id'] == producer:
            edit_call = tool_call('edit', {
                'path': 'source.py', 'oldString': 'original',
                'newString': 'def native_api():\n    return "ready"'}, 'native-producer-edit')
        else:
            edit_call = tool_call('edit', {
                'path': 'consumer.py', 'oldString': 'assert False',
                'newString': 'assert native_api() == "ready"'}, 'native-consumer-edit')
        with StubLLM([reply(edit_call), final('Applied scoped change.')]) as stub:
            result = _run(stub, checkout, tmp_path / 'native-logs' / row['work_id'],
                          allowed_tools={'edit'}, transactional_edits=True)
        assert result['stopped'] == 'done' and result['exit_code'] == 0
        assert result['tool_calls'] == 1 and result['error'] is None
        calls.append(row['work_id'])

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [str(executable), key], parked_verifier)
    try:
        drive(runner, lambda: bool(runner.events('parked')))
        parked = next(row for row in runner.events('parked') if row['work_id'] == producer)
        attempt = parked['attempt_id']
        deadline = time.monotonic() + 5
        while not checked.exists():
            assert time.monotonic() < deadline, 'pinned verifier did not inspect native candidate'
            time.sleep(.01)
        release.touch()
        deadline = time.monotonic() + 5
        while (parked_verifier.inspect(runner.job_dir, attempt) or {}).get('status') == 'running':
            assert time.monotonic() < deadline, 'pinned verifier did not finish'
            time.sleep(.01)
        receipt = parked_verifier.inspect(runner.job_dir, attempt)
        assert receipt['status'] == 'passed' and receipt['exit_code'] == 0
        if revoke:
            dispatches_before_revoke = runner.events('verifier-dispatch')
            store.append_event(intent, 'project.runner.authorization', {'policy': 'replacement-policy'})
            revoked_cursor = store.inspect(intent)['cursor']
            with pytest.raises(ValueError, match='not been approved'):
                runner.tick()
            assert store.inspect(intent)['cursor'] == revoked_cursor, 'rejected tick must append no effects'
            assert len(runner.events('parked')) == 1
            assert runner.events('verifier-dispatch') == dispatches_before_revoke
        else:
            (runner.checkout(attempt) / 'source.py').write_text('Drifted after verifier pass\n')
            drive(runner, lambda: store.inspect(intent)['work'][0]['state'] == 'failed')
        detail = store.inspect(intent)
        work = {row['work_id']: row for row in detail['work']}
        assert calls == [producer]
        assert launches.read_text().splitlines() == [producer]
        assert work[producer]['state'] in ({'waiting', 'running'} if revoke else {'failed'})
        assert work[consumer]['state'] == 'queued'
        assert consumer not in {row['work_id'] for row in detail['attempts']}
        assert not detail['evidence']
        if not revoke:
            assert 'candidate, delta or policy has drifted' in detail['attempts'][0]['detail']
        assert source.read_text() == 'original\n' and consumer_file.read_text() == 'assert False\n'
    finally:
        release.touch()
        runner.close()


def test_dependency_order_serializes_overlapping_split_writers(tmp_path):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=2, verifier_slots=1)
    jobs = Jobs()
    paths = {}
    observed = {}
    dependent_written = threading.Event()

    def execute(row, _config, _paused, checkout):
        paths[row['work_id']] = checkout
        observed[row['work_id']] = (checkout / source.name).read_text()
        if row['work_id'] == dependent:
            work = {item['work_id']: item for item in store.inspect(intent)['work']}
            assert work[first]['state'] == 'completed'
            assert (checkout / source.name).read_text() == 'Update first\n'
        (checkout / source.name).write_text(row['title'] + '\n')
        if row['work_id'] == dependent:
            dependent_written.set()

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: first in paths and bool(jobs.launches))
        first_attempt = jobs.launches[0][0]
        assert dependent not in paths
        assert (paths[first] / source.name).read_text() == 'Update first\n'

        jobs.finish(first_attempt)
        drive(runner, dependent_written.is_set)
        assert observed[dependent] == 'Update first\n'
        assert (paths[dependent] / source.name).read_text() == 'Update second\n'
        attempts = store.inspect(intent)['attempts']
        first_row = next(row for row in attempts if row['attempt_id'] == first_attempt)
        dependent_rows = [row for row in attempts if row['work_id'] == dependent]
        assert first_row['outcome'] == 'succeeded'
        assert len(dependent_rows) == 1
    finally:
        runner.close()


def test_parallel_disjoint_workers_use_isolated_checkouts(tmp_path):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    second_path = store.root / 'other.py'
    second_path.write_text('other baseline\n')
    git(store.root, 'add', 'other.py')
    git(store.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '-qm', 'add disjoint worker fixture path')
    independent = store.add_work(intent, 'Update independent file')['work_id']
    policy['baseline'] = candidate(store.root)
    policy['tasks'][first] = {**policy['tasks'][first], 'paths': ['source.py']}
    policy['tasks'][independent] = {**policy['tasks'][first], 'paths': ['other.py']}
    policy.update(inference_slots=2, verifier_slots=1)
    jobs = Jobs()
    lock = threading.Lock()
    both_started = threading.Event()
    started = set()
    checkouts = {}

    def execute(row, _config, _paused, checkout):
        with lock:
            started.add(row['work_id'])
            checkouts[row['work_id']] = checkout
            if len(started) == 2:
                both_started.set()
        assert both_started.wait(5), 'independent tasks did not execute concurrently'
        path = 'source.py' if row['work_id'] == first else 'other.py'
        (checkout / path).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(
        store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(runner.events('parked')) == 2)
        assert started == {first, independent}
        assert checkouts[first] != checkouts[independent]
        assert checkouts[first] / 'source.py' != checkouts[independent] / 'other.py'
        assert source.read_text() == 'original\n'
        assert second_path.read_text() == 'other baseline\n'
        assert len(jobs.launches) == 1
        assert len(store.inspect(intent)['attempts']) == 2
    finally:
        runner.close()


def test_split_keeps_dispatching_with_full_verifier_queue_and_honors_pause(tmp_path):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    independents = [store.add_work(intent, f'Independent {n}')['work_id'] for n in range(3)]
    policy['tasks'].update({key: policy['tasks'][first] for key in independents})
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, _config, _paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(runner.events('parked')) == 4)
        assert len(jobs.launches) == 1
        runner.control('pause')
        jobs.finish(jobs.launches[0][0])
        assert runner.tick() == 'paused'
        assert len(jobs.launches) == 1
        detail = store.inspect(intent)
        assert not detail['evidence']
        assert not any(a['work_id'] == dependent for a in detail['attempts'])
        runner.control('resume')
        drive(runner, lambda: len(jobs.launches) == 2)
        assert store.inspect(intent)['evidence']
    finally:
        runner.close()


@pytest.mark.parametrize(('inference_slots', 'verifier_slots'), [(2, 3), (4, 1)])
def test_split_honors_multiple_slots_per_phase(tmp_path, inference_slots, verifier_slots):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    independents = [store.add_work(intent, f'Peer {n}')['work_id'] for n in range(4)]
    policy['tasks'].update({key: policy['tasks'][first] for key in independents})
    policy.update(inference_slots=inference_slots, verifier_slots=verifier_slots)
    jobs = Jobs()
    lock = threading.Lock()
    release = threading.Event()
    running = set()
    high_water = 0

    def execute(row, _config, _paused, checkout):
        nonlocal high_water
        with lock:
            running.add(row['work_id'])
            high_water = max(high_water, len(running))
        assert release.wait(10)
        (checkout / source.name).write_text(row['title'] + '\n')
        with lock:
            running.remove(row['work_id'])

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: high_water == inference_slots)
        assert len(store.inspect(intent)['attempts']) == inference_slots
        release.set()
        drive(runner, lambda: len(runner.events('parked')) == 5)
        assert high_water == inference_slots and len(jobs.launches) == verifier_slots
        while len(jobs.launches) < 5:
            previous = len(jobs.launches)
            key = next(key for key, row in jobs.receipts.items() if row['status'] == 'running')
            jobs.finish(key)
            drive(runner, lambda: len(jobs.launches) > previous)
            assert len(jobs.launches) == previous + 1
            assert sum(row['status'] == 'running' for row in jobs.receipts.values()) == verifier_slots
    finally:
        release.set()
        runner.close()


def test_native_split_recovery_across_controller_sigkill(tmp_path):
    store, intent, policy, first, dependent, milestone, source = fixture(tmp_path)
    independent = store.add_work(intent, 'Independent')['work_id']
    policy['tasks'][independent] = policy['tasks'][first]
    policy.update(inference_slots=1, verifier_slots=1)
    for key in policy['tasks']:
        policy['tasks'][key] = {**policy['tasks'][key], 'verify_seconds': 15}
    policy['window']['limit_units'] = 60
    executable = tmp_path / 'verify'
    launches, edits, release = (tmp_path / name for name in ('launches', 'edits', 'release'))
    executable.write_text(f'''#!/bin/sh
set -eu
printf '%s\n' "$1" >> "{launches}"
if [ "$1" = "{first}" ]; then
  while [ ! -e "{release}" ]; do sleep 0.02; done
  test "$(cat source.py)" = 'Update first'
fi
cat source.py
''')
    executable.chmod(0o700)
    policy['verify_sha256'] = hashlib.sha256(executable.read_bytes()).hexdigest()

    def execute(row, _config, _paused, checkout):
        if row['work_id'] == dependent:
            assert (checkout / source.name).read_text() == 'Update first\n'
        with edits.open('a') as stream:
            stream.write(row['work_id'] + '\n')
        (checkout / source.name).write_text(row['title'] + '\n')

    def runner():
        return SplitProjectRunner(store, intent, policy, execute,
                                  lambda key: [str(executable), key], parked_verifier)

    def controller():
        active = runner()
        try:
            while active.tick() == 'waiting':
                time.sleep(.025)
        finally:
            active.close()

    child = multiprocessing.get_context('fork').Process(target=controller)
    child.start()
    observer = runner()
    try:
        deadline = time.monotonic() + 10
        while len(observer.events('parked')) < 2 or not launches.exists():
            assert child.is_alive() and time.monotonic() < deadline
            time.sleep(.025)
        by_work = {a['work_id']: a for a in store.inspect(intent)['attempts']}
        key = by_work[first]['attempt_id']
        assert set(by_work) == {first, independent}
        before = parked_verifier.inspect(observer.job_dir, key)
        assert before['status'] == 'running' and before['started_ms'] is not None
        assert launches.read_text().splitlines() == [first]
        child.kill()
        child.join(5)
        assert child.exitcode == -9
        pending = observer.reconcile_pending()
        assert pending['still_running'] == [key]
        assert pending['awaiting_dispatch'] == [by_work[independent]['attempt_id']]
        assert observer.tick() == 'waiting'
        assert parked_verifier.inspect(observer.job_dir, key) == before
        assert set(a['work_id'] for a in store.inspect(intent)['attempts']) == {first, independent}
        release.touch()
        deadline = time.monotonic() + 10
        while parked_verifier.inspect(observer.job_dir, key)['status'] == 'running':
            assert time.monotonic() < deadline
            time.sleep(.025)
        assert observer.reconcile_pending()['reconciled'] == [key]
        assert observer.reconcile_pending()['reconciled'] == []
        assert launches.read_text().splitlines() == [first]
        drive(observer, lambda: all(w['state'] == 'completed' for w in store.inspect(intent)['work']))
        detail = store.inspect(intent)
        assert len(detail['attempts']) == 4
        assert sorted(edits.read_text().splitlines()) == sorted([first, independent, dependent])
        assert sorted(launches.read_text().splitlines()) == sorted([first, independent, dependent])
        a = {row['work_id']: row for row in detail['attempts']}
        assert a[first]['attempt_id'] == key and a[independent]['attempt_id'] == by_work[independent]['attempt_id']
        assert a[first]['finished_at'] <= a[dependent]['started_at'] and a[milestone]['outcome'] == 'succeeded'
        receipt = next(json.loads(row['detail']) for row in detail['evidence'] if key in row['refs'])
        assert receipt['status'] == 'passed' and receipt['verification_ms'] > 0
        assert source.read_text() == 'original\n'
    finally:
        if child.is_alive():
            child.kill()
        child.join(5)
        release.touch()
        observer.close()


@pytest.mark.parametrize('lost', ['claim', 'ignored-bytes'])
def test_split_fails_closed_after_dispatch_loss_or_candidate_drift(tmp_path, lost):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, _config, _paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    # Ignore a file without changing tracked baseline bytes.
    (store.root / '.git/info/exclude').write_text('surprise\n')
    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: bool(jobs.launches))
        job_id = jobs.launches[0][0]
    finally:
        runner.close()
    if lost == 'claim':
        del jobs.receipts[job_id]
    else:
        (runner.checkout(job_id) / 'surprise').write_text('unexpected verifier input')
        jobs.finish(job_id)
    resumed = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        assert resumed.tick().startswith('blocked:')
        attempt, = store.inspect(intent)['attempts']
        assert attempt['work_id'] == first and attempt['outcome'] == 'failed'
        assert dependent not in {r['work_id'] for r in store.ready_work(intent)['items']}
        assert len(jobs.launches) == 1
    finally:
        resumed.close()


def test_split_refuses_passed_verifier_receipt_after_candidate_changes(tmp_path):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, _config, _paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: bool(jobs.launches))
        job_id = jobs.launches[0][0]
        checkout = runner.checkout(job_id)
        assert jobs.receipts[job_id]['status'] == 'running'
        (checkout / source.name).write_text('modified after verifier launch\n')
        jobs.finish(job_id, 'passed')
        assert runner.tick().startswith('blocked:')
        detail = store.inspect(intent)
        attempt, = detail['attempts']
        assert attempt['work_id'] == first and attempt['outcome'] == 'failed'
        assert not detail['evidence']
        assert dependent not in {row['work_id'] for row in store.ready_work(intent)['items']}
        assert len(jobs.launches) == 1
    finally:
        runner.close()


def test_split_resumes_between_evidence_and_attempt_finish(tmp_path, monkeypatch):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, _config, _paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    def runner():
        return SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)

    original = runner()
    try:
        drive(original, lambda: bool(jobs.launches))
        key = jobs.launches[0][0]
        jobs.finish(key)

        def interrupt(*_args, **_kwargs):
            raise SystemExit('controller interrupted after recording the receipt')

        monkeypatch.setattr(original, 'finish', interrupt)
        with pytest.raises(SystemExit, match='after recording'):
            original.tick()
        interrupted = store.inspect(intent)
        receipt, = interrupted['evidence']
        attempt, = interrupted['attempts']
        assert attempt['attempt_id'] == key and attempt['state'] == 'running'
        assert dependent not in {row['work_id'] for row in store.ready_work(intent)['items']}
    finally:
        original.close()
    replacement = runner()
    try:
        assert replacement.tick() == 'waiting'
        resumed = store.inspect(intent)
        assert resumed['evidence'] == [receipt]
        assert len(jobs.launches) == 1
        by_work = {row['work_id']: row for row in resumed['attempts']}
        assert by_work[first]['attempt_id'] == key and by_work[first]['outcome'] == 'succeeded'
        assert by_work[first]['finished_at'] <= by_work[dependent]['started_at']
    finally:
        replacement.close()


def test_split_does_not_relaunch_after_dispatch_before_job_claim(tmp_path, monkeypatch):
    store, intent, policy, first, dependent, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, _config, _paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    def runner():
        return SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)

    original = runner()
    try:
        def interrupt(*_args, **_kwargs):
            raise SystemExit('interrupted before job claim')

        with monkeypatch.context() as patch:
            patch.setattr(jobs, 'launch', interrupt)
            with pytest.raises(SystemExit, match='before job claim'):
                drive(original, lambda: False)
        parked, = original.events('parked')
        dispatch, = original.events('verifier-dispatch')
        assert dispatch['attempt_id'] == parked['attempt_id']
        assert not jobs.receipts
    finally:
        original.close()

    replacement = runner()
    try:
        assert replacement.tick().startswith('blocked:')
        detail = store.inspect(intent)
        attempt, = detail['attempts']
        receipt, = detail['evidence']
        assert attempt['work_id'] == first and attempt['outcome'] == 'failed'
        assert json.loads(receipt['detail'])['status'] == 'unknown'
        assert not jobs.launches
        assert dependent not in {row['work_id'] for row in store.ready_work(intent)['items']}
    finally:
        replacement.close()
