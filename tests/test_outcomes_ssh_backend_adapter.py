from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import threading
import time

import pytest

from ozagia.core.outcomes.effects import EffectUncertainError
from ozagia.core.outcomes.errors import (
    OutcomeConflictError, OutcomeStaleError, OutcomeTransitionError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.worker import WorkerResult, run_once
from ozagia.integrations.outcomes.ssh_backend_adapter import SSHJsonBackendAdapter


def _fixture(tmp_path: Path) -> tuple[OutcomeStore, str, str, str, str, bytes, str]:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Replace disposable remote JSON document", project_ref="project-ssh",
        intent_id="intent-ssh-backend")["intent_id"]
    link = "link-ssh-backend"
    store.link_project(intent, "project-ssh", link_id=link)
    store.grant_project_scope(intent, link, ["write"])
    token = secrets.token_hex(16)
    initial = b'{"status":"open","title":"before"}\n'
    mapping = store.bind_project_backend(
        intent, "project-ssh", f"ssh-json-192.168.40.19-{token}",
        "issue.json", hashlib.sha256(initial).hexdigest(),
        capabilities={"write": True})
    work = store.add_work(intent, "Update remote issue")
    attempt = store.start_attempt(intent, work["work_id"])
    return (store, intent, attempt["attempt_id"], mapping["mapping_id"],
            link, initial, token)


def _sandbox(token: str, content: bytes) -> Path:
    root = Path("/tmp") / f"ozagia-project-{token}"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    (root / "issue.json").write_bytes(content)
    (root / "issue.json").chmod(0o600)
    return root


def _fake_ssh(path: Path) -> Path:
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from ozagia.integrations.outcomes.ssh_worker import handle_request\n"
        "request = json.loads(sys.stdin.buffer.read())\n"
        "sys.stdout.write(json.dumps(handle_request(request), separators=(',', ':'), sort_keys=True))\n",
        encoding="utf-8")
    path.chmod(0o700)
    return path


def _adapter(tmp_path: Path, token: str) -> SSHJsonBackendAdapter:
    ssh = _fake_ssh(tmp_path / "fake-ssh")
    return SSHJsonBackendAdapter(
        "matt@192.168.40.19",
        "/tmp/ozagia-worker-0123456789abcdef/worker.py", token,
        ssh_executable=str(ssh))


def test_ssh_backend_refuses_wrong_host_and_mapping_scope(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="restricted to 192.168.40.19"):
        SSHJsonBackendAdapter(
            "matt@192.168.40.20",
            "/tmp/ozagia-worker-0123456789abcdef/worker.py", "a" * 32)


def test_ssh_backend_stale_generation_and_base_do_not_mutate_target(
        tmp_path: Path) -> None:
    store, intent, attempt, mapping, link, initial, token = _fixture(tmp_path)
    root = _sandbox(token, initial)
    adapter = _adapter(tmp_path, token)
    target = root / "issue.json"
    try:
        with pytest.raises(OutcomeStaleError, match="lease generation"):
            adapter.apply(store, intent, attempt, mapping, 1, link,
                          "effect-stale-generation", {"status": "closed"},
                          lease_generation=99)
        assert target.read_bytes() == initial
        assert store.inspect(intent)["effects"] == []

        external = b'{"status":"external"}\n'
        target.write_bytes(external)
        result = adapter.apply(
            store, intent, attempt, mapping, 1, link,
            "effect-stale-base", {"status": "closed"})
        assert result["state"] == "failed"
        assert result["resolution"] == "cas_conflict"
        assert target.read_bytes() == external
        assert store.inspect(intent)["backend_mappings"][0]["mapping_revision"] == 1
    finally:
        shutil.rmtree(root)


def test_ssh_backend_revoked_scope_refuses_before_remote_mutation(
        tmp_path: Path) -> None:
    store, intent, attempt, mapping, link, initial, token = _fixture(tmp_path)
    root = _sandbox(token, initial)
    adapter = _adapter(tmp_path, token)
    try:
        store.revoke_project_scope(intent, link, reason="test revocation")
        with pytest.raises(OutcomeStaleError):
            adapter.apply(store, intent, attempt, mapping, 1, link,
                          "effect-revoked-scope", {"status": "closed"})
        assert (root / "issue.json").read_bytes() == initial
        assert store.inspect(intent)["effects"] == []
    finally:
        shutil.rmtree(root)


