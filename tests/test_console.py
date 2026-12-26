"""Tests for the loopback-only project console and journal operations."""
from __future__ import annotations

import http.client
import json
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlencode

import pytest

from ozagia import console
from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    return root


@pytest.fixture()
def server(repo: Path):
    instance = console.create_server(repo, port=0)
    thread = threading.Thread(
        target=instance.serve_forever,
        kwargs={"poll_interval": 0.01},
        daemon=True,
    )
    thread.start()
    try:
        yield instance
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


def _request(server: console.ConsoleServer, path: str, *,
             method: str = "GET", headers: dict[str, str] | None = None,
             body: bytes | None = None) -> tuple[int, dict[str, str], bytes]:
    host = server.server_address[0]
    if host == "::1":
        host = "::1"
    connection = http.client.HTTPConnection(host, server.port, timeout=5)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = response.read()
        result = response.status, dict(response.getheaders()), payload
    finally:
        connection.close()
    return result


def _json(body: bytes) -> object:
    return json.loads(body.decode("utf-8"))


def _token_path(server: console.ConsoleServer, path: str) -> str:
    separator = "&" if "?" in path else "?"
    return path + separator + urlencode({"token": server.state.token})


def _auth(server: console.ConsoleServer) -> dict[str, str]:
    return {"Cookie": f"{console.COOKIE_NAME}={server.state.token}"}


@pytest.mark.parametrize("scope", ["approved", "other", "missing", "malformed", "foreign", "unlinked"])
def test_runner_window_follows_approval_and_revision(repo, tmp_path, scope):
    import time

    from ozagia.core.outcomes.quota import MAX_SNAPSHOT_AGE_MS, admit_work
    from ozagia.harness.runner_activity import runner_activity

    store = OutcomeStore(repo, state_dir=tmp_path / "window", actor="local-project-runner")
    intent = store.submit_intent("Prepare report")["intent_id"]
    if scope == "unlinked":
        store.link_project(intent, "demo", link_id="original")
    project = {"foreign": "elsewhere", "unlinked": "demo"}.get(scope)
    work = store.add_work(intent, "Draft report", project_ref=project)["work_id"]
    other = store.add_work(intent, "Other")["work_id"]
    approval = {"policy": "policy", "milestone": other}
    if scope in {"approved", "foreign", "unlinked"}:
        approval["tasks"] = [work]
    elif scope == "other":
        approval.update(tasks=[other], milestone=work)
    elif scope == "malformed":
        approval["tasks"] = [work, None]
    store.append_event(intent, "project.runner.authorization", approval)
    now = time.time_ns() // 1_000_000
    window = {"window_id": "demo-window", "starts_at_ms": now - 1000, "ends_at_ms": now + 60000,
              "observed_at_ms": now, "limit_units": 20, "consumed_units": 0, "uncertainty_units": 0,
              "settled_units_included": 0, "source_ref": "operator", "unit": "runner-seconds",
              "mode": "hard", "enforcement": "local_admission"}
    admit_work(store, intent, work, "demo-reservation", 1, unit="runner-seconds", windows=[window],
               required_window_ids=["demo-window"], now_ms=now)
    store.start_attempt(intent, work, worker_ref="local-project-runner", lease_generation=1,
                        assignment_ref="policy", quota_reservation_id="demo-reservation")
    if scope == "unlinked":
        assert runner_activity(store, "demo")["runs"][0]["admission_window"] is not None
        store.unlink_project(intent, "original")
        store.link_project(intent, "demo", link_id="replacement")
    run, = runner_activity(store, "demo")["runs"]
    if scope != "approved":
        assert run["admission_window"] is None
        return
    assert run["admission_window"] == {"starts_at_ms": now - 1000, "ends_at_ms": now + 60000,
                                       "observed_at_ms": now, "fresh_until_ms": now + MAX_SNAPSHOT_AGE_MS}
    store.revise_intent(intent, "Revised report")
    assert runner_activity(store, "demo")["runs"][0]["admission_window"] is None
    store.append_event(intent, "project.runner.authorization", {**approval, "policy": "renewed"})
    assert runner_activity(store, "demo")["runs"][0]["admission_window"] is None


def test_runner_preview_distinguishes_claims_dependencies_and_scope(repo, tmp_path):
    from ozagia.harness.runner_activity import runner_activity

    store = OutcomeStore(repo, state_dir=tmp_path / 'preview', actor='local-project-runner')
    goal = store.submit_intent('Prepare the guide')['intent_id']
    first = store.add_work(goal, 'Draft')['work_id']
    second = store.add_work(goal, 'Proofread', depends_on=[first])['work_id']
    claimed = store.add_work(goal, 'Index')['work_id']
    milestone = store.add_work(goal, 'Review')['work_id']
    foreign = store.add_work(goal, 'Different project', project_ref='other')['work_id']
    store.add_work(goal, 'Unapproved')
    approval = {'policy': 'guide', 'tasks': [first, second, claimed, foreign], 'milestone': milestone}
    store.append_event(goal, 'project.runner.authorization', approval)
    store.queue_attempt(goal, claimed, worker_ref='other-worker')

    def preview():
        before = store.journal.read_bytes()
        run, = runner_activity(store, 'demo')['runs']
        assert store.journal.read_bytes() == before
        return {item['title']: item['prerequisites'] for item in run['work']}

    assert preview() == {'Draft': 'clear', 'Proofread': 'dependencies', 'Index': 'claimed',
                         'Review': 'milestone', 'Different project': 'scope'}
    store.finish_attempt(goal, store.start_attempt(goal, first)['attempt_id'], 'succeeded')
    assert preview()['Proofread'] == 'clear'
    store.append_event(goal, 'project.runner.control', {'action': 'pause', 'policy': 'guide'})
    store.append_event(goal, 'project.runner.authorization', {**approval, 'policy': 'renewed'})
    assert runner_activity(store, 'demo')['runs'][0]['paused'] is True
    store.append_event(goal, 'project.runner.control', {'action': 'resume', 'policy': 'renewed'})
    assert runner_activity(store, 'demo')['runs'][0]['paused'] is False
    store.revise_intent(goal, 'Prepare an updated guide')
    assert 'clear' not in preview().values()
    for malformed in ({'tasks': [first]}, {'policy': 'p', 'tasks': [first, 'unknown']}, {'policy': 'p'}):
        store.append_event(goal, 'project.runner.authorization', malformed)
        assert set(preview().values()) == {'unknown'}


