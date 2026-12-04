from __future__ import annotations

import inspect
import json
import multiprocessing
import os
from pathlib import Path
from queue import Empty
import secrets
import subprocess
import sys
import threading
import time
from typing import Any

import pytest

from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.portable_checkpoint import (
    create_checkpoint,
    record_checkpoint,
)
from ozagia.core.outcomes.worker import WorkerResult, run_once
from ozagia.core.outcomes.worker import resume_once
from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA
from ozagia.integrations.outcomes import ssh_worker
from ozagia.integrations.outcomes.ssh_executor import (
    REQUEST_SCHEMA,
    RESPONSE_SCHEMA,
    SSHExecutor,
    SSHExecutorError,
)


def _attempt(**updates):
    value = {
        "intent_id": "intent-remote",
        "work_id": "work-remote",
        "attempt_id": "attempt-remote",
        "revision_hash": "a" * 64,
        "lease_generation": 4,
        "worker_ref": "ssh:SFFPC",
    }
    value.update(updates)
    return value


def _response(attempt, **updates):
    value = {
        "schema": RESPONSE_SCHEMA,
        **{name: attempt[name] for name in (
            "intent_id", "work_id", "attempt_id", "revision_hash",
            "lease_generation", "worker_ref")},
        "outcome": "succeeded",
        "evidence_refs": [],
        "detail": '{"sum":42}',
    }
    value.update(updates)
    return value


def _mixed_host_peer(
        root: str, intent_id: str, worker_kind: str, target: str,
        remote_program: str, remote_started: Any, remote_finished: Any,
        result_queue: Any) -> None:
    local_interval: tuple[float, float] | None = None
    remote_interval: tuple[float, float] | None = None
    try:
        if worker_kind == "ssh":
            executor = SSHExecutor(
                target, remote_program,
                task_for_attempt=lambda attempt: {
                    "operation": "graph_node", "node_id": attempt["work_id"]},
                timeout_s=30, worker_ref="ssh:SFFPC")

            def run_task(context: dict[str, Any]) -> WorkerResult:
                nonlocal remote_interval
                started = time.monotonic()
                remote_started.set()
                try:
                    return executor(context)
                finally:
                    remote_interval = (started, time.monotonic())
                    remote_finished.set()
        else:
            def run_task(_context: dict[str, Any]) -> WorkerResult:
                nonlocal local_interval
                started = time.monotonic()
                if not remote_started.wait(timeout=35):
                    raise TimeoutError("SSH peer never entered its task")
                if not remote_finished.wait(timeout=35):
                    raise TimeoutError("SSH peer task did not finish")
                local_interval = (started, time.monotonic())
                return WorkerResult("succeeded", detail="local graph-only task")

        result = run_once(
            OutcomeStore(root), intent_id, work_id=(
                "mixed-remote" if worker_kind == "ssh" else "mixed-local"),
            worker_ref=(
                "ssh:SFFPC" if worker_kind == "ssh" else "local:coordinator"),
            executor=run_task)
        result_queue.put({"ok": True, "worker": worker_kind,
                          "result": result, "local_interval": local_interval,
                          "remote_interval": remote_interval})
    except BaseException as exc:
        remote_finished.set()
        result_queue.put({"ok": False, "worker": worker_kind,
                          "error": f"{type(exc).__name__}: {exc}"})


def _fake_ssh(tmp_path: Path, mode: str, *, argv_path: Path | None = None) -> Path:
    capture = ""
    if argv_path is not None:
        capture = (
            f"with open({str(argv_path)!r}, 'w', encoding='utf-8') as f:\n"
            "    json.dump(sys.argv[1:], f)\n")
    response = ""
    if mode == "echo":
        response = (
            "request = json.loads(sys.stdin.buffer.read())\n"
            "response = {\n"
            f"    'schema': {RESPONSE_SCHEMA!r},\n"
            "    **{name: request[name] for name in (\n"
            "        'intent_id', 'work_id', 'attempt_id', 'revision_hash',\n"
            "        'lease_generation', 'worker_ref')},\n"
            "    'outcome': 'succeeded', 'evidence_refs': [],\n"
            "    'detail': '{\"sum\":42}',\n"
            "}\n"
            "sys.stdout.write(json.dumps(response))\n")
    elif mode == "bad_generation":
        response = (
            "request = json.loads(sys.stdin.buffer.read())\n"
            "request['lease_generation'] -= 1\n"
            "response = {\n"
            f"    'schema': {RESPONSE_SCHEMA!r},\n"
            "    **{name: request[name] for name in (\n"
            "        'intent_id', 'work_id', 'attempt_id', 'revision_hash',\n"
            "        'lease_generation', 'worker_ref')},\n"
            "    'outcome': 'succeeded', 'evidence_refs': [], 'detail': None,\n"
            "}\n"
            "sys.stdout.write(json.dumps(response))\n")
    elif mode == "malformed":
        response = "sys.stdin.buffer.read(); sys.stdout.write('{broken')\n"
    elif mode == "oversize":
        response = "sys.stdin.buffer.read(); sys.stdout.write('x' * 10000)\n"
    elif mode == "timeout":
        response = "sys.stdin.buffer.read(); time.sleep(3)\n"
    elif mode == "disconnect":
        response = "sys.stdin.buffer.read(); sys.exit(255)\n"
    else:
        raise AssertionError(mode)
    script = (
        f"#!{sys.executable}\n"
        "import json, sys, time\n"
        + capture + response
    )
    path = tmp_path / f"fake-ssh-{mode}"
    path.write_text(script, encoding="utf-8")
    path.chmod(0o700)
    return path