@pytest.mark.parametrize("remote_state", ["no_write", "applied"])
def test_ssh_backend_journaled_cancellation_flows_through_run_once(
        tmp_path: Path, remote_state: str) -> None:
    """A canonical cancellation request signals SSH and resolves from receipt."""
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Cancel a disposable remote JSON write", project_ref="project-ssh",
        intent_id="intent-ssh-cancel-request")["intent_id"]
    link = "link-ssh-cancel-request"
    store.link_project(intent, "project-ssh", link_id=link)
    store.grant_project_scope(intent, link, ["write"])
    token = secrets.token_hex(16)
    initial = b'{"status":"open","title":"before"}\n'
    mapping = store.bind_project_backend(
        intent, "project-ssh", f"ssh-json-192.168.40.19-{token}",
        "issue.json", hashlib.sha256(initial).hexdigest(),
        capabilities={"write": True})
    work = store.add_work(intent, "Update remote issue")
    remote_root = _sandbox(token, initial)
    adapter = _adapter(tmp_path, token)
    remote_started = threading.Event()

    def fake_remote(task, _attempt, *, cancel_event=None):
        remote_started.set()
        assert cancel_event is not None and cancel_event.wait(5)
        if remote_state == "no_write":
            return {
                "state": "no_write",
                "request_digest": task["request_digest"],
                "expected_base": task["expected_base"],
                "observed_revision": task["expected_base"],
                "new_revision": None,
                "target": "issue.json",
                "cancelled": True,
            }
        encoded = (json.dumps({"status": "closed"}, sort_keys=True,
                              ensure_ascii=False, indent=2) + "\n").encode()
        (remote_root / "issue.json").write_bytes(encoded)
        revision = hashlib.sha256(encoded).hexdigest()
        return {
            "state": "applied",
            "request_digest": task["request_digest"],
            "expected_base": task["expected_base"],
            "observed_revision": revision,
            "new_revision": revision,
            "target": "issue.json",
            "cancelled": False,
        }

    adapter._executor = fake_remote
    run_result: list[dict[str, object]] = []
    run_error: list[BaseException] = []

    def execute() -> None:
        try:
            run_result.append(run_once(
                store, intent, worker_ref="ssh:SFFPC",
                executor=lambda attempt: (
                    WorkerResult(
                        "cancelled" if adapter.apply(
                            store, intent, attempt["attempt_id"],
                            mapping["mapping_id"], 1, link,
                            "effect-journaled-cancel",
                            {"status": "closed"},
                            lease_generation=attempt["lease_generation"],
                            cancel_event=attempt["cancel_event"]
                        )["state"] == "cancelled" else "succeeded")),
                work_id=work["work_id"]))
        except BaseException as exc:
            run_error.append(exc)

    thread = threading.Thread(target=execute)
    thread.start()
    try:
        assert remote_started.wait(5)
        state = store.materialize()
        attempt = next(item for item in state.attempts.values()
                       if item.intent_id == intent)
        effect = next(item for item in state.effects.values()
                      if item.intent_id == intent)
        request = store.request_work_cancellation(
            intent, work["work_id"], attempt.attempt_id,
            cause="operator_stop", reason="operator requested stop",
            effect_ref=effect.record_id,
            expected_revision_hash=attempt.revision_hash,
            lease_generation=attempt.lease_generation,
            idempotency_key="cancel-exact-remote-effect")
        assert request["status"] == "pending"
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert not run_error
        assert len(run_result) == 1
        reopened = OutcomeStore(root, state_dir=root / ".ozagia")
        final = reopened.materialize()
        cancellation = final.cancellation_requests[request["request_ref"]]
        assert cancellation.payload["status"] == "resolved"
        terminal = sorted(
            (item for item in final.effects.values()
             if item.intent_id == intent
             and item.payload.get("effect_key") == "effect-journaled-cancel"),
            key=lambda item: item.seq)[-1]
        if remote_state == "no_write":
            assert terminal.payload["state"] == "failed"
            assert final.work[work["work_id"]].state == "cancelled"
            assert final.attempts[attempt.attempt_id].outcome == "cancelled"
            assert (remote_root / "issue.json").read_bytes() == initial
        else:
            assert terminal.payload["state"] == "applied"
            assert final.work[work["work_id"]].state == "cancelled"
            assert final.attempts[attempt.attempt_id].outcome == "cancelled"
            assert hashlib.sha256(
                (remote_root / "issue.json").read_bytes()).hexdigest() == \
                terminal.payload["observed_receipt"]["new_backend_revision"]
    finally:
        thread.join(timeout=10)
        shutil.rmtree(remote_root)