@pytest.mark.parametrize('relink', [False, True])
def test_runner_preview_requires_the_original_project_link(repo, tmp_path, relink):
    from ozagia.harness.runner_activity import runner_activity

    store = OutcomeStore(repo, state_dir=tmp_path / 'scope', actor='local-project-runner')
    goal = store.submit_intent('Prepare the guide')['intent_id']
    store.link_project(goal, 'demo', link_id='original')
    task = store.add_work(goal, 'Draft', project_ref='demo', project_link_id='original')['work_id']
    store.append_event(goal, 'project.runner.authorization', {'policy': 'guide', 'tasks': [task]})

    def reason():
        before = store.journal.read_bytes()
        run, = runner_activity(store, 'demo', observe_controller=False)['runs']
        assert store.journal.read_bytes() == before
        row, = run['work']
        return row['prerequisites']

    assert reason() == 'clear'
    store.unlink_project(goal, 'original')
    if relink:
        store.link_project(goal, 'demo', link_id='replacement')
    assert reason() == 'scope'


def test_runner_status_does_not_carry_completion_across_goal_revisions(repo, tmp_path):
    from ozagia.harness.runner_activity import runner_activity

    store = OutcomeStore(repo, state_dir=tmp_path / 'revision', actor='local-project-runner')
    goal = store.submit_intent('Draft the guide')['intent_id']
    task = store.add_work(goal, 'Draft')['work_id']
    store.append_event(goal, 'project.runner.authorization', {'policy': 'draft', 'tasks': [task]})
    attempt = store.start_attempt(goal, task, worker_ref='local-project-runner', assignment_ref='draft')
    store.finish_attempt(goal, attempt['attempt_id'], 'succeeded')
    store.append_event(goal, 'project.runner.status', {'status': 'complete'})

    def report():
        before = store.journal.read_bytes()
        run, = runner_activity(store, 'demo', observe_controller=False)['runs']
        assert store.journal.read_bytes() == before
        return run

    assert report()['last_status'] == 'complete'
    store.revise_intent(goal, 'Translate the guide')
    revised = report()
    assert revised['objective_changed'] is True
    assert revised['work'][0]['state'] == 'completed'
    assert revised['work'][0]['prerequisites'] == 'revision'
    assert revised['last_status'] is None and revised['last_status_at'] is None
    new_task = store.add_work(goal, 'Translate')['work_id']
    store.append_event(goal, 'project.runner.authorization', {'policy': 'new', 'tasks': [new_task]})
    store.append_event(goal, 'project.runner.status', {'status': 'controller started'})
    current = report()
    assert current['last_status'] == 'controller started' and current['last_status_at'] is not None


def test_runner_report_keeps_failed_work_when_truncated(repo, tmp_path, monkeypatch):
    from ozagia.harness import runner_activity

    monkeypatch.setattr(runner_activity, "WORK_LIMIT", 1)
    store = OutcomeStore(repo, state_dir=tmp_path / "limited", actor="local-project-runner")
    intent = store.submit_intent("Prepare report")["intent_id"]
    first = store.add_work(intent, "Outline")["work_id"]
    draft = store.add_work(intent, "Draft")["work_id"]
    store.append_event(intent, "project.runner.authorization", {"policy": "p", "tasks": [first, draft]})
    attempt = store.start_attempt(intent, draft, worker_ref="local-project-runner")["attempt_id"]
    store.finish_attempt(intent, attempt, "failed")
    run, = runner_activity.runner_activity(store, "demo")["runs"]
    assert run["work_omitted"] == 1
    assert run["work"][0]["work_id"] == draft


def _parked_report_fixture(repo, tmp_path, monkeypatch):
    from ozagia.harness import parked_verifier, runner_activity

    monkeypatch.setattr(parked_verifier, '_now_ms', lambda: 10_000)
    store = OutcomeStore(repo, state_dir=tmp_path / 'parked', actor='local-project-runner')
    goal = store.submit_intent('Review a guide')['intent_id']
    task = store.add_work(goal, 'Draft')['work_id']
    store.append_event(goal, 'project.runner.authorization', {'tasks': [task], 'policy': 'p', 'split': True})
    key = store.start_attempt(goal, task, worker_ref='local-project-runner', assignment_ref='p')['attempt_id']
    store.transition_work(goal, task, 'waiting')
    candidate = {'head': 'a' * 40, 'patch': 'b' * 64}
    store.append_event(goal, 'project.runner.parked', {'attempt_id': key, 'work_id': task, 'candidate': candidate})
    store.append_event(goal, 'project.runner.verifier-dispatch', {'attempt_id': key, 'candidate': candidate})
    job = store.directory / 'split-verifiers' / key
    job.mkdir(parents=True)
    (job / 'claim.json').write_text('{"deadline_ms":30000}')

    def report(*, paused=False):
        before = store.journal.read_bytes()
        files = {p.name: p.read_bytes() for p in job.iterdir()}
        run, = runner_activity.runner_activity(store, 'demo', observe_controller=False)['runs']
        assert store.journal.read_bytes() == before
        assert {p.name: p.read_bytes() for p in job.iterdir()} == files
        assert run['paused'] is paused
        row, = run['attempts']
        assert row['attempt_id'] == key and row['work_id'] == task
        assert row['finished_at'] is None
        return row['phase']

    return store, goal, job, report


def test_parked_report_distinguishes_claim_start_and_expiry(repo, tmp_path, monkeypatch):
    _, _, job, phase = _parked_report_fixture(repo, tmp_path, monkeypatch)
    assert phase() == 'verifier claimed; start unconfirmed'
    (job / 'started.json').write_text('{"started_ms":5000}')
    assert phase() == 'verifier started; result pending'
    (job / 'claim.json').write_text('{"deadline_ms":6000}')
    assert phase() == 'verifier result unknown'
    assert not (job / 'receipt.json').exists()


