import json

import pytest

from ozagia.harness import project_runner
from test_project_runner import fixture


def invoke(monkeypatch, store, policy, intent):
    monkeypatch.setattr(project_runner, 'OutcomeStore', lambda *args, **kwargs: store)
    policy['intent'] = intent
    monkeypatch.setattr(project_runner, 'load_policy', lambda *_: policy)
    monkeypatch.setattr(project_runner.signal, 'signal', lambda *_: None)
    return project_runner.main(['reconcile-pending', '--root', str(store.root), '--policy', 'policy'])


def test_reconcile_pending_is_split_only_and_prints_runner_report(tmp_path, monkeypatch, capsys):
    store, intent, policy, *_ = fixture(tmp_path)
    policy.update(intent=intent, inference_slots=1, verifier_slots=1)
    monkeypatch.chdir(tmp_path)
    called = []

    class Runner:
        def __init__(self, *_):
            pass

        def reconcile_pending(self):
            called.append(True)
            return {'status': 'reconciled', 'paused': False, 'reconciled': [],
                    'requires_review': [], 'still_running': [], 'awaiting_dispatch': []}

    from ozagia.harness import split_project_runner
    monkeypatch.setattr(split_project_runner, 'SplitProjectRunner', Runner)
    assert invoke(monkeypatch, store, policy, intent) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'reconciled'
    assert called == [True]


def test_reconcile_pending_rejects_serial_policy(tmp_path, monkeypatch):
    store, intent, policy, *_ = fixture(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match='split policy'):
        invoke(monkeypatch, store, policy, intent)


def test_reconcile_pending_obeys_exclusive_controller_lock(tmp_path, monkeypatch):
    import fcntl

    store, intent, policy, *_ = fixture(tmp_path)
    policy.update(intent=intent, inference_slots=1, verifier_slots=1)
    monkeypatch.chdir(tmp_path)
    store.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (store.directory / 'project-runner.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            invoke(monkeypatch, store, policy, intent)