def test_ssh_backend_reconciles_remote_receipt_after_coordinator_reopen(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, intent, attempt, mapping, link, initial, token = _fixture(tmp_path)
    root = _sandbox(token, initial)
    adapter = _adapter(tmp_path, token)
    desired = {"status": "closed", "title": "after"}
    expected = (json.dumps(desired, ensure_ascii=False, sort_keys=True,
                           indent=2) + "\n").encode()

    def lose_terminal(*_args, **_kwargs):
        raise RuntimeError("simulated coordinator crash")

    monkeypatch.setattr(store, "complete_backend_effect", lose_terminal)
    try:
        with pytest.raises(EffectUncertainError, match="coordinator receipt"):
            adapter.apply(store, intent, attempt, mapping, 1, link,
                          "effect-remote-reconcile", desired)
        assert (root / "issue.json").read_bytes() == expected
        assert store.inspect(intent)["effects"][-1]["state"] == "intended"

        reopened = OutcomeStore(store.root, state_dir=store.directory)
        result = adapter.reconcile(
            reopened, intent, attempt, mapping, 1, link,
            "effect-remote-reconcile", desired)
        assert result["state"] == "applied"
        assert result["resolution"] == "observed_applied"
        assert (root / "issue.json").read_bytes() == expected
        assert reopened.inspect(intent)["backend_mappings"][0][
            "mapping_revision"] == 2
    finally:
        shutil.rmtree(root)


@pytest.mark.parametrize("remote_committed", [False, True])
def test_ssh_partition_keeps_cancellation_pending_then_reconciles_after_reopen(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        remote_committed: bool) -> None:
    """A lost SSH response stays uncertain until the same receipt is reachable."""
    store, intent, attempt, mapping, link, initial, token = _fixture(tmp_path)
    remote_root = _sandbox(token, initial)
    adapter = _adapter(tmp_path, token)
    original_executor = adapter._executor
    desired = {"status": "closed", "title": "after partition"}
    encoded = (json.dumps(desired, ensure_ascii=False, sort_keys=True,
                          indent=2) + "\n").encode()

    def commit_then_drop_response(task, identity, *, cancel_event=None):
        if task.get("operation") == "replace_json":
            if remote_committed:
                original_executor(task, identity, cancel_event=cancel_event)
            raise EffectUncertainError(
                "remote backend operation is uncertain; reconcile before retry")
        return original_executor(task, identity, cancel_event=cancel_event)

    monkeypatch.setattr(adapter, "_executor", commit_then_drop_response)
    try:
        with pytest.raises(EffectUncertainError, match="reconcile before retry"):
            adapter.apply(store, intent, attempt, mapping, 1, link,
                          "effect-partition-cancel", desired)
        assert (remote_root / "issue.json").read_bytes() == (
            encoded if remote_committed else initial)
        prepared = store.materialize().effects
        unresolved = sorted(
            (item for item in prepared.values()
             if item.intent_id == intent
             and item.payload.get("effect_key") == "effect-partition-cancel"),
            key=lambda item: item.seq)[-1]
        assert unresolved.payload["state"] == "intended"
        cancellation = store.request_work_cancellation(
            intent, store.materialize().attempts[attempt].work_id, attempt,
            cause="operator_stop", reason="stop after response loss",
            effect_ref=unresolved.record_id,
            expected_revision_hash=store.materialize().attempts[
                attempt].revision_hash,
            lease_generation=store.materialize().attempts[
                attempt].lease_generation,
            idempotency_key="partition-cancellation")

        reopened = OutcomeStore(store.root, state_dir=store.directory)
        def unavailable(*_args, **_kwargs):
            raise EffectUncertainError("simulated SSH partition")

        monkeypatch.setattr(adapter, "_executor", unavailable)
        with pytest.raises(EffectUncertainError, match="simulated SSH partition"):
            adapter.reconcile(reopened, intent, attempt, mapping, 1, link,
                              "effect-partition-cancel", desired)
        still_pending = OutcomeStore(store.root, state_dir=store.directory).materialize()
        latest = sorted(
            (item for item in still_pending.effects.values()
             if item.intent_id == intent
             and item.payload.get("effect_key") == "effect-partition-cancel"),
            key=lambda item: item.seq)[-1]
        assert latest.payload["state"] == "intended"
        assert still_pending.cancellation_requests[
            cancellation["request_ref"]].payload["status"] == "pending"
        assert still_pending.work[still_pending.attempts[attempt].work_id].state == "running"

        monkeypatch.setattr(adapter, "_executor", original_executor)
        recovered_store = OutcomeStore(store.root, state_dir=store.directory)
        result = adapter.reconcile(
            recovered_store, intent, attempt, mapping, 1, link,
            "effect-partition-cancel", desired)
        final = OutcomeStore(store.root, state_dir=store.directory).materialize()
        latest = sorted(
            (item for item in final.effects.values()
             if item.intent_id == intent
             and item.payload.get("effect_key") == "effect-partition-cancel"),
            key=lambda item: item.seq)[-1]
        expected_effect = "applied" if remote_committed else "failed"
        assert result["state"] == expected_effect
        assert latest.payload["state"] == expected_effect
        assert final.cancellation_requests[
            cancellation["request_ref"]].payload["status"] == "resolved"
        assert final.work[final.attempts[attempt].work_id].state == "cancelled"
        assert final.attempts[attempt].outcome == "cancelled"
        assert (remote_root / "issue.json").read_bytes() == (
            encoded if remote_committed else initial)
    finally:
        shutil.rmtree(remote_root)


def test_remote_reconcile_on_replacement_lease_tombstones_delayed_old_write() -> None:
    from ozagia.core import contracts as C
    from ozagia.integrations.outcomes.ssh_worker import handle_request
    from ozagia.integrations.outcomes.ssh_executor import REQUEST_SCHEMA
    import secrets

    token = secrets.token_hex(16)
    initial = b'{"status":"open"}\n'
    root = _sandbox(token, initial)
    document = {"status": "closed"}
    desired = (json.dumps(document, sort_keys=True, indent=2) + "\n").encode()
    request_payload = {"operation": "replace_json", "document": document,
                       "project_token": token}
    digest = C.content_hash({
        "schema": "ozagia.backend-effect.v1", "mapping_id": "mapping-remote",
        "backend_ref": "issue.json", "mapping_revision": 1,
        "link_id": "link-remote", "request": request_payload})
    identity = {
        "schema": REQUEST_SCHEMA, "intent_id": "intent-remote",
        "work_id": "work-remote", "attempt_id": "attempt-remote",
        "revision_hash": "c" * 64, "lease_generation": 1,
        "worker_ref": "ssh:SFFPC", "checkpoint": {},
    }
    base = hashlib.sha256(initial).hexdigest()
    task = {"project_token": token, "request_digest": digest,
            "expected_base": base, "document": document,
            "mapping_id": "mapping-remote", "backend_ref": "issue.json",
            "mapping_revision": 1, "link_id": "link-remote"}
    try:
        replacement_identity = {
            **identity, "lease_generation": 2, "worker_ref": "worker-new",
        }
        fence_receipt = handle_request({**replacement_identity, "task": {
            "operation": "fence_generation", "project_token": token,
            "mapping_id": "mapping-remote", "backend_ref": "issue.json",
            "mapping_revision": 1, "link_id": "link-remote",
            "previous_worker_ref": "ssh:SFFPC", "previous_generation": 1,
        }})
        assert json.loads(fence_receipt["detail"])["state"] == "fenced"
        stale_document = {"status": "stale-new-digest"}
        stale_payload = {"operation": "replace_json", "document": stale_document,
                         "project_token": token}
        stale_digest = C.content_hash({
            "schema": "ozagia.backend-effect.v1", "mapping_id": "mapping-remote",
            "backend_ref": "issue.json", "mapping_revision": 1,
            "link_id": "link-remote", "request": stale_payload})
        with pytest.raises(ValueError, match="lease generation is stale"):
            handle_request({**identity, "task": {
                **task, "operation": "replace_json",
                "request_digest": stale_digest, "document": stale_document}})
        # Reconnection occurs under the replacement lease. Reconciliation
        # establishes a durable no-write receipt for the old exact action.
        reconciled = handle_request({**replacement_identity, "task": {
            **task, "operation": "reconcile_json"}})
        assert reconciled["lease_generation"] == 2
        assert json.loads(reconciled["detail"])["state"] == "no_write"
        assert (root / "issue.json").read_bytes() == initial

        delayed_before_replacement_write = handle_request({**identity, "task": {
            **task, "operation": "replace_json"}})
        old_receipt = json.loads(delayed_before_replacement_write["detail"])
        assert delayed_before_replacement_write["lease_generation"] == 1
        assert old_receipt["state"] == "no_write"
        assert old_receipt["observed_revision"] == base
        assert (root / "issue.json").read_bytes() == initial

        # The replacement lease can make a different, current action against
        # the still-current base. A delayed generation-1 request for its old
        # action must honor the tombstone and leave the replacement result.
        replacement_document = {"status": "replacement"}
        replacement_payload = {
            "operation": "replace_json", "document": replacement_document,
            "project_token": token,
        }
        replacement_digest = C.content_hash({
            "schema": "ozagia.backend-effect.v1",
            "mapping_id": "mapping-remote", "backend_ref": "issue.json",
            "mapping_revision": 1, "link_id": "link-remote",
            "request": replacement_payload,
        })
        replacement_task = {
            "project_token": token, "request_digest": replacement_digest,
            "expected_base": base, "document": replacement_document,
            "mapping_id": "mapping-remote", "backend_ref": "issue.json",
            "mapping_revision": 1, "link_id": "link-remote",
            "operation": "replace_json",
        }
        committed = handle_request({**replacement_identity,
                                    "task": replacement_task})
        replacement_bytes = (json.dumps(
            replacement_document, sort_keys=True, indent=2) + "\n").encode()
        assert json.loads(committed["detail"])["state"] == "applied"
        assert (root / "issue.json").read_bytes() == replacement_bytes

        delayed = handle_request({**identity, "task": {
            **task, "operation": "replace_json"}})
        delayed_receipt = json.loads(delayed["detail"])
        assert delayed["lease_generation"] == 1
        assert delayed_receipt["state"] == "no_write"
        assert delayed_receipt["observed_revision"] == hashlib.sha256(
            replacement_bytes).hexdigest()
        assert (root / "issue.json").read_bytes() == replacement_bytes
        assert desired != initial

        # A different, subsequent attempt has its own durable generation
        # stream and can safely begin at generation one on the same mapping.
        next_identity = {**identity, "attempt_id": "attempt-independent",
                         "worker_ref": "worker-independent"}
        next_document = {"status": "independent"}
        next_payload = {"operation": "replace_json", "document": next_document,
                        "project_token": token}
        next_digest = C.content_hash({
            "schema": "ozagia.backend-effect.v1", "mapping_id": "mapping-remote",
            "backend_ref": "issue.json", "mapping_revision": 2,
            "link_id": "link-remote", "request": next_payload})
        next_task = {**task, "operation": "replace_json",
                     "request_digest": next_digest,
                     "expected_base": hashlib.sha256(replacement_bytes).hexdigest(),
                     "document": next_document, "mapping_revision": 2}
        independent = handle_request({**next_identity, "task": next_task})
        assert json.loads(independent["detail"])["state"] == "applied"
    finally:
        shutil.rmtree(root)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires explicitly selected SSH conformance host",
)
def test_ssh_backend_actual_host_disposable_project_smoke(
        tmp_path: Path) -> None:
    import inspect
    import secrets
    import subprocess

    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    assert target.rsplit("@", 1)[-1] == "192.168.40.19"
    worker_token = secrets.token_hex(8)
    project_token = secrets.token_hex(16)
    remote_dir = f"/tmp/ozagia-worker-{worker_token}"
    project_dir = f"/tmp/ozagia-project-{project_token}"
    options = ["-T", "-o", "BatchMode=yes", "-o",
               "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes",
               "-o", "PermitLocalCommand=no", "-o", "RequestTTY=no",
               "-o", "ConnectTimeout=5"]
    created_worker = created_project = False
    try:
        subprocess.run(["ssh", *options, "--", target,
                        f"mkdir -m 700 -- {remote_dir} {project_dir}"],
                           check=True, timeout=20, capture_output=True)
        created_worker = created_project = True
        initial = b'{"status":"open","title":"before"}\n'
        stage = subprocess.run(
            ["ssh", *options, "--", target,
             f"umask 077; printf '%s\\n' '{initial.decode().rstrip()}' > {project_dir}/issue.json; chmod 600 {project_dir}/issue.json"],
            check=True, timeout=10, capture_output=True)
        del stage
        source = Path(inspect.getfile(__import__(
            "ozagia.integrations.outcomes.ssh_worker", fromlist=["main"]))).resolve()
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o",
                        "StrictHostKeyChecking=yes", "--", str(source),
                        f"{target}:{remote_dir}/worker.py"],
                           check=True, timeout=30, capture_output=True)
        root = tmp_path / "coordinator"
        root.mkdir()
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent("Update disposable remote JSON",
                                     project_ref="ssh-json-project",
                                     intent_id="ssh-json-intent")["intent_id"]
        link = "ssh-json-link"
        store.link_project(intent, "ssh-json-project", link_id=link)
        store.grant_project_scope(intent, link, ["write"])
        mapping = store.bind_project_backend(
            intent, "ssh-json-project",
            f"ssh-json-192.168.40.19-{project_token}", "issue.json",
            hashlib.sha256(initial).hexdigest(), capabilities={"write": True})
        work = store.add_work(intent, "Write remote disposable JSON")
        attempt = store.start_attempt(
            intent, work["work_id"], worker_ref="worker-old",
            assignment_ref="assignment-ssh-smoke", lease_generation=1)
        real_ssh = shutil.which("ssh")
        assert real_ssh is not None
        drop_reply = tmp_path / "drop-first-ssh-reply"
        drop_reply.write_text(
            f"#!{sys.executable}\n"
            "import subprocess, sys\n"
            f"real = {real_ssh!r}\n"
            "args = sys.argv[1:]\n"
            "payload = sys.stdin.buffer.read()\n"
            "result = subprocess.run([real, *args], input=payload, "
            "stdout=subprocess.PIPE, stderr=subprocess.PIPE)\n"
            "if result.returncode or any('--cancel' in arg for arg in args):\n"
            "    sys.stdout.buffer.write(result.stdout)\n"
            "    sys.stderr.buffer.write(result.stderr)\n"
            "    raise SystemExit(result.returncode)\n"
            "raise SystemExit(255)\n",
            encoding="utf-8")
        drop_reply.chmod(0o700)
        adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token,
            ssh_executable=str(drop_reply))
        desired = {"status": "closed"}
        with pytest.raises(EffectUncertainError,
                           match="reconcile before retry"):
            adapter.apply(
                store, intent, attempt["attempt_id"], mapping["mapping_id"], 1,
                link, "ssh-json-smoke-effect", desired)
        assert store.inspect(intent)["effects"][-1]["state"] == "intended"
        reopened = OutcomeStore(root, state_dir=root / ".ozagia")
        # Reconnect with the normal strict-host-key SSH path and reconcile the
        # real remote receipt; do not repeat the target mutation.
        adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token)
        result = adapter.reconcile(
            reopened, intent, attempt["attempt_id"], mapping["mapping_id"], 1,
            link, "ssh-json-smoke-effect", desired)
        assert result["state"] == "applied"
        assert result["resolution"] == "observed_applied"
        assert reopened.inspect(intent)["effects"][-1]["state"] == "applied"
        assert reopened.inspect(intent)["backend_mappings"][0][
            "mapping_revision"] == 2

        # Re-send the exact generation-1 prepared request after the canonical
        # attempt has been handed to generation 2. The remote receipt must
        # make this delayed duplicate harmless even though the worker has no
        # general remote lease high-water fence.
        from ozagia.core.outcomes.portable_checkpoint import (
            create_checkpoint, record_checkpoint, replace_attempt_worker,
        )
        from ozagia.integrations.outcomes.ssh_backend_adapter import _attempt_context

        old_attempt = reopened.materialize().attempts[attempt["attempt_id"]]
        checkpoint = create_checkpoint(
            assignment_id=old_attempt.assignment_ref,
            intent_id=intent,
            revision_hash=old_attempt.revision_hash,
            worker_id=old_attempt.worker_ref,
            lease_generation=old_attempt.lease_generation,
            checkpoint_seq=1, next_node_id="verify",
            completed_node_ids=[], safe_point=True, created_at_ms=1)
        recorded = record_checkpoint(reopened, checkpoint, now_ms=1)

        def fence_with(candidate: SSHJsonBackendAdapter):
            return lambda old_attempt, backend, worker, generation, scope: \
                candidate.fence_generation(
                    reopened, intent, old_attempt.attempt_id,
                    backend.payload["mapping_id"],
                    backend.payload["mapping_revision"], scope or link,
                    worker, generation)

        unavailable = tmp_path / "unavailable-ssh-fence"
        unavailable.write_text(
            f"#!{sys.executable}\n"
            "import sys\nsys.stderr.write('ssh: simulated connection loss\\n')\n"
            "raise SystemExit(255)\n", encoding="utf-8")
        unavailable.chmod(0o700)
        timed_adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token,
            ssh_executable=str(unavailable), timeout_s=2)
        with pytest.raises(EffectUncertainError, match="reconcile before retry"):
            replace_attempt_worker(
                reopened, intent, attempt["attempt_id"],
                checkpoint_ref=recorded["event_ref"],
                replacement_worker_ref="worker-new", lease_generation=2,
                scope_link_id=link, remote_fence=fence_with(timed_adapter),
                now_ms=2)
        # Reopen while the host is unavailable. The canonical request remains
        # pending and generation 1 remains current after process restart.
        reopened = OutcomeStore(root, state_dir=root / ".ozagia")
        assert reopened.materialize().attempts[attempt["attempt_id"]].lease_generation == 1
        pending_kinds = [record.payload.get("kind") for record in
                         reopened.materialize().records
                         if record.payload.get("kind") is not None]
        assert "assignment.remote_fence_requested" in pending_kinds
        assert "assignment.remote_fence_recorded" not in pending_kinds

        callback_calls = []

        def competing_fence(*_args):
            callback_calls.append(True)
            return {"state": "fenced", "worker_ref": "worker-other",
                    "lease_generation": 2}

        with pytest.raises(OutcomeConflictError, match="different request"):
            replace_attempt_worker(
                reopened, intent, attempt["attempt_id"],
                checkpoint_ref=recorded["event_ref"],
                replacement_worker_ref="worker-other", lease_generation=2,
                scope_link_id=link, remote_fence=competing_fence, now_ms=2)
        assert callback_calls == []

        blocked_remote_call = tmp_path / "blocked-remote-call"
        blocked_ssh = tmp_path / "must-not-call-ssh"
        blocked_ssh.write_text(
            f"#!{sys.executable}\n"
            "from pathlib import Path\n"
            f"Path({str(blocked_remote_call)!r}).write_text('called')\n"
            "raise SystemExit(255)\n", encoding="utf-8")
        blocked_ssh.chmod(0o700)
        blocked_adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token,
            ssh_executable=str(blocked_ssh))
        with pytest.raises(OutcomeTransitionError, match="effects are blocked"):
            blocked_adapter.apply(
                reopened, intent, attempt["attempt_id"], mapping["mapping_id"],
                2, link, "ssh-json-fence-pending-effect", {"status": "blocked"})
        assert not blocked_remote_call.exists()
        with pytest.raises(OutcomeTransitionError, match="cannot finish"):
            reopened.finish_attempt(
                intent, attempt["attempt_id"], "failed", detail="test",
                lease_generation=1, now_ms=2)

        real_ssh = shutil.which("ssh")
        assert real_ssh is not None
        drop_fence_reply = tmp_path / "drop-fence-reply"
        drop_fence_reply.write_text(
            f"#!{sys.executable}\n"
            "import subprocess, sys\n"
            f"real = {real_ssh!r}\n"
            "payload = sys.stdin.buffer.read()\n"
            "result = subprocess.run([real, *sys.argv[1:]], input=payload, "
            "stdout=subprocess.PIPE, stderr=subprocess.PIPE)\n"
            "raise SystemExit(result.returncode or 255)\n",
            encoding="utf-8")
        drop_fence_reply.chmod(0o700)
        lost_reply_adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token,
            ssh_executable=str(drop_fence_reply))
        with pytest.raises(EffectUncertainError, match="reconcile before retry"):
            replace_attempt_worker(
                reopened, intent, attempt["attempt_id"],
                checkpoint_ref=recorded["event_ref"],
                replacement_worker_ref="worker-new", lease_generation=2,
                scope_link_id=link,
                remote_fence=fence_with(lost_reply_adapter), now_ms=2)
        # The remote host may have committed the fence even though the SSH
        # response was lost. Reopen the coordinator again before reconciliation.
        reopened = OutcomeStore(root, state_dir=root / ".ozagia")
        assert reopened.materialize().attempts[attempt["attempt_id"]].lease_generation == 1
        pending_kinds = [record.payload.get("kind") for record in
                         reopened.materialize().records
                         if record.payload.get("kind") is not None]
        assert "assignment.remote_fence_requested" in pending_kinds
        assert "assignment.remote_fence_recorded" not in pending_kinds

        replace_attempt_worker(
            reopened, intent, attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=2,
            scope_link_id=link,
            remote_fence=fence_with(adapter), now_ms=2)
        mapping_row = reopened.materialize().backend_mappings[mapping["mapping_id"]]
        original_request = {
            "operation": "replace_json", "document": desired,
            "project_token": project_token,
        }
        digest = SSHJsonBackendAdapter._request_digest(
            mapping["mapping_id"], "issue.json", 1, link, original_request)
        replay = adapter._executor({
            **original_request, "request_digest": digest,
            "expected_base": hashlib.sha256(initial).hexdigest(),
            "mapping_id": mapping["mapping_id"],
            "backend_ref": "issue.json", "mapping_revision": 1,
            "link_id": link,
        }, _attempt_context(old_attempt))
        assert replay["state"] == "applied"
        assert replay["request_digest"] == digest
        assert mapping_row.payload["mapping_revision"] == 2
        stale_document = {"status": "old-generation-new-digest"}
        stale_request = {"operation": "replace_json",
                         "document": stale_document,
                         "project_token": project_token}
        stale_digest = SSHJsonBackendAdapter._request_digest(
            mapping["mapping_id"], "issue.json", 1, link, stale_request)
        with pytest.raises(EffectUncertainError, match="reconcile before retry"):
            adapter._executor({
                **stale_request, "request_digest": stale_digest,
                "expected_base": hashlib.sha256(initial).hexdigest(),
                "mapping_id": mapping["mapping_id"],
                "backend_ref": "issue.json", "mapping_revision": 1,
                "link_id": link,
            }, _attempt_context(old_attempt))
        observed = subprocess.run(
            ["ssh", *options, "--", target,
             f"cat -- {project_dir}/issue.json"],
            check=True, timeout=10, capture_output=True).stdout
        assert json.loads(observed) == desired
    finally:
        if created_worker or created_project:
            subprocess.run(["ssh", *options, "--", target,
                            f"rm -rf -- {remote_dir} {project_dir}"],
                           check=True, timeout=10, capture_output=True)