def test_parked_report_pause_and_resume_do_not_accept_receipt(repo, tmp_path, monkeypatch):
    store, goal, job, phase = _parked_report_fixture(repo, tmp_path, monkeypatch)
    store.append_event(goal, 'project.runner.control', {'action': 'pause', 'policy': 'p'})
    (job / 'receipt.json').write_text(json.dumps({
        'status': 'passed', 'started_ms': 5000, 'elapsed_ms': 100, 'finished_ms': 5100,
        'output': '', 'exit_code': 0,
    }))
    assert phase(paused=True) == 'pass awaiting reconciliation'
    store.append_event(goal, 'project.runner.control', {'action': 'resume', 'policy': 'p'})
    assert phase() == 'pass awaiting reconciliation'


def test_parked_report_marks_previous_revision_even_after_receipt(repo, tmp_path, monkeypatch):
    store, goal, job, phase = _parked_report_fixture(repo, tmp_path, monkeypatch)
    (job / 'started.json').write_text('{"started_ms":5000}')
    store.revise_intent(goal, 'Translate the guide')
    assert phase() == 'prior revision: verifier started; result pending'
    (job / 'receipt.json').write_text(json.dumps({
        'status': 'passed', 'started_ms': 5000, 'elapsed_ms': 100, 'finished_ms': 5100,
        'output': '', 'exit_code': 0,
    }))
    assert phase() == 'prior revision: pass awaiting reconciliation'


def test_parked_report_does_not_attribute_another_candidate_pass(repo, tmp_path, monkeypatch):
    store, goal, job, phase = _parked_report_fixture(repo, tmp_path, monkeypatch)
    store.append_event(goal, 'project.runner.verifier-dispatch', {
        'attempt_id': job.name, 'candidate': {'head': 'a' * 40, 'patch': 'c' * 64},
    })
    (job / 'receipt.json').write_text(json.dumps({
        'status': 'passed', 'started_ms': 5000, 'elapsed_ms': 100, 'finished_ms': 5100,
        'output': '', 'exit_code': 0,
    }))
    assert phase() == 'verifier candidate mismatch; needs review'


def test_parked_report_keeps_interrupted_blocker_and_latest_result(repo, tmp_path, monkeypatch):
    from ozagia.harness import runner_activity

    monkeypatch.setattr(runner_activity, 'ATTEMPT_LIMIT', 3)
    store = OutcomeStore(repo, state_dir=tmp_path / 'limited', actor='local-project-runner')
    goal = store.submit_intent('Prepare report')['intent_id']
    tasks = [store.add_work(goal, title)['work_id'] for title in ('Draft', 'Edit', 'Index', 'Check')]
    store.append_event(goal, 'project.runner.authorization', {'tasks': tasks, 'policy': 'p', 'split': True})
    keys = []
    for task in tasks:
        key = store.start_attempt(goal, task, worker_ref='local-project-runner')['attempt_id']
        keys.append(key)
        if task == tasks[0]:
            store.transition_work(goal, task, 'waiting')
            store.append_event(goal, 'project.runner.parked', {'attempt_id': key, 'work_id': task})
            store.interrupt_work(goal, task, 'timeout', reason='Verification interrupted')
        elif task != tasks[-1]:
            store.finish_attempt(goal, key, 'succeeded')
    before = store.journal.read_bytes()
    run, = runner_activity.runner_activity(store, 'demo', observe_controller=False)['runs']
    assert store.journal.read_bytes() == before
    assert run['attempts_omitted'] == 1
    active, latest, failed = run['attempts']
    assert active['attempt_id'] == keys[-1] and active['finished_at'] is None
    assert latest['attempt_id'] == keys[-2] and latest['phase'] == 'succeeded'
    assert failed['attempt_id'] == keys[0] and failed['work_id'] == tasks[0]
    assert failed['phase'] == 'failed' and failed['detail'] == 'Verification interrupted'


