from concurrent.futures import Future
import selectors

import pytest

from ozagia.harness.split_project_runner import SplitProjectRunner
from test_project_runner import fixture
from test_split_project_runner import Jobs, drive


def test_completion_wakes_once_and_shutdown_releases_descriptors(tmp_path, monkeypatch):
    store, intent, policy, *_ = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    runner = SplitProjectRunner(store, intent, policy, None, None, Jobs())
    future = Future()
    runner._notify_on_completion(future)
    endpoints = runner._notification
    original = selectors.DefaultSelector.select
    ready = []

    def observe(selector, timeout):
        events = original(selector, 0)
        ready.append([event.fileobj for event, _ in events])
        return events

    monkeypatch.setattr(selectors.DefaultSelector, 'select', observe)
    try:
        future.set_result(None)
        runner.wait_for_activity()
        runner.wait_for_activity()
        assert endpoints[0] in ready[0] and endpoints[0] not in ready[1]
        with pytest.raises(ValueError):
            runner.wait_for_activity(float('inf'))
    finally:
        runner.close()
    assert all(endpoint.fileno() == -1 for endpoint in endpoints)


@pytest.mark.parametrize('when', ['before', 'during'])
def test_receipt_publication_during_wait_setup(tmp_path, monkeypatch, when):
    store, intent, policy, *_, source = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    jobs = Jobs()

    def execute(row, config, paused, checkout):
        (checkout / source.name).write_text(row['title'] + '\n')

    runner = SplitProjectRunner(store, intent, policy, execute, lambda key: [key], jobs)
    try:
        drive(runner, lambda: len(jobs.launches) == 1)
        key = jobs.launches[0][0]
        receipt = runner.job_dir / key / 'receipt.json'
        receipt.parent.mkdir(parents=True, exist_ok=True)
        if when == 'before':
            receipt.write_text('{}')
        else:
            from ozagia import studio_watch
            original = studio_watch.JournalWatch

            def publish(path):
                watcher = original(path)
                if path == receipt:
                    receipt.write_text('{}')
                return watcher

            monkeypatch.setattr(studio_watch, 'JournalWatch', publish)
        monkeypatch.setattr(selectors.DefaultSelector, 'select', lambda *_: pytest.fail('lost wake'))
        runner.wait_for_activity()
        assert store.inspect(intent)['attempts'][0]['state'] == 'running'
        assert len(jobs.launches) == 1
    finally:
        runner.close()


def test_journal_wake_and_paused_fallback(tmp_path, monkeypatch):
    from ozagia import studio_watch
    store, intent, policy, *_ = fixture(tmp_path)
    policy.update(inference_slots=1, verifier_slots=1)
    runner = SplitProjectRunner(store, intent, policy, None, None, Jobs())
    original = selectors.DefaultSelector.select
    waits = []

    def select(selector, timeout):
        waits.append(timeout)
        if selector.get_map():
            runner.control('pause')
            assert original(selector, timeout)
        return []

    monkeypatch.setattr(selectors.DefaultSelector, 'select', select)
    try:
        runner.wait_for_activity()
        runner.control('pause')
        runner.wait_for_activity()
        assert len(waits) == 1
        runner.control('resume')
        monkeypatch.setattr(studio_watch.JournalWatch, 'event_driven', False)
        runner.wait_for_activity()
        assert waits[-1] == .2
    finally:
        runner.close()