def _executor(tmp_path, mode="echo", **kwargs):
    ssh = _fake_ssh(tmp_path, mode, argv_path=kwargs.pop("argv_path", None))
    return SSHExecutor(
        "matt@192.168.40.19",
        "/tmp/ozagia-worker-0123456789abcdef/worker.py",
        task_for_attempt=lambda _attempt: {"operation": "checkpointed_add",
                                           "operand": 2},
        checkpoint_for_attempt=lambda _attempt: {"partial_sum": 40},
        ssh_executable=str(ssh), **kwargs)


def test_remote_worker_is_stdlib_checkpointed_graph_operation() -> None:
    request = {
        "schema": REQUEST_SCHEMA,
        "intent_id": "intent-remote",
        "work_id": "work-remote",
        "attempt_id": "attempt-remote",
        "revision_hash": "a" * 64,
        "lease_generation": 4,
        "worker_ref": "ssh:SFFPC",
        "task": {"operation": "checkpointed_add", "operand": 2},
        "checkpoint": {"partial_sum": 40},
    }
    response = ssh_worker.handle_request(request)
    assert response == _response(_attempt(), detail='{"sum":42}')


def test_remote_worker_verifies_portable_checkpoint_scope_and_hash() -> None:
    checkpoint = create_checkpoint(
        assignment_id="ssh-conformance-assignment",
        intent_id="intent-remote", revision_hash="a" * 64,
        worker_id="worker-old", lease_generation=3, checkpoint_seq=1,
        next_node_id="verify", completed_node_ids=["edit"],
        safe_point=True, created_at_ms=100)
    request = {
        "schema": REQUEST_SCHEMA,
        **_attempt(),
        "task": {
            "operation": "inspect_portable_checkpoint",
            "expected_next_node_id": "verify",
        },
        "checkpoint": checkpoint,
    }
    response = ssh_worker.handle_request(request)
    assert response["outcome"] == "succeeded"
    assert json.loads(response["detail"]) == {
        "checkpoint_hash": checkpoint["checkpoint_hash"],
        "completed_node_ids": ["edit"],
        "next_node_id": "verify",
    }