@pytest.mark.skipif(
    not os.environ.get("OZAGIA_SSH_WORKER_TARGET"),
    reason="requires explicitly selected SSH conformance host",
)
@pytest.mark.parametrize("race", ["cancel_wins", "commit_wins"])
def test_ssh_backend_actual_host_cancel_commit_fence(
        tmp_path: Path, race: str) -> None:
    """Exercise both lock orderings against a random disposable host sandbox."""
    import inspect
    import subprocess

    target = os.environ["OZAGIA_SSH_WORKER_TARGET"]
    assert target.rsplit("@", 1)[-1] == "192.168.40.19"
    worker_token = secrets.token_hex(8)
    project_token = secrets.token_hex(16)
    remote_dir = f"/tmp/ozagia-worker-{worker_token}"
    project_dir = f"/tmp/ozagia-project-{project_token}"
    options = ["-T", "-o", "BatchMode=yes", "-o",
               "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes",
               "-o", "PermitLocalCommand=no", "-o", "RequestTTY=no",
               "-o", "ConnectTimeout=5"]
    created = False
    try:
        subprocess.run(["ssh", *options, "--", target,
                        f"mkdir -m 700 -- {remote_dir} {project_dir}"],
                       check=True, timeout=10, capture_output=True)
        created = True
        initial = b'{"status":"open"}\n'
        subprocess.run(["ssh", *options, "--", target,
                        f"umask 077; printf '%s\\n' '{initial.decode().rstrip()}' > {project_dir}/issue.json; chmod 600 {project_dir}/issue.json"],
                       check=True, timeout=10, capture_output=True)
        source_module = __import__(
            "ozagia.integrations.outcomes.ssh_worker", fromlist=["main"])
        source = Path(inspect.getfile(source_module)).read_text(encoding="utf-8")
        marker = "            os.replace(temp, path)\n"
        target_call = ("                        _atomic_write(target, desired_bytes,\n"
                       "                                      cancel_token=cancel_token)\n")
        committed_marker = f"{project_dir}/committed"
        delay = ("                        if cancel_token is not None:\n"
                 f"                            Path({committed_marker!r}).write_text('ready')\n"
                 "                            time.sleep(1.5)\n" if race == "cancel_wins" else
                 "            os.replace(temp, path)\n"
                 "            if cancel_token is not None:\n"
                 f"                Path({committed_marker!r}).write_text('yes')\n"
                 "                time.sleep(1.5)\n")
        assert source.count(marker) == 1 and source.count(target_call) == 1
        if race == "cancel_wins":
            source = source.replace(target_call, delay + target_call)
        else:
            source = source.replace(marker, delay)
        staged = tmp_path / "worker.py"
        staged.write_text(source, encoding="utf-8")
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o",
                        "StrictHostKeyChecking=yes", "--", str(staged),
                        f"{target}:{remote_dir}/worker.py"],
                       check=True, timeout=15, capture_output=True)
        root = tmp_path / "coordinator"
        root.mkdir()
        store = OutcomeStore(root, state_dir=root / ".ozagia")
        intent = store.submit_intent("Race disposable remote JSON write",
                                     project_ref="ssh-fence-project") ["intent_id"]
        link = "ssh-fence-link"
        store.link_project(intent, "ssh-fence-project", link_id=link)
        store.grant_project_scope(intent, link, ["write"])
        mapping = store.bind_project_backend(
            intent, "ssh-fence-project",
            f"ssh-json-192.168.40.19-{project_token}", "issue.json",
            hashlib.sha256(initial).hexdigest(), capabilities={"write": True})
        work = store.add_work(intent, "Write remote disposable JSON")
        adapter = SSHJsonBackendAdapter(
            target, f"{remote_dir}/worker.py", project_token)
        result_box: list[dict[str, object]] = []
        error_box: list[BaseException] = []

        def execute() -> None:
            try:
                result_box.append(run_once(
                    store, intent, worker_ref="ssh:SFFPC",
                    work_id=work["work_id"],
                    executor=lambda attempt: (
                        WorkerResult(
                            "cancelled" if adapter.apply(
                                store, intent, attempt["attempt_id"],
                                mapping["mapping_id"], 1, link,
                                f"ssh-fence-{race}", {"status": "closed"},
                                lease_generation=attempt["lease_generation"],
                                cancel_event=attempt["cancel_event"]
                            )["state"] == "cancelled" else "succeeded"))))
            except BaseException as exc:
                error_box.append(exc)

        thread = threading.Thread(target=execute)
        thread.start()
        wait_for_marker = subprocess.Popen(
            ["ssh", *options, "--", target,
             f"for i in (seq 1 120); if test -f {committed_marker}; exit 0; end; sleep 0.1; end; exit 1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            _, wait_stderr = wait_for_marker.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            wait_for_marker.kill()
            wait_for_marker.communicate()
            if error_box:
                raise AssertionError(
                    f"remote executor failed before {race}: {error_box[0]!r}")
            raise AssertionError(f"remote worker did not reach {race} point")
        if wait_for_marker.returncode != 0:
            if error_box:
                raise AssertionError(
                    f"remote executor failed before {race}: {error_box[0]!r}")
            raise AssertionError(
                f"remote worker did not reach {race} point: "
                f"{wait_stderr.decode(errors='replace')[:200]}")
        state = store.materialize()
        attempt = next(item for item in state.attempts.values()
                       if item.intent_id == intent
                       and item.state == "running")
        effect = next(item for item in state.effects.values()
                      if item.intent_id == intent
                      and item.payload.get("attempt_id") == attempt.attempt_id
                      and item.payload.get("state") in {"intended", "uncertain"})
        request = store.request_work_cancellation(
            intent, work["work_id"], attempt.attempt_id,
            cause="operator_stop", reason="cancel remote effect",
            effect_ref=effect.record_id,
            expected_revision_hash=attempt.revision_hash,
            lease_generation=attempt.lease_generation,
            idempotency_key=f"ssh-fence-cancel-{race}")
        thread.join(timeout=20)
        assert not thread.is_alive()
        assert not error_box
        assert len(result_box) == 1
        final = store.materialize()
        assert final.cancellation_requests[
            request["request_ref"]].payload["status"] == "resolved"
        latest_effect = sorted(
            (item for item in final.effects.values()
             if item.intent_id == intent
             and item.payload.get("effect_key") == f"ssh-fence-{race}"),
            key=lambda item: item.seq)[-1]
        assert latest_effect.payload["state"] == (
            "failed" if race == "cancel_wins" else "applied")
        target_read = subprocess.run(
            ["ssh", *options, "--", target, f"cat -- {project_dir}/issue.json"],
            check=True, timeout=10, capture_output=True).stdout
        if race == "cancel_wins":
            assert target_read == initial
            assert store.inspect(intent)["effects"][-1]["state"] == "failed"
        else:
            assert b'"status": "closed"' in target_read
            assert store.inspect(intent)["effects"][-1]["state"] == "applied"
        assert final.work[work["work_id"]].state == "cancelled"
    finally:
        if created:
            cleanup_error = None
            for _ in range(3):
                try:
                    subprocess.run(["ssh", *options, "--", target,
                                    f"rm -rf -- {remote_dir} {project_dir}"],
                                   check=True, timeout=20, capture_output=True)
                    cleanup_error = None
                    break
                except (subprocess.SubprocessError, OSError) as exc:
                    cleanup_error = exc
                    time.sleep(0.5)
            if cleanup_error is not None:
                raise cleanup_error
