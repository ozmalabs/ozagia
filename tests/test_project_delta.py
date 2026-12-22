import pytest
import json
from test_project_runner import fixture
from test_split_project_runner import Jobs, drive
from ozagia.harness.project_runner import ProjectRunner
from ozagia.harness.split_project_runner import SplitProjectRunner
from ozagia.integrations.ozma.project_delta import sync


def test_cli_delta_never_repairs_a_torn_journal(tmp_path, capsys):
    from ozagia import outcomes_cli

    store, intent, *_ = fixture(tmp_path)
    args = [
        'delta',
        intent,
        '--root',
        str(store.root),
        '--state-dir',
        str(store.directory),
        '--json',
    ]
    assert outcomes_cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)['point'] == store.delta_head(intent)
    broken = store.journal.read_bytes() + b'{"incomplete":'
    store.journal.write_bytes(broken)
    assert outcomes_cli.main(args) != 0
    assert store.journal.read_bytes() == broken


def approve(runner):
    from ozagia.integrations.ozma.project_delta import fingerprint, definition

    pin = fingerprint(definition(runner, runner.store.inspect(runner.intent)))
    runner.log('authorization', {'policy': runner.policy['policy_id'], 'delta_definition': pin})
    return sync(runner)


def test_project_history_rebuild_and_commit_boundary(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import outcome_delta
    from ozagia.integrations.ozma._delta.delta_ledger import Ledger

    store, intent, *_ = fixture(tmp_path)
    db = store.directory / 'ozmadelta.sqlite3'
    assert db.exists() and db.stat().st_mode & 0o077 == 0
    first = store.delta_head()
    with monkeypatch.context() as m:

        def unavailable(*_, **kwargs):
            raise OSError('unavailable')

        m.setattr(outcome_delta, 'project', unavailable)
        store.add_work(intent, 'Recover without repeating work')
    end = store.delta_head()
    assert end in Ledger(db).impact(first)
    db.unlink()
    assert store.delta_head() == end
    assert len(Ledger(db).feed()) == store.inspect(intent)['cursor']


def test_serial_restart_and_integrity(tmp_path):
    store, intent, policy, first, second, milestone, source = fixture(tmp_path)

    def execute(row, *_):
        source.write_text(row['title'] + '\n')

    runner = ProjectRunner(store, intent, policy, execute, lambda *_: (0, 'ok'))
    baseline = sync(runner)
    assert runner.events('delta-binding')[0]['definition'] == baseline['definition']
    assert baseline['ready'] == [first]
    assert set(baseline['trace']['resources']) >= {'@objective', first, second, milestone}
    assert runner.tick() == 'advanced'
    progress = sync(runner)
    assert store.inspect(intent)['attempts'][0]['baseline_ref'] == baseline['baseline']
    assert progress['ready'] == [second] and list(progress['results']) == [first]
    assert progress == sync(ProjectRunner(store, intent, policy, execute, None))
    assert runner.tick() == 'advanced'
    assert runner.tick() == 'complete'
    final = sync(runner)
    assert set(final['results']) == {first, second, milestone}
    (store.directory / 'ozmadelta.sqlite3').unlink()
    assert sync(runner) == final
    next(runner.artifacts.glob('*.log')).write_text('changed')
    with pytest.raises(ValueError, match='artifact'):
        sync(runner)
    with pytest.raises(ValueError, match='artifact'):
        sync(runner)
    from ozagia.integrations.ozma._delta.delta_ledger import Ledger
    ledger = Ledger(store.directory / 'ozmadelta.sqlite3')
    event, = [r for r in ledger.feed(limit=1000) if r['kind'] == 'maintenance/1']
    assert event['ref']['passed'] is False
    assert ledger.impact(event['point'])


def test_failed_verification_and_policy_change(tmp_path):
    store, intent, policy, first, second, _, source = fixture(tmp_path)
    runner = ProjectRunner(
        store, intent, policy, lambda *_: source.write_text('changed\n'), lambda *_: (1, 'failed')
    )
    approve(runner)
    policy['tasks'][first]['edit_seconds'] += 1
    with pytest.raises(ValueError, match='definition'):
        runner.tick()
    assert not store.inspect(intent)['attempts']
    policy['tasks'][first]['edit_seconds'] -= 1
    assert runner.tick() == 'advanced'
    report = sync(runner)
    assert report['attempts'] and not report['results'] and not report['ready']
    incident, = report['incidents'].values()
    assert incident['status'] == 'violated' and incident['requeue'] is None
    assert sync(runner)['incidents'] == report['incidents']
    assert report['states'][first] == 'failed' and report['states'][second] == 'queued'


def test_split_verified_checkouts(tmp_path):
    store, intent, policy, first, second, milestone, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, config, paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        approve(runner)
        for count in (1, 2):
            drive(runner, lambda: len(jobs.launches) == count)
            jobs.finish(jobs.launches[-1][0])
        assert runner.tick() == 'complete'
        assert set(sync(runner)['results']) == {first, second, milestone}
        runner.delta(jobs.launches[0][0]).write_bytes(b'wrong')
        with pytest.raises(ValueError, match='drifted'):
            sync(runner)
    finally:
        runner.close()


def test_terminal_workers_pin_intent_history(tmp_path):
    from ozagia.core.outcomes import OutcomeStore
    from ozagia.harness.coordinator import Assignment
    from ozagia.harness.coordinator_admission import Admission
    from ozagia.integrations.ozma._delta.delta_ledger import Ledger

    store = OutcomeStore(tmp_path, state_dir=tmp_path / 'state')
    key = store.submit_intent('Inspect a fixture')['intent_id']
    initial = store.delta_head(key)
    store.submit_intent('Other work')
    assert store.delta_head(key) == initial != store.delta_head()
    admission = Admission(store, key, store.inspect(key)['intent']['revision_hash'])
    assignment = Assignment('Inspect', 'Read only', 2)
    attempt = admission.start('worker', assignment, 'investigation')
    admission.finish(attempt, assignment, 'Reported')
    baseline = store.inspect(key)['attempts'][0]['baseline_ref']
    history = Ledger(store.directory / 'ozmadelta.sqlite3')
    assert baseline in history.impact(initial)
    assert store.delta_head(key) in history.impact(baseline)


def test_project_cli_rebuilds_without_live_access(tmp_path, monkeypatch, capsys):
    from ozagia.harness import project_runner
    store, intent, policy, first, _, milestone, _ = fixture(tmp_path)
    policy['intent'] = intent
    monkeypatch.delenv('OZAGIA_EVAL_LIVE', raising=False)
    monkeypatch.setattr(project_runner, 'OutcomeStore', lambda *args, **kwargs: store)
    monkeypatch.setattr(project_runner, 'load_policy', lambda *_: policy)
    monkeypatch.setattr(project_runner.signal, 'signal', lambda *_: None)
    monkeypatch.chdir(tmp_path)
    assert project_runner.main(['delta', '--root', str(store.root), '--policy', 'policy']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['ready'] == [first]
    assert report['schedule']['order'][-1] == milestone
    assert not store.inspect(intent)['attempts']