def test_remote_worker_cancellation_acknowledges_process_exit(
        tmp_path: Path) -> None:
    remote_dir = tmp_path / "worker"
    remote_dir.mkdir(mode=0o700)
    remote_dir.chmod(0o700)
    worker = remote_dir / "worker.py"
    worker.write_bytes(Path(inspect.getfile(ssh_worker)).read_bytes())
    token = secrets.token_hex(16)
    request = {
        "schema": REQUEST_SCHEMA,
        **_attempt(),
        "cancel_token": token,
        "task": {"operation": "wait_for_cancel", "duration_ms": 30_000},
        "checkpoint": {},
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", str(worker)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    proc.stdin.write(json.dumps(request).encode())
    proc.stdin.close()
    state_file = remote_dir / ".ozagia-control" / f"{token}.json"
    deadline = time.monotonic() + 3
    while not state_file.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert state_file.exists()

    control = subprocess.run(
        [sys.executable, "-I", "-S", str(worker), "--cancel", token],
        capture_output=True, timeout=5, check=False)
    assert control.returncode == 0
    assert json.loads(control.stdout) == {"status": "cancelled", "token": token}
    assert proc.wait(timeout=2) == 0
    response = json.loads(proc.stdout.read())
    assert response["outcome"] == "cancelled"
    assert "acknowledged cancellation" in response["detail"]
    state = json.loads(state_file.read_text())
    assert state["status"] == "cancelled"


def test_remote_worker_rejects_reused_cancellation_token(
        tmp_path: Path) -> None:
    remote_dir = tmp_path / "worker"
    remote_dir.mkdir(mode=0o700)
    remote_dir.chmod(0o700)
    worker = remote_dir / "worker.py"
    worker.write_bytes(Path(inspect.getfile(ssh_worker)).read_bytes())
    token = secrets.token_hex(16)
    request = {
        "schema": REQUEST_SCHEMA,
        **_attempt(),
        "cancel_token": token,
        "task": {"operation": "checkpointed_add", "operand": 1},
        "checkpoint": {"partial_sum": 0},
    }
    first = subprocess.run(
        [sys.executable, "-I", "-S", str(worker)],
        input=json.dumps(request).encode(), capture_output=True, timeout=5)
    assert first.returncode == 0
    state_file = remote_dir / ".ozagia-control" / f"{token}.json"
    original_state = json.loads(state_file.read_text())
    assert original_state["status"] == "completed"

    replay = subprocess.run(
        [sys.executable, "-I", "-S", str(worker)],
        input=json.dumps(request).encode(), capture_output=True, timeout=5)
    assert replay.returncode == 2
    assert replay.stderr == b"request is invalid\n"
    assert json.loads(state_file.read_text()) == original_state


def test_remote_worker_refuses_cancellation_of_effect_operation(
        tmp_path: Path) -> None:
    remote_dir = tmp_path / "worker"
    remote_dir.mkdir(mode=0o700)
    remote_dir.chmod(0o700)
    worker = remote_dir / "worker.py"
    worker.write_bytes(Path(inspect.getfile(ssh_worker)).read_bytes())
    token = secrets.token_hex(16)
    # The operation is not invoked here; directly verify the control path will
    # never signal a process whose task is outside the cancellable allowlist.
    state_dir = remote_dir / ".ozagia-control"
    state_dir.mkdir(mode=0o700)
    (state_dir / f"{token}.json").write_text(json.dumps({
        "schema": "ozagia.remote_worker.control.v1", "token": token,
        "status": "running", "pid": os.getpid(),
        "start_time": "not-this-worker", "cancellable": False,
    }))
    control = subprocess.run(
        [sys.executable, "-I", "-S", str(worker), "--cancel", token],
        capture_output=True, timeout=5, check=False)
    assert control.returncode == 1
    assert json.loads(control.stdout) == {"status": "unsafe", "token": token}


def test_ssh_executor_sends_payload_only_on_stdin_and_returns_typed_result(
        tmp_path: Path) -> None:
    argv_path = tmp_path / "ssh-argv.json"
    executor = _executor(tmp_path, argv_path=argv_path)
    attempt = _attempt()
    result = executor(attempt)

    assert result == WorkerResult("succeeded", detail='{"sum":42}')
    argv = json.loads(argv_path.read_text(encoding="utf-8"))
    assert argv[-1] == (
        "python3 -I -S /tmp/ozagia-worker-0123456789abcdef/worker.py")
    assert not any("partial_sum" in item or "work-remote" in item
                   for item in argv)


@pytest.mark.parametrize("mode,match", [
    ("bad_generation", "lease_generation does not match"),
    ("malformed", "malformed JSON"),
    ("disconnect", "disconnected"),
    ("oversize", "exceeded its byte limit"),
])
def test_ssh_executor_fails_closed_on_bad_transport_results(
        tmp_path: Path, mode: str, match: str) -> None:
    with pytest.raises(SSHExecutorError, match=match):
        _executor(tmp_path, mode, max_response_bytes=1024)(_attempt())


def test_ssh_executor_timeout_is_bounded(tmp_path: Path) -> None:
    with pytest.raises(SSHExecutorError, match="timed out"):
        _executor(tmp_path, "timeout", timeout_s=0.1)(_attempt())


def test_ssh_disconnect_remains_uncertain_after_reopen_and_is_not_retried(
        tmp_path: Path) -> None:
    """A lost SSH response cannot be converted to success or auto-retry."""
    root = tmp_path / "coordinator-disconnect"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Keep a lost remote result uncertain",
        intent_id="ssh-lost-result")['intent_id']
    work = store.add_work(intent_id, "Run one bounded remote graph task",
                          work_id="ssh-lost-result-work")

    result = run_once(
        store, intent_id, work_id=work["work_id"],
        worker_ref="ssh:SFFPC", executor=_executor(tmp_path, "disconnect"))

    assert result is not None
    assert result["finished"]["outcome"] == "uncertain"
    reopened = OutcomeStore(root)
    state = reopened.materialize()
    attempt = state.attempts[result["attempt"]["attempt_id"]]
    assert attempt.outcome == "uncertain"
    assert state.work[work["work_id"]].state == "waiting"
    # A new coordinator tick must not launch a duplicate while the remote
    # process outcome is unknown; operator reconciliation is still required.
    assert run_once(
        reopened, intent_id, worker_ref="local:coordinator",
        executor=lambda _attempt: WorkerResult("succeeded")) is None
    after = reopened.materialize()
    assert after.cursor == state.cursor
    assert len([item for item in after.attempts.values()
                if item.work_id == work["work_id"]]) == 1