def test_live_runner_snapshot_refreshes_without_mutating_journal(repo, tmp_path):
    import fcntl

    directory = tmp_path / "runner-state"
    store = OutcomeStore(repo, state_dir=directory, actor="local-project-runner")
    intent = store.submit_intent("Verify a milestone")["intent_id"]
    work = store.add_work(intent, "First task")["work_id"]
    dependent = store.add_work(intent, "Dependent task", depends_on=[work])["work_id"]
    store.append_event(intent, "project.runner.authorization", {
        "policy": "policy", "tasks": [work, dependent], "split": True,
        "inference_slots": 4, "verifier_slots": 1,
    })
    attempt = store.start_attempt(intent, work, worker_ref="local-project-runner", lease_generation=1)
    key = attempt["attempt_id"]
    research = store.submit_intent("Measure access")['intent_id']
    measurement = store.add_work(research, "Measure household arrivals")['work_id']
    research_attempt = store.start_attempt(research, measurement, worker_ref="research-worker")['attempt_id']
    foreign = store.submit_intent("Separate project")['intent_id']
    store.link_project(foreign, "other", link_id="link-other")
    foreign_work = store.add_work(foreign, "Unrelated measurement", project_ref="other",
                                  project_link_id="link-other")['work_id']
    store.start_attempt(foreign, foreign_work)
    prior = store.add_work(research, "Earlier measurement")['work_id']
    prior_attempt = store.start_attempt(research, prior)['attempt_id']
    store.finish_attempt(research, prior_attempt, "failed", detail="Timed out")
    instance = console.create_server(repo, port=0, projects=[
        console.ProjectRegistration("demo", "Demo project", repo, directory)])
    thread = threading.Thread(target=instance.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    path = "/api/runner-activity?project_id=demo"

    def snapshot():
        status, _, body = _request(instance, path, headers=_auth(instance))
        assert status == 200
        return _json(body)

    try:
        assert _request(instance, path)[0] == 401
        assert _request(instance, path + "x", headers=_auth(instance))[0] == 404
        assert _request(instance, path + "&root=/tmp", headers=_auth(instance))[0] == 400
        assert _json(_request(instance, "/api/runner-activity", headers=_auth(instance))[2]) == {
            "projects": [{"id": "demo", "name": "Demo project"}]}
        with (directory / "project-runner.lock").open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            initial = snapshot()
            assert initial["controller"] == "lock held"
        run, = initial["runs"]
        ordinary, completed = initial["outcomes_attempts"]
        assert ordinary["attempt_id"] == research_attempt
        assert ordinary["state"] == "running" and ordinary["outcome"] is None
        assert completed["attempt_id"] == prior_attempt and completed["outcome"] == "failed"
        assert run["inference_slots"] == 4 and run["verifier_slots"] == 1
        assert run["authorized_tasks"] == 2 and run["authorized_at"] > 0
        assert run["objective_changed"] is False
        assert run["admission_window"] is None
        assert run["attempts"][0]["phase"] == "inference / preparation"
        # Work rows are ordered by (created_at, last_seq, work_id). Both items
        # can share a millisecond, and starting the first one moves its
        # last_seq, so look the dependent row up by title, not by position.
        dependent_row, = [row for row in run["work"] if row["title"] == "Dependent task"]
        assert dependent_row["blocked_by"] == ["First task"]
        store.append_event(intent, "project.runner.parked", {"attempt_id": key})
        parked = snapshot()
        assert parked["controller"] == "not attached"
        assert parked["runs"][0]["attempts"][0]["phase"] == "queued for verification"
        store.append_event(intent, "project.runner.verifier-dispatch", {"attempt_id": key})
        job = directory / "split-verifiers" / key
        job.mkdir(parents=True)
        (job / "claim.json").write_text('{"deadline_ms": 1}')
        before = store.journal.read_bytes()
        assert snapshot()["runs"][0]["attempts"][0]["phase"] == "verifier result unknown"
        assert not (job / "receipt.json").exists()
        assert store.journal.read_bytes() == before
        store.revise_intent(intent, "Verify the revised milestone")
        assert snapshot()["runs"][0]["objective_changed"] is True
        assert snapshot()["runs"][0]["admission_window"] is None
        assert _request(instance, "/runs")[0] == 200
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


def test_proxy_live_runs_requires_actual_proxy_peer_and_hostname(repo, tmp_path):
    state = tmp_path / "private-journal"
    instance = console.create_server(repo, host="0.0.0.0", allow_remote=True, public_read_only=True,
                                     runner_proxy=("127.0.0.1", "console.example.test"), runner_projects=[
                                         console.ProjectRegistration("private", "Private run", repo, state)])
    thread = threading.Thread(target=instance.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    path = "/api/runner-activity"
    try:
        assert _request(instance, path, headers={"Host": "other.example.test",
                        "X-Forwarded-Host": "console.example.test", "X-Authentik-Username": "admin"})[0] == 401
        status, _, body = _request(instance, path, headers={"Host": "console.example.test"})
        assert status == 200
        assert _json(body)["projects"] == [{"id": "private", "name": "Private run"}]
        assert _json(_request(instance, "/api/session", headers={"Host": "console.example.test"})[2])["runner_access"]
        assert not _json(_request(instance, "/api/session", headers={"Host": "other.example.test"})[2])["runner_access"]
        assert _request(instance, path + "?project_id=local",
                        headers={"Host": "console.example.test"})[0] == 404
        project_response = _request(instance, "/api/projects")[2]
        assert b'Private run' not in project_response
        assert _json(project_response)["local_writes"] is False
        assert _post_json(instance, "/api/work/add", {})[0] == 403
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


def _post_json(server: console.ConsoleServer, path: str,
               payload: dict, *, origin: str | None = None
               ) -> tuple[int, dict[str, str], bytes]:
    host = server.server_address[0]
    if host == "::1":
        host = "[::1]"
    headers = {
        **_auth(server),
        "Origin": origin or f"http://{host}:{server.port}",
        "Content-Type": "application/json",
    }
    return _request(server, path, method="POST", headers=headers,
                    body=json.dumps(payload).encode("utf-8"))


def _cookie_from(headers: dict[str, str]) -> str:
    raw = headers.get("Set-Cookie", "")
    assert raw
    return raw.split(";", 1)[0]


def _graph() -> dict:
    return {
        "version": 2,
        "nodes": [
            {"id": 0, "type": "Repo", "key": "repo:",
             "attrs": {"name": "demo", "root": "/tmp/demo", "head": "abc123"}},
            {"id": 1, "type": "File", "key": "file:src/app.py",
             "attrs": {"name": "src/app.py", "path": "src/app.py"}},
            {"id": 2, "type": "File", "key": "file:tests/test_app.py",
             "attrs": {"name": "tests/test_app.py",
                       "path": "tests/test_app.py"}},
        ],
        "edges": [
            {"src": 0, "type": "contains", "tgt": 1, "attrs": {}},
            {"src": 0, "type": "contains", "tgt": 2, "attrs": {}},
            {"src": 1, "type": "imports", "tgt": 2, "attrs": {}},
        ],
    }


# --------------------------------------------------------------------------- #
# configuration, binding and URL
# --------------------------------------------------------------------------- #
def test_create_server_is_loopback_and_uses_a_random_url_safe_token(repo: Path):
    server = console.create_server(repo, port=0)
    try:
        assert server.state.token
        assert len(server.state.token) >= 32
        assert set(server.state.token) <= set(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
        assert server.url.startswith("http://127.0.0.1:")
        assert urlencode({"token": server.state.token}) in server.url
        assert server.state.root == repo.resolve()
        assert server.state.remote is False
    finally:
        server.server_close()


def test_non_loopback_host_is_refused_unless_token_is_explicit(repo: Path):
    with pytest.raises(console.ConsoleError, match="non-loopback"):
        console.create_server(repo, host="0.0.0.0", port=0)
    with pytest.raises(console.ConsoleError, match="explicit --token"):
        console.create_server(repo, host="0.0.0.0", port=0, allow_remote=True)


def test_public_read_only_mode_is_remote_and_disables_writes(repo: Path):
    with pytest.raises(console.ConsoleError, match="non-loopback"):
        console.create_server(repo, public_read_only=True)
    with pytest.raises(console.ConsoleError, match="cannot be combined"):
        console.create_server(repo, host="0.0.0.0", port=0,
                              allow_remote=True, public_read_only=True,
                              token="explicit-token")
    server = console.create_server(repo, host="0.0.0.0", port=0,
                                   allow_remote=True, public_read_only=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert server.state.token is None
        assert "token=" not in server.url
        status, headers, _ = _request(server, "/")
        assert status == 200
        assert "Set-Cookie" not in headers
        status, _, body = _request(server, "/api/projects")
        assert status == 200
        assert _json(body)["schema"]
        status, _, body = _request(server, "/api/work/add", method="POST",
                                   headers={"Content-Length": "2",
                                            "Content-Type": "application/json"},
                                   body=b"{}")
        assert status == 403
        assert _json(body)["error"]["code"] == "remote_write_disabled"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_invalid_root_and_token_are_rejected(tmp_path: Path):
    with pytest.raises(console.ConsoleError, match="root"):
        console.create_server(tmp_path / "missing", port=0)
    root = tmp_path / "repo"
    root.mkdir()
    with pytest.raises(console.ConsoleError, match="token"):
        console.create_server(root, port=0, token="not a token")
    with pytest.raises(console.ConsoleError, match="port"):
        console.create_server(root, port=70_000)


def test_explicit_token_and_port_validation(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    server = console.create_server(root, port=0, token="explicit-token")
    try:
        assert server.state.token == "explicit-token"
        assert "token=explicit-token" in server.url
    finally:
        server.server_close()


# --------------------------------------------------------------------------- #
# HTML and authentication
# --------------------------------------------------------------------------- #
def test_default_html_loads_the_packaged_site(server: console.ConsoleServer):
    status, headers, body = _request(server, "/")
    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert headers["X-Ozagia-Workflow-Mutation"] == "reviewed-local-project-workflow"
    text = body.decode("utf-8")
    assert text.lower().startswith("<!doctype html>")
    assert '<div id="app">' in text
    assert '/assets/index-' in text
    assert 'unsafe-inline' not in headers['Content-Security-Policy']


def test_auth_token_cookie_and_cors(server: console.ConsoleServer, monkeypatch):
    monkeypatch.setattr(console.core_status, "status",
                        lambda root, **kwargs: {"marker": "status", "root": str(root), **kwargs})

    status, headers, body = _request(server, "/api/status")
    assert status == 401
    assert _json(body)["error"]["code"] == "unauthorized"
    assert "Access-Control-Allow-Origin" not in headers

    status, headers, body = _request(server, "/?token=" + server.state.token)
    assert status == 200
    set_cookie = headers["Set-Cookie"]
    assert "HttpOnly" in set_cookie
    assert "SameSite=Strict" in set_cookie
    assert "Path=/" in set_cookie
    assert "Access-Control-Allow-Origin" not in headers
    cookie = _cookie_from(headers)

    status, headers, body = _request(
        server, "/api/status", headers={"Cookie": cookie})
    assert status == 200
    assert _json(body)["marker"] == "status"
    assert "Access-Control-Allow-Origin" not in headers

    status, headers, _ = _request(
        server, "/api/status?token=" + server.state.token)
    assert status == 200
    assert "HttpOnly" in headers["Set-Cookie"]

    status, headers, body = _request(
        server, "/api/status?token=wrong-token")
    assert status == 401
    assert _json(body)["error"]["code"] == "unauthorized"
    assert "Set-Cookie" not in headers


def test_unauthorized_api_is_rejected_before_dispatch(server: console.ConsoleServer,
                                                      monkeypatch):
    called = False

    def fail(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("must not be called without a token")

    monkeypatch.setattr(console.core_status, "status", fail)
    status, headers, body = _request(server, "/api/status")
    assert status == 401
    assert called is False
    assert "Access-Control-Allow-Origin" not in headers


def test_head_and_methods(server: console.ConsoleServer, monkeypatch):
    monkeypatch.setattr(console.core_apertures, "available_apertures",
                        lambda root: {"demo": {"id": "demo"}})
    status, headers, body = _request(
        server, "/api/apertures", method="HEAD", headers=_auth(server))
    assert status == 200
    assert body == b""
    assert int(headers["Content-Length"]) > 0

    status, headers, _ = _request(
        server, "/api/apertures", method="POST", headers=_auth(server))
    assert status == 405
    assert headers["Allow"] == "GET, HEAD"
    assert "Access-Control-Allow-Origin" not in headers

    status, headers, _ = _request(
        server, "/api/apertures", method="OPTIONS", headers=_auth(server))
    assert status == 405
    assert "Access-Control-Allow-Origin" not in headers


def test_traversal_and_unknown_paths_are_plain_404(server: console.ConsoleServer):
    for path in (
        "/api/not-a-route",
        "/../../etc/passwd",
        "/%2e%2e/%2e%2e/etc/passwd",
        "/api/../files",
        "/api/status/../../etc/passwd",
    ):
        status, headers, body = _request(server, path, headers=_auth(server))
        assert status == 404, path
        assert _json(body)["error"]["code"] == "not_found"
    status, _, body = _request(server, "/api/not-a-route")
    assert status == 401
    assert _json(body)["error"]["code"] == "unauthorized"


def test_query_limits_and_unknown_parameters(server: console.ConsoleServer):
    status, headers, body = _request(
        server, "/api/status?" + "x" * 5_000, headers=_auth(server))
    assert status == 414
    assert _json(body)["error"]["code"] == "query_too_large"

    many = "&".join(f"p{i}=1" for i in range(33))
    status, _, body = _request(
        server, "/api/status?" + many, headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "too_many_parameters"

    status, _, body = _request(
        server, "/api/status?path=/etc/passwd", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "unsupported_parameter"

    status, _, body = _request(
        server, "/api/status?top=abc", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "invalid_parameter"


def test_request_body_is_rejected(server: console.ConsoleServer):
    status, _, body = _request(
        server, "/api/status", method="POST", headers=_auth(server),
        body=b"{}")
    assert status == 405
    assert _json(body)["error"]["code"] == "method_not_allowed"

    # A GET with a body is rejected before the route runs.
    connection = http.client.HTTPConnection(
        server.server_address[0], server.port, timeout=5)
    try:
        connection.putrequest("GET", "/api/status")
        connection.putheader("Cookie", f"{console.COOKIE_NAME}={server.state.token}")
        connection.putheader("Content-Length", "2")
        connection.endheaders(b"{}")
        response = connection.getresponse()
        payload = response.read()
        assert response.status == 413
        assert json.loads(payload)["error"]["code"] == "request_body_not_allowed"
    finally:
        connection.close()


# --------------------------------------------------------------------------- #
# API payloads
# --------------------------------------------------------------------------- #
def test_status_endpoint(server: console.ConsoleServer, monkeypatch):
    seen: dict[str, object] = {}

    def fake_status(root, **kwargs):
        seen["root"] = root
        seen.update(kwargs)
        return {"schema": 1, "checked_at": "now", "root": str(root),
                "ok": True, "errors": [], "degraded": []}

    monkeypatch.setattr(console.core_status, "status", fake_status)
    status, headers, body = _request(
        server, "/api/status?top=7", headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["ok"] is True
    assert seen["root"] == server.state.root
    assert seen["top"] == 7
    assert headers["Content-Type"].startswith("application/json")


def test_apertures_endpoint(server: console.ConsoleServer, monkeypatch):
    monkeypatch.setattr(
        console.core_apertures, "available_apertures",
        lambda root: {"architecture": {"id": "architecture",
                                       "title": "Architecture"}})
    status, _, body = _request(server, "/api/apertures", headers=_auth(server))
    assert status == 200
    assert _json(body)["architecture"]["title"] == "Architecture"


def test_view_endpoint_and_missing_graph(server: console.ConsoleServer):
    state = server.state.root / ".ozagia"
    state.mkdir()
    graph_path = state / "graph.json"
    graph_path.write_text(json.dumps(_graph()), encoding="utf-8")

    status, _, body = _request(
        server, "/api/view?aperture=architecture&depth=1&node=0",
        headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["aperture"] == "architecture"
    assert payload["schema"] == 1
    assert {node["id"] for node in payload["nodes"]} == {"0", "1", "2"}
    assert payload["snapshot"]["root"] == "/tmp/demo"
    assert payload["snapshot"]["head"] == "abc123"
    assert payload["omitted"]["nodes"] == 0
    assert payload["provenance"]["graph"] == "dev-memory"
    assert str(graph_path) in payload["provenance"]["sources"]

    status, _, body = _request(
        server, "/api/view?aperture=unknown", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "unknown_aperture"

    status, _, body = _request(
        server, "/api/view?aperture=architecture&depth=-1",
        headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "invalid_parameter"

    status, _, body = _request(
        server, "/api/view?aperture=architecture&graph=/etc/passwd",
        headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "unsupported_parameter"

    graph_path.unlink()
    status, _, body = _request(
        server, "/api/view?aperture=architecture", headers=_auth(server))
    assert status == 404
    assert _json(body)["error"]["code"] == "missing_graph"
    assert "never builds it" in _json(body)["error"]["message"]


def test_worktree_resources_and_testing_endpoints(server: console.ConsoleServer,
                                                  monkeypatch):
    worktree_seen: dict[str, object] = {}
    testing_seen: dict[str, object] = {}
    resources_seen: dict[str, object] = {}

    def fake_worktree(root, **kwargs):
        worktree_seen["root"] = root
        worktree_seen.update(kwargs)
        return {"schema": 1, "ok": True, "base": kwargs.get("base"),
                "checked_at": "now", "worktrees": [], "findings": []}

    def fake_resources(root, **kwargs):
        resources_seen["root"] = root
        return {"schema": 1, "checked_at": "now", "host": {}, "disks": [],
                "top_groups": [], "policy": {}, "history": {},
                "enforcement": {}}

    def fake_plan(root, **kwargs):
        testing_seen["root"] = root
        testing_seen.update(kwargs)
        return {"schema": "ozagia.testing.plan.v1", "mode": "none",
                "requested_mode": "none", "changed_files": [],
                "selected_files": [], "selected_tests": [], "counts": {},
                "omitted": [], "not_assessed": ["no test executed"],
                "executed": False, "truth_assessed": False,
                "claim": "test selection only"}

    monkeypatch.setattr(console.core_worktree, "check", fake_worktree)
    monkeypatch.setattr(console.core_resources, "status", fake_resources)
    monkeypatch.setattr(console.core_testing, "plan", fake_plan)

    status, _, body = _request(
        server, "/api/worktree?base=main", headers=_auth(server))
    assert status == 200
    assert _json(body)["ok"] is True
    assert worktree_seen["base"] == "main"
    assert worktree_seen["root"] == server.state.root

    status, _, body = _request(
        server, "/api/resources", headers=_auth(server))
    assert status == 200
    assert resources_seen["root"] == server.state.root

    status, _, body = _request(
        server, "/api/testing/plan?base=HEAD~1&head=HEAD&task=code_review",
        headers=_auth(server))
    assert status == 200
    assert _json(body)["executed"] is False
    assert testing_seen["base"] == "HEAD~1"
    assert testing_seen["head"] == "HEAD"
    assert testing_seen["task_class"] == "code_review"
    assert testing_seen["root"] == server.state.root

    status, _, body = _request(
        server, "/api/testing/plan?base=--bad", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "invalid_parameter"


def test_research_endpoint_and_missing_investigation(server: console.ConsoleServer,
                                                     monkeypatch):
    state = {"nodes": [], "edges": [], "investigation_id": "research-demo"}
    seen: dict[str, object] = {}

    def fake_load(investigation, *, root):
        seen["load"] = (investigation, root)
        return state, server.state.root / ".ozagia" / "research" / "demo.json"

    def fake_view(value, view, *, root, source, investigation_id):
        seen["view"] = (value, view, root, source, investigation_id)
        return {"schema": 1, "schema_name": "ozagia.research_ui.view",
                "view": view, "title": "Library", "investigation_id": investigation_id,
                "columns": [{"key": "reference_id", "label": "Reference"}],
                "rows": [{"reference_id": "reference-1"}],
                "summary": {"references": 1},
                "provenance": {"generator": "test"},
                "omitted": {"rows": 0}, "not_assessed": ["truth"],
                "truth_assessed": False, "note": "projection only"}

    monkeypatch.setattr(console.core_research_ui, "load_state", fake_load)
    monkeypatch.setattr(console.core_research_ui, "build_research_view", fake_view)

    status, _, body = _request(
        server, "/api/research?investigation=research-demo&view=library",
        headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["investigation_id"] == "research-demo"
    assert payload["truth_assessed"] is False
    assert seen["load"] == ("research-demo", server.state.root)
    assert seen["view"][1] == "library"

    status, _, body = _request(
        server, "/api/research?investigation=research-demo&view=unknown",
        headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "unknown_research_view"

    status, _, body = _request(server, "/api/research", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "missing_parameter"

    # Missing investigations are tested separately, without the fake loader.


def test_files_endpoint_and_missing_ledger(server: console.ConsoleServer,
                                           monkeypatch):
    status, _, body = _request(server, "/api/files", headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["read_only"] is True
    assert payload["ledger"]["present"] is False
    assert payload["records"] == []
    assert payload["list"] == []
    assert payload["orphans"] == []

    monkeypatch.setattr(console.core_files, "list_files",
                        lambda root, **kwargs: [{
                            "path": "notes/new.md", "classification": "note",
                            "status": "active", "created_at": "2026-11-16",
                            "reason": "notes", "session": "s", "hash": "a" * 64,
                        }])
    monkeypatch.setattr(console.core_files, "orphans",
                        lambda root: [{"path": "notes/old.md"}])
    monkeypatch.setattr(console.core_files, "ledger_path",
                        lambda root: server.state.root / ".ozagia" / "files" / "ledger.jsonl")
    status, _, body = _request(
        server, "/api/files?classification=note&status=active&limit=5",
        headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["records"][0]["path"] == "notes/new.md"
    assert payload["orphans"][0]["path"] == "notes/old.md"
    assert payload["counts"]["records_limit"] == 5
    assert payload["ledger"]["present"] is False


def test_actions_list_preview_and_no_apply(server: console.ConsoleServer,
                                           monkeypatch):
    before = sorted(str(path.relative_to(server.state.root))
                    for path in server.state.root.rglob("*"))

    status, _, body = _request(server, "/api/actions", headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert isinstance(payload, list)
    assert any(row["name"] == "service.list" for row in payload)
    assert all("confirmation" not in row for row in payload)

    seen: dict[str, object] = {}

    def fake_preview(root, action, args):
        seen.update(root=root, action=action, args=dict(args))
        return {"schema": 1, "action": action, "mode": "preview",
                "state": "previewed", "confirmation": None,
                "apply_available": False, "read_only": True,
                "operation": "nothing", "expected_effect": "none",
                "preconditions": [], "risks": [], "notes": [],
                "current": None, "current_state": "configured",
                "applicable": True, "argv": [], "live": False, "gated": False,
                "manager_call": None, "error": None, "ok": True,
                "audit": None, "audit_error": None, "result": None}

    monkeypatch.setattr(console, "_action_preview", fake_preview)
    status, _, body = _request(
        server, "/api/actions?action=service.start&name=api",
        headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["confirmation"] is None
    assert payload["apply_available"] is False
    assert seen["action"] == "service.start"
    assert seen["args"] == {"name": "api"}

    after = sorted(str(path.relative_to(server.state.root))
                   for path in server.state.root.rglob("*"))
    assert before == after
    assert not (server.state.root / ".ozagia").exists()


def test_actual_preview_does_not_issue_a_token_or_write(server: console.ConsoleServer):
    status, _, body = _request(
        server, "/api/actions?action=service.list", headers=_auth(server))
    assert status == 200
    payload = _json(body)
    assert payload["mode"] == "preview"
    assert payload["confirmation"] is None
    assert payload["apply_available"] is False
    assert "no host-action apply endpoint" in payload["note"]
    assert not (server.state.root / ".ozagia").exists()


def test_status_and_files_do_not_write_a_state_directory(server: console.ConsoleServer):
    status, _, body = _request(server, "/api/status", headers=_auth(server))
    assert status == 200
    assert _json(body)["root"] == str(server.state.root)
    status, _, body = _request(server, "/api/files", headers=_auth(server))
    assert status == 200
    assert _json(body)["ledger"]["present"] is False
    assert not (server.state.root / ".ozagia").exists()


def test_project_intent_create_is_idempotent_and_journal_backed(
        server: console.ConsoleServer):
    payload = {
        "project_id": "local",
        "intent_id": "web-intent-001",
        "requested_outcome": "Ship the project workspace slice",
        "criteria": ["project view shows current work"],
        "submit_key": "web-submit-001",
        "link_key": "web-link-001",
    }
    status, _, body = _post_json(server, "/api/intent/create", payload)
    assert status == 201
    result = _json(body)
    assert result["intent_id"] == payload["intent_id"]
    assert result["submit_record_id"] and result["link_record_id"]
    cursor = OutcomeStore(server.state.root).materialize().cursor

    status, _, body = _post_json(server, "/api/intent/create", payload)
    assert status == 201
    assert _json(body)["duplicate"] is True
    assert OutcomeStore(server.state.root).materialize().cursor == cursor


def test_project_decision_uses_tty_confirmation_and_canonical_gate(
        server: console.ConsoleServer, monkeypatch: pytest.MonkeyPatch):
    store = OutcomeStore(server.state.root)
    intent_id = store.submit_intent(
        "Review the current migration proposal", intent_id="web-gated-intent")["intent_id"]
    store.link_project(intent_id, "local", idempotency_key="web-gate-link")
    revision = store.materialize().intent(intent_id).revision_hash
    store.record_gate(
        intent_id, "web-gate-001", revision_hash=revision, required=False,
        action_digest="action:review", target="project:migration",
        expected_base="base:current", policy_version="manual-review",
        idempotency_key="web-gate-create")
    status, _, body = _request(server, "/api/projects", headers=_auth(server))
    assert status == 200
    projected = _json(body)
    linked = projected["projects"][0]["linked_intents"]
    gate_rows = next(row for row in linked
                     if row["intent_id"] == intent_id)["gates"]
    assert gate_rows[0]["gate_id"] == "web-gate-001"
    assert gate_rows[0]["target"] == "project:migration"
    assert gate_rows[0]["revision_current"] is True
    seen: list[tuple[str, str]] = []

    def confirm(gate_id, decision, gate_payload):
        seen.append((gate_id, decision))
        assert gate_payload["target"] == "project:migration"
        return "local-tty-uid:4242"

    monkeypatch.setattr(
        "ozagia.core.outcomes.operator_confirmation.confirm_local_gate_decision",
        confirm)
    request = {
        "project_id": "local", "intent_id": intent_id,
        "gate_id": "web-gate-001", "revision_hash": revision,
        "decision": "rejected", "detail": "Needs another migration pass",
        "idempotency_key": "web-gate-decision",
    }
    status, _, body = _post_json(server, "/api/decision/record", request)
    assert status == 201
    result = _json(body)
    assert result["record_id"]
    assert result["decision"] == "rejected"
    assert seen == [("web-gate-001", "rejected")]

    status, _, body = _post_json(server, "/api/decision/record", request)
    assert status == 201
    assert _json(body)["duplicate"] is True
    assert seen == [("web-gate-001", "rejected")]
    assert len(store.materialize().decisions) == 1


def test_project_decision_refuses_wrong_origin_and_missing_tty(
        server: console.ConsoleServer, monkeypatch: pytest.MonkeyPatch):
    store = OutcomeStore(server.state.root)
    intent_id = store.submit_intent(
        "Review a gate", intent_id="web-gate-no-tty")["intent_id"]
    store.link_project(intent_id, "local", idempotency_key="no-tty-link")
    revision = store.materialize().intent(intent_id).revision_hash
    store.record_gate(
        intent_id, "web-gate-no-tty", revision_hash=revision,
        required=False,
        idempotency_key="no-tty-create")
    request = {
        "project_id": "local", "intent_id": intent_id,
        "gate_id": "web-gate-no-tty", "revision_hash": revision,
        "decision": "rejected", "detail": "Do not proceed",
        "idempotency_key": "no-tty-decision",
    }

    def no_tty(*_args, **_kwargs):
        raise OutcomeValidationError("interactive terminal required")

    monkeypatch.setattr(
        "ozagia.core.outcomes.operator_confirmation.confirm_local_gate_decision",
        no_tty)
    status, headers, body = _post_json(
        server, "/api/decision/record", request, origin="http://attacker.invalid")
    assert status == 403
    assert _json(body)["error"]["code"] == "cross_origin_write"
    assert headers["Connection"].lower() == "close"

    status, _, body = _post_json(server, "/api/decision/record", request)
    assert status == 400
    assert "interactive terminal required" in _json(body)["error"]["message"]
    assert not store.materialize().decisions


# --------------------------------------------------------------------------- #
# shutdown and CLI
# --------------------------------------------------------------------------- #
def test_graceful_shutdown_stops_accepting_connections(repo: Path):
    server = console.create_server(repo, port=0)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, _, _ = _request(server, "/")
        assert status == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    assert not thread.is_alive()
    with pytest.raises(OSError):
        _request(server, "/")


def test_cli_forwards_options_and_exits_zero(repo: Path, monkeypatch,
                                             capsys):
    seen: dict[str, object] = {}

    def fake_serve(root, **kwargs):
        seen["root"] = root
        seen.update(kwargs)

    monkeypatch.setattr(console, "serve", fake_serve)
    code = console.main(["--root", str(repo), "--port", "0",
                         "--token", "test-token"])
    assert code == 0
    assert Path(seen["root"]) == repo
    assert seen["host"] == "127.0.0.1"
    assert seen["port"] == 0
    assert seen["token"] == "test-token"
    assert seen["open_browser"] is False
    assert seen["allow_remote"] is False
    output = capsys.readouterr().out
    assert "append to outcomes journals" in output.lower()
    assert "no repository-file writes" in output.lower()


def test_cli_rejects_non_loopback_without_override(repo: Path):
    assert console.main(["--root", str(repo), "--host", "0.0.0.0"]) == 2


def test_rate_limiter_is_bounded():
    limiter = console._RateLimiter(limit=2, window_s=60.0)
    assert limiter.allow("a") is True
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    assert limiter.allow("b") is True


# --------------------------------------------------------------------------- #
# one real core integration: test planning on a git checkout
# --------------------------------------------------------------------------- #
def _git(cwd: Path, *args: str) -> None:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    })
    subprocess.run(["git", *args], cwd=str(cwd), check=True,
                   capture_output=True, text=True, env=env)


def test_real_testing_plan_endpoint_on_a_git_repo(tmp_path: Path):
    root = tmp_path / "git-repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "src").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "app.py").write_text("def f():\n    return 1\n",
                                         encoding="utf-8")
    (root / "tests" / "test_app.py").write_text(
        "from src.app import f\n\ndef test_f():\n    assert f() == 1\n",
        encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "initial")
    server = console.create_server(root, port=0)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, _, body = _request(
            server, "/api/testing/plan?base=HEAD", headers=_auth(server))
        assert status == 200
        payload = _json(body)
        assert payload["schema"] == "ozagia.testing.plan.v1"
        assert payload["executed"] is False
        assert payload["truth_assessed"] is False
        assert payload["mode"] == "none"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_missing_research_investigation_is_404(server: console.ConsoleServer):
    status, _, body = _request(
        server, "/api/research?investigation=missing.investigation",
        headers=_auth(server))
    assert status == 404
    assert _json(body)["error"]["code"] == "missing_investigation"


def test_action_preview_validation_errors_are_400(server: console.ConsoleServer):
    status, _, body = _request(
        server, "/api/actions?action=service.start", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "action_error"

    status, _, body = _request(
        server, "/api/actions?action=service.start&name=api&live=1",
        headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "action_error"

    status, _, body = _request(
        server, "/api/actions?action=not.an.action", headers=_auth(server))
    assert status == 400
    assert _json(body)["error"]["code"] == "action_error"
