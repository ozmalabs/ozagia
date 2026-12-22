import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.harness.project_runner import ACTOR
from ozagia.harness.split_project_runner import SplitProjectRunner
from test_project_runner import fixture
from test_split_project_runner import Jobs, drive


@pytest.mark.parametrize('case', ['passed', 'failed', 'missing', 'drift', 'unfinished', 'unknown'])
def test_reconcile_after_restart(tmp_path, monkeypatch, case):
    store, intent, policy, first, _, _, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, config, paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(jobs.launches) == 1)
        key = jobs.launches[0][0]
    finally:
        runner.close()

    def forbidden(*args, **kwargs):
        pytest.fail('Unexpected dispatch or repair')

    store = OutcomeStore(store.root, state_dir=store.directory, actor=ACTOR)
    runner = SplitProjectRunner(store, intent, policy, forbidden, forbidden, jobs)
    for name in ('claim', 'queue_repairs', 'complete_milestone'):
        monkeypatch.setattr(runner, name, forbidden)
    monkeypatch.setattr(jobs, 'launch', forbidden)
    try:
        assert runner.reconcile_pending()['still_running'] == [key]
        jobs.finish(key, 'failed' if case == 'failed' else 'passed')
        runner.control('pause')
        assert runner.reconcile_pending()['paused']
        assert store.inspect(intent)['attempts'][0]['state'] == 'running'
        runner.control('resume')
        if case == 'missing':
            del jobs.receipts[key]
        if case == 'unknown':
            jobs.receipts[key]['status'] = 'unknown'
        if case == 'drift':
            (runner.checkout(key) / source.name).write_text('unexpected')
        if case == 'unfinished':
            monkeypatch.setattr(runner, 'finish', lambda *args: None)
        result = runner.reconcile_pending()
        assert result['reconciled'] == ([key] if case == 'passed' else [])
        assert bool(result['requires_review']) == (case != 'passed')
        assert not runner.reconcile_pending()['reconciled']
        detail = store.inspect(intent)
        assert [a['work_id'] for a in detail['attempts']] == [first]
        assert len(detail['evidence']) <= 1
        if case in {'unknown', 'missing'}:
            assert not detail['evidence'] and detail['attempts'][0]['state'] == 'running'
    finally:
        runner.close()