def test_ssh_executor_cooperatively_cancels_and_waits_for_ack(
        tmp_path: Path) -> None:
    ssh = _fake_ssh(tmp_path, "timeout")
    event = threading.Event()
    executor = SSHExecutor(
        "matt@192.168.40.19",
        "/tmp/ozagia-worker-0123456789abcdef/worker.py",
        task_for_attempt=lambda _attempt: {"operation": "checkpointed_add",
                                           "operand": 2},
        ssh_executable=str(ssh), timeout_s=10)

    # The fake SSH command cannot implement the remote cancellation protocol;
    # its cancellation must remain explicitly unconfirmed and fail closed.
    event.set()
    with pytest.raises(SSHExecutorError, match="not acknowledged"):
        executor({**_attempt(), "cancel_event": event})


def test_ssh_executor_rejects_untrusted_target_and_remote_path() -> None:
    task = lambda _attempt: {"operation": "checkpointed_add", "operand": 2}
    with pytest.raises(SSHExecutorError, match="target"):
        SSHExecutor("matt@host;touch /tmp/pwned",
                    "/tmp/ozagia-worker-0123456789abcdef/worker.py", task)
    with pytest.raises(SSHExecutorError, match="remote program"):
        SSHExecutor("matt@192.168.40.19", "/tmp/unsafe;touch file", task)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_ssh_executor_on_remote_host_keeps_journal_on_coordinator(
        tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir}"],
            check=True, timeout=10, capture_output=True)
        created = True
        source = Path(inspect.getfile(ssh_worker)).resolve()
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(source),
             f"{target}:{remote_dir}/worker.py"],
            check=True, timeout=15, capture_output=True)

        root = tmp_path / "coordinator"
        root.mkdir()
        store = OutcomeStore(root)
        intent_id = store.submit_intent(
            "Run deterministic remote graph computation",
            intent_id="ssh-conformance-intent")["intent_id"]
        work = store.add_work(
            intent_id, "Add a checkpointed integer on a remote worker",
            work_id="ssh-conformance-work")
        store.set_workflow_graph(intent_id, {
            work["work_id"]: {
                "schema": NODE_SCHEMA,
                "node_type": "task",
            },
        }, [], idempotency_key="ssh-graph")
        attempt = store.start_attempt(
            intent_id, work["work_id"], attempt_id="ssh-conformance-attempt",
            worker_ref="worker-old", assignment_ref="ssh-conformance-assignment",
            lease_generation=3)
        checkpoint = create_checkpoint(
            assignment_id="ssh-conformance-assignment",
            intent_id=intent_id,
            revision_hash=attempt["revision_hash"],
            worker_id="worker-old", lease_generation=3,
            checkpoint_seq=1, next_node_id=work["work_id"],
            completed_node_ids=["prepare"], safe_point=True, created_at_ms=100)
        recorded = record_checkpoint(store, checkpoint, now_ms=101)
        executor = SSHExecutor(
            target, f"{remote_dir}/worker.py",
            task_for_attempt=lambda _attempt: {
                "operation": "inspect_portable_checkpoint",
                "expected_next_node_id": work["work_id"],
            },
            checkpoint_for_attempt=lambda context: context[
                "portable_checkpoint"],
            timeout_s=30,
        )
        result = resume_once(
            store, intent_id, attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="ssh:SFFPC",
            lease_generation=4, executor=executor, now_ms=102)
        reopened = OutcomeStore(root)
        state = reopened.materialize()
        resumed_attempt = state.attempts[attempt["attempt_id"]]

        assert result["resumed"] is True
        assert result["finished"]["outcome"] == "succeeded"
        assert json.loads(resumed_attempt.detail) == {
            "checkpoint_hash": checkpoint["checkpoint_hash"],
            "completed_node_ids": ["prepare"],
            "next_node_id": work["work_id"],
        }
        assert resumed_attempt.outcome == "succeeded"
        assert resumed_attempt.worker_ref == "ssh:SFFPC"
        assert resumed_attempt.lease_generation == 4
        assert state.work[work["work_id"]].state == "completed"
        assert not state.effects and not state.gates and not state.decisions
        assert reopened.directory.is_relative_to(root)
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_ssh_executor_remote_cancellation_is_acknowledged(
        tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir}"],
            check=True, timeout=10, capture_output=True)
        created = True
        source = Path(inspect.getfile(ssh_worker)).resolve()
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(source),
             f"{target}:{remote_dir}/worker.py"],
            check=True, timeout=15, capture_output=True)
        event = threading.Event()
        timer = threading.Timer(0.5, event.set)
        timer.start()
        executor = SSHExecutor(
            target, f"{remote_dir}/worker.py",
            task_for_attempt=lambda _attempt: {
                "operation": "wait_for_cancel", "duration_ms": 30_000},
            timeout_s=20, worker_ref="ssh:SFFPC")
        result = executor({**_attempt(), "cancel_event": event})
        timer.join(timeout=2)
        assert result.outcome == "cancelled"
        assert result.detail == "remote worker acknowledged cancellation"
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_revocation_interrupt_waits_for_remote_ssh_ack_and_replays_stale(
        tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    assert target.rsplit("@", 1)[-1] == "192.168.40.19"
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir}"],
            check=True, timeout=10, capture_output=True)
        created = True
        source = Path(inspect.getfile(ssh_worker)).resolve()
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(source),
             f"{target}:{remote_dir}/worker.py"],
            check=True, timeout=15, capture_output=True)

        root = tmp_path / "coordinator-revocation"
        root.mkdir()
        store = OutcomeStore(root)
        intent_id = store.submit_intent(
            "Stop a disposable remote task after project revocation",
            project_ref="project-remote",
            intent_id="ssh-revocation-cancel")['intent_id']
        link = store.link_project(
            intent_id, "project-remote", link_id="ssh-revocation-link")
        store.grant_project_scope(
            intent_id, link["link_id"], ["read", "write"])
        work = store.add_work(
            intent_id, "Wait at a cooperative remote cancellation point",
            work_id="ssh-revocation-work", project_ref="project-remote",
            project_link_id=link["link_id"])
        executor = SSHExecutor(
            target, f"{remote_dir}/worker.py",
            task_for_attempt=lambda _attempt: {
                "operation": "wait_for_cancel", "duration_ms": 30_000},
            timeout_s=20, worker_ref="ssh:SFFPC")
        worker_results: list[WorkerResult] = []
        run_results: list[dict[str, Any]] = []
        errors: list[BaseException] = []

        def capture_remote_result(attempt: dict[str, Any]) -> WorkerResult:
            result = executor(attempt)
            worker_results.append(result)
            return result

        def run() -> None:
            try:
                result = run_once(
                    store, intent_id, work_id=work["work_id"],
                    worker_ref="ssh:SFFPC", executor=capture_remote_result)
                assert result is not None
                run_results.append(result)
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        state_query = (
            f"find {remote_dir}/.ozagia-control -maxdepth 1 "
            "-type f -name '*.json' -print -quit")
        deadline = time.monotonic() + 8
        state_path = ""
        while time.monotonic() < deadline:
            probe = subprocess.run(
                ["ssh", *ssh_options, "--", target, state_query],
                check=False, timeout=8, capture_output=True, text=True)
            if probe.returncode == 0 and probe.stdout.strip():
                state_path = probe.stdout.strip()
                break
            time.sleep(0.1)
        assert state_path.startswith(remote_dir + "/.ozagia-control/")
        assert state_path.endswith(".json")
        before_revoke = subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"cat -- {state_path}"],
            check=True, timeout=10, capture_output=True, text=True)
        assert json.loads(before_revoke.stdout)["status"] == "running"
        revision_hash = store.materialize().intent(intent_id).revision_hash
        revoked = store.revoke_project_scope(
            intent_id, link["link_id"], reason="revoke remote test scope")
        interruption = store.interrupt_work(
            intent_id, work["work_id"], "revocation",
            reason="remote scope revoked", revocation_ref=revoked["record_id"],
            expected_revision_hash=revision_hash,
            idempotency_key="interrupt-remote-revocation")
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert not errors
        assert interruption["state"] == "stale"
        assert len(worker_results) == 1
        assert worker_results[0] == WorkerResult(
            "cancelled", detail="remote worker acknowledged cancellation")
        assert run_results[0]["interrupted"] is True
        assert run_results[0]["finished"]["outcome"] == "cancelled"

        remote_state = subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"cat -- {state_path}"],
            check=True, timeout=10, capture_output=True, text=True)
        assert json.loads(remote_state.stdout)["status"] == "cancelled"
        replayed = OutcomeStore(root).materialize()
        assert replayed.work[work["work_id"]].state == "stale"
        assert replayed.attempts[run_results[0]["attempt"]["attempt_id"]].outcome == "cancelled"
        assert not replayed.effects
        assert not OutcomeStore(root).ready_work(intent_id)["items"]
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_two_host_gated_graph_peer_conformance(tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir}"],
            check=True, timeout=10, capture_output=True)
        created = True
        source = Path(inspect.getfile(ssh_worker)).resolve()
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(source),
             f"{target}:{remote_dir}/worker.py"],
            check=True, timeout=15, capture_output=True)

        root = tmp_path / "coordinator"
        root.mkdir()
        store = OutcomeStore(root)

        def add_graph(intent_key: str) -> str:
            n = lambda name: f"{intent_key}-{name}"
            intent_id = store.submit_intent(
                "Run gated two-host graph check",
                intent_id=intent_key)["intent_id"]
            for name in ("route", "first", "second", "join"):
                store.add_work(intent_id, f"Graph node {name}",
                               work_id=n(name))
            store.set_workflow_graph(intent_id, {
                n("route"): {
                    "schema": NODE_SCHEMA, "node_type": "branch",
                    "branch_group": f"{intent_key}-route",
                    "branch_outcomes": ["parallel"],
                    "children_by_outcome": {
                        "parallel": [n("first"), n("second")]},
                },
                n("first"): {"schema": NODE_SCHEMA, "node_type": "task"},
                n("second"): {"schema": NODE_SCHEMA, "node_type": "task"},
                n("join"): {"schema": NODE_SCHEMA, "node_type": "join",
                         "join_policy": "all"},
            }, [
                {"schema": EDGE_SCHEMA, "parent_id": n("route"),
                 "child_id": n("first"), "edge_type": "branch_outcome",
                 "branch_outcome": "parallel"},
                {"schema": EDGE_SCHEMA, "parent_id": n("route"),
                 "child_id": n("second"), "edge_type": "branch_outcome",
                 "branch_outcome": "parallel"},
                {"schema": EDGE_SCHEMA, "parent_id": n("first"),
                 "child_id": n("join"), "edge_type": "depends_on"},
                {"schema": EDGE_SCHEMA, "parent_id": n("second"),
                 "child_id": n("join"), "edge_type": "depends_on"},
            ])
            return intent_id

        denied_id = add_graph("ssh-gate-denied")
        denied_state = store.materialize()
        denied_revision = denied_state.intent(denied_id).revision_hash
        denied_digest = R.workflow_branch_action_digest(
            denied_id, denied_revision, "ssh-gate-denied-route", "parallel")
        store.record_gate(
            denied_id, "denied-route-gate", required=True,
            revision_hash=denied_revision, action_digest=denied_digest,
            target="ssh-gate-denied-route", idempotency_key="denied-gate-request")
        denied_gate = store.materialize().gates["denied-route-gate"].payload
        store.record_decision(
            denied_id, "denied-route-gate", "rejected",
            revision_hash=denied_revision,
            action_digest=denied_gate["action_digest"],
            target=denied_gate["target"],
            idempotency_key="denied-gate-decision", actor="operator")
        local = lambda _attempt: WorkerResult("succeeded")
        assert run_once(store, denied_id, worker_ref="local:coordinator",
                        executor=local) is None
        assert not [item for item in store.materialize().attempts.values()
                    if item.intent_id == denied_id]

        intent_id = add_graph("ssh-two-host")
        state = store.materialize()
        revision_hash = state.intent(intent_id).revision_hash
        digest = R.workflow_branch_action_digest(
            intent_id, revision_hash, "ssh-two-host-route", "parallel")
        store.record_gate(
            intent_id, "approved-route-gate", required=True,
            revision_hash=revision_hash, action_digest=digest,
            target="ssh-two-host-route", idempotency_key="approved-gate-request")
        gate = store.materialize().gates["approved-route-gate"].payload
        decision = store.record_decision(
            intent_id, "approved-route-gate", "approved",
            revision_hash=revision_hash,
            action_digest=gate["action_digest"], target=gate["target"],
            idempotency_key="approved-gate-decision", actor="operator")
        store.select_workflow_branch(
            intent_id, "ssh-two-host-route", "parallel",
            decision_ref=decision["record_id"],
            idempotency_key="approved-route-selection")

        def local_executor(attempt):
            if attempt["work_id"] == "ssh-two-host-join":
                current = OutcomeStore(root).materialize()
                assert all(current.work[node].state == "completed"
                           for node in ("ssh-two-host-first",
                                        "ssh-two-host-second"))
            return WorkerResult("succeeded", detail="local graph node")

        remote_executor = SSHExecutor(
            target, f"{remote_dir}/worker.py",
            task_for_attempt=lambda attempt: {
                "operation": "graph_node", "node_id": attempt["work_id"]},
            timeout_s=30, worker_ref="ssh:SFFPC")
        first = run_once(store, intent_id, worker_ref="local:coordinator",
                         executor=local_executor)
        assert first is not None
        first_node = first["attempt"]["work_id"]
        assert first_node in {"ssh-two-host-first", "ssh-two-host-second"}
        assert store.ready_work(intent_id)["items"]
        second = run_once(store, intent_id, worker_ref="ssh:SFFPC",
                          executor=remote_executor)
        assert second is not None
        second_node = second["attempt"]["work_id"]
        assert second_node in {"ssh-two-host-first", "ssh-two-host-second"}
        assert second_node != first_node
        assert second["finished"]["outcome"] == "succeeded"
        join = run_once(store, intent_id, worker_ref="local:coordinator",
                        executor=local_executor)
        assert join is not None
        assert join["attempt"]["work_id"] == "ssh-two-host-join"

        reopened = OutcomeStore(root)
        final = reopened.materialize()
        attempts = [item for item in final.attempts.values()
                    if item.intent_id == intent_id]
        assert {item.work_id for item in attempts} == {
            "ssh-two-host-first", "ssh-two-host-second", "ssh-two-host-join"}
        assert next(item for item in attempts
                    if item.work_id == second_node).worker_ref == "ssh:SFFPC"
        assert all(item.outcome == "succeeded" for item in attempts)
        assert all(final.work[node].state == "completed"
                   for node in ("ssh-two-host-route", "ssh-two-host-first",
                                "ssh-two-host-second", "ssh-two-host-join"))
        assert run_once(reopened, intent_id, worker_ref="local:coordinator",
                        executor=local_executor) is None
        assert not final.effects

        failure_id = store.submit_intent(
            "Record a bounded remote refusal",
            intent_id="ssh-transport-refusal")["intent_id"]
        work = store.add_work(failure_id, "One remote graph node",
                              work_id="refusal-work")
        refusal = SSHExecutor(
            target, f"{remote_dir}/worker.py",
            task_for_attempt=lambda _attempt: {
                "operation": "not_allowlisted", "node_id": work["work_id"]},
            timeout_s=10, worker_ref="ssh:SFFPC")
        refused = run_once(store, failure_id, worker_ref="ssh:SFFPC",
                           executor=refusal)
        assert refused is not None
        assert refused["finished"]["outcome"] == "uncertain"
        assert OutcomeStore(root).materialize().attempts[
            refused["attempt"]["attempt_id"]].worker_ref == "ssh:SFFPC"
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_concurrent_local_and_ssh_graph_peers_share_coordinator_journal(
        tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    assert target.rsplit("@", 1)[-1] == "192.168.40.19"
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir}"],
            check=True, timeout=10, capture_output=True)
        created = True
        source = Path(inspect.getfile(ssh_worker)).resolve()
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(source),
             f"{target}:{remote_dir}/worker.py"],
            check=True, timeout=15, capture_output=True)

        root = tmp_path / "coordinator"
        root.mkdir()
        store = OutcomeStore(root)
        intent_id = store.submit_intent(
            "Run concurrent graph-only local and SSH peers",
            intent_id="ssh-concurrent-peers")["intent_id"]
        for node in ("route", "local", "remote", "join"):
            store.add_work(intent_id, f"Graph node {node}",
                           work_id=f"mixed-{node}")
        store.set_workflow_graph(intent_id, {
            "mixed-route": {
                "schema": NODE_SCHEMA, "node_type": "branch",
                "branch_group": "mixed-route",
                "branch_outcomes": ["parallel"],
                "children_by_outcome": {
                    "parallel": ["mixed-local", "mixed-remote"]},
            },
            "mixed-local": {"schema": NODE_SCHEMA, "node_type": "task"},
            "mixed-remote": {"schema": NODE_SCHEMA, "node_type": "task"},
            "mixed-join": {"schema": NODE_SCHEMA, "node_type": "join",
                           "join_policy": "all"},
        }, [
            {"schema": EDGE_SCHEMA, "parent_id": "mixed-route",
             "child_id": "mixed-local", "edge_type": "branch_outcome",
             "branch_outcome": "parallel"},
            {"schema": EDGE_SCHEMA, "parent_id": "mixed-route",
             "child_id": "mixed-remote", "edge_type": "branch_outcome",
             "branch_outcome": "parallel"},
            {"schema": EDGE_SCHEMA, "parent_id": "mixed-local",
             "child_id": "mixed-join", "edge_type": "depends_on"},
            {"schema": EDGE_SCHEMA, "parent_id": "mixed-remote",
             "child_id": "mixed-join", "edge_type": "depends_on"},
        ])
        state = store.materialize()
        revision_hash = state.intent(intent_id).revision_hash
        digest = R.workflow_branch_action_digest(
            intent_id, revision_hash, "mixed-route", "parallel")
        store.record_gate(
            intent_id, "mixed-approval", required=True,
            revision_hash=revision_hash, action_digest=digest,
            target="mixed-route", idempotency_key="mixed-gate-request")
        gate = store.materialize().gates["mixed-approval"].payload
        decision = store.record_decision(
            intent_id, "mixed-approval", "approved",
            revision_hash=revision_hash,
            action_digest=gate["action_digest"], target="mixed-route",
            idempotency_key="mixed-gate-decision", actor="operator")
        store.select_workflow_branch(
            intent_id, "mixed-route", "parallel",
            decision_ref=decision["record_id"],
            idempotency_key="mixed-route-selection")

        context = multiprocessing.get_context("spawn")
        remote_started = context.Event()
        remote_finished = context.Event()
        result_queue = context.Queue()
        remote_program = f"{remote_dir}/worker.py"
        peers = [
            context.Process(
                target=_mixed_host_peer,
                args=(str(root), intent_id, kind, target, remote_program,
                      remote_started, remote_finished, result_queue))
            for kind in ("local", "ssh")
        ]
        for peer in peers:
            peer.start()
        for peer in peers:
            peer.join(timeout=45)
        stuck = [peer for peer in peers if peer.is_alive()]
        for peer in stuck:
            peer.terminate()
            peer.join(timeout=2)
        assert not stuck, "mixed local/SSH graph peers exceeded the test bound"
        assert [peer.exitcode for peer in peers] == [0, 0]
        results = []
        for _ in peers:
            try:
                results.append(result_queue.get(timeout=5))
            except Empty as exc:
                pytest.fail(f"peer exited without a result: {exc}")
        result_queue.close()
        assert all(item["ok"] for item in results), results
        by_kind = {item["worker"]: item for item in results}
        local_result = by_kind["local"]["result"]
        ssh_result = by_kind["ssh"]["result"]
        assert local_result is not None and ssh_result is not None
        assert local_result["attempt"]["work_id"] == "mixed-local"
        assert ssh_result["attempt"]["work_id"] == "mixed-remote"
        local_interval = by_kind["local"]["local_interval"]
        remote_interval = by_kind["ssh"]["remote_interval"]
        assert max(local_interval[0], remote_interval[0]) < min(
            local_interval[1], remote_interval[1])
        assert local_result["finished"]["outcome"] == "succeeded"
        assert ssh_result["finished"]["outcome"] == "succeeded"

        def join_executor(_attempt):
            current = OutcomeStore(root).materialize()
            assert current.work["mixed-local"].state == "completed"
            assert current.work["mixed-remote"].state == "completed"
            return WorkerResult("succeeded", detail="join observed both peers")

        join = run_once(store, intent_id, worker_ref="local:coordinator",
                        executor=join_executor)
        assert join is not None
        assert join["attempt"]["work_id"] == "mixed-join"
        final = OutcomeStore(root).materialize()
        assert all(final.work[node].state == "completed" for node in (
            "mixed-route", "mixed-local", "mixed-remote", "mixed-join"))
        assert {item.worker_ref for item in final.attempts.values()
                if item.intent_id == intent_id} >= {
                    "local:coordinator", "ssh:SFFPC"}
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires an explicitly selected remote conformance host",
)
def test_remote_sandbox_generation_fence(tmp_path: Path) -> None:
    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    remote_dir = f"/tmp/ozagia-worker-{secrets.token_hex(8)}"
    ssh_options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "RequestTTY=no", "-o", "ConnectTimeout=5",
    ]
    created = False
    try:
        subprocess.run(
            ["ssh", *ssh_options, "--", target,
             f"mkdir -m 700 -- {remote_dir} {remote_dir}/sandbox"],
            check=True, timeout=10, capture_output=True)
        created = True
        fixture = Path(__file__).parent / "fixtures" / "remote_fence_worker.py"
        subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=yes", "--", str(fixture),
             f"{target}:{remote_dir}/fence_worker.py"],
            check=True, timeout=15, capture_output=True)

        command = f"python3 -I -S {remote_dir}/fence_worker.py"

        def invoke(payload: dict[str, object], *, accepted: bool = True):
            result = subprocess.run(
                ["ssh", *ssh_options, "--", target, command],
                input=json.dumps(payload, separators=(",", ":")).encode(),
                check=False, timeout=10, capture_output=True)
            assert len(result.stdout) <= 4097
            if not accepted:
                assert result.returncode != 0
                assert result.stdout == b""
                return None
            assert result.returncode == 0, result.stderr
            response = json.loads(result.stdout)
            assert isinstance(response, dict) and response.get("ok") is True
            return response

        initialized = invoke({"operation": "initialize", "content": "baseline"})
        baseline_hash = initialized["sha256"]
        assert initialized["generation"] == 1
        advanced = invoke({
            "operation": "advance", "expected_generation": 1})
        assert advanced == {
            "ok": True, "generation": 2, "sha256": baseline_hash}

        # New SSH processes reopen the file-backed state. A stale generation
        # cannot replace the target after generation 2 is recorded.
        invoke({
            "operation": "replace", "generation": 1,
            "base_sha256": baseline_hash, "content": "stale-write",
        }, accepted=False)
        after_stale = invoke({"operation": "inspect"})
        assert after_stale == {
            "ok": True, "generation": 2, "sha256": baseline_hash,
            "content": "baseline"}

        # A current lease still cannot replace a target whose base hash differs.
        invoke({
            "operation": "replace", "generation": 2,
            "base_sha256": "0" * 64, "content": "wrong-base-write",
        }, accepted=False)
        after_conflict = invoke({"operation": "inspect"})
        assert after_conflict == after_stale

        written = invoke({
            "operation": "replace", "generation": 2,
            "base_sha256": baseline_hash, "content": "generation-two",
        })
        assert written["generation"] == 2
        reopened = invoke({"operation": "inspect"})
        assert reopened == {
            "ok": True, "generation": 2,
            "sha256": written["sha256"], "content": "generation-two"}
        invoke({
            "operation": "advance", "expected_generation": 1,
        }, accepted=False)
    finally:
        if created:
            subprocess.run(
                ["ssh", *ssh_options, "--", target,
                 f"rm -rf -- {remote_dir}"],
                check=True, timeout=10, capture_output=True)
