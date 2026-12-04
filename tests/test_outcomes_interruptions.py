from __future__ import annotations

import hashlib
import multiprocessing
import os
import secrets

import pytest
from threading import Event, Thread

from ozagia.core.outcomes import (
    OutcomeStaleError,
    OutcomeStore,
    OutcomeTransitionError,
    OutcomeValidationError,
    WORK_INTERRUPTION_CAUSES,
    WORK_INTERRUPTION_TARGETS,
)
from ozagia.core.outcomes.view import view
from ozagia.core.outcomes.worker import WorkerResult, run_once
from ozagia.core.outcomes.backend_effects import (
    BackendEffectRequest,
    prepare_backend_effect,
)


def _backend_cancel_fixture(root, *, link_id: str = "link-cancel"):
    store, intent_id = _store(root, project="project-cancel")
    store.link_project(intent_id, "project-cancel", link_id=link_id)
    scope = store.grant_project_scope(intent_id, link_id, ["write"])
    mapping = store.bind_project_backend(
        intent_id, "project-cancel", f"backend-{secrets.token_hex(4)}",
        "issue.json", hashlib.sha256(b"base").hexdigest(),
        capabilities={"write": True})
    work = store.add_work(
        intent_id, "Write scoped project", project_ref="project-cancel",
        project_link_id=link_id)
    attempt = store.start_attempt(intent_id, work["work_id"])
    effect = prepare_backend_effect(
        store, BackendEffectRequest(
            intent_id, attempt["attempt_id"], mapping["mapping_id"],
            "issue.json", 1, {"operation": "replace_json",
                              "document": {"status": "closed"}},
            "effect-cancel", link_id,
            lease_generation=attempt["lease_generation"]))
    return store, intent_id, link_id, scope, mapping, work, attempt, effect


def _resolve_backend_effect_no_write(store, intent_id, link_id, mapping,
                                     attempt, effect):
    scope = store.materialize().project_scopes[link_id]
    base = store.materialize().backend_mappings[
        mapping["mapping_id"]].payload["backend_revision"]
    prepared = effect["record"]["payload"]["observed_receipt"]
    receipt = {
        **prepared,
        "expected_backend_revision": base,
        "observed_backend_revision": base,
        "new_backend_revision": None,
    }
    return store.complete_backend_effect(
        intent_id, attempt["attempt_id"], effect["effect_key"],
        mapping["mapping_id"], mapping_revision=1, link_id=link_id,
        scope_ref=scope.payload["scope_ref"],
        scope_epoch=scope.payload["epoch"],
        principal=f"local-user:{os.getuid()}",
        expected_backend_revision=base, state_name="failed",
        observed_receipt=receipt, no_write=True)


def _store(root, *, project: str | None = None):
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Run bounded work", project_ref=project, intent_id="intent-stop")
    return store, intent["intent_id"]


def _spawn_waiting_executor(root: str, intent_id: str, work_id: str,
                            result_queue) -> None:
    """Run an executor in a spawned process and report journal cancellation."""
    store = OutcomeStore(root)

    def executor(attempt: dict) -> WorkerResult:
        result_queue.put({"phase": "entered",
                          "attempt_id": attempt["attempt_id"]})
        observed = attempt["cancel_event"].wait(5)
        result_queue.put({"phase": "observed", "cancelled": observed})
        return WorkerResult("cancelled" if observed else "succeeded")

    try:
        result = run_once(store, intent_id, worker_ref="spawned-worker",
                          work_id=work_id, executor=executor)
        result_queue.put({
            "phase": "finished",
            "outcome": result["finished"]["outcome"],
            "interrupted": result.get("interrupted", False),
        })
    except BaseException as exc:
        result_queue.put({"phase": "error",
                          "error": f"{type(exc).__name__}: {exc}"})


@pytest.mark.parametrize(("cause", "target", "attempt_outcome"), [
    ("operator_stop", "cancelled", "cancelled"),
    ("timeout", "failed", "failed"),
])
def test_interrupt_work_typed_causes_terminalize_attempt_and_replay(
        tmp_path, cause: str, target: str, attempt_outcome: str) -> None:
    root = tmp_path / cause
    store, intent_id = _store(root)
    work = store.add_work(intent_id, "Build result", work_id="work-one")
    attempt = store.start_attempt(intent_id, work["work_id"],
                                  worker_ref="worker-one")
    revision_hash = store.materialize().intent(intent_id).revision_hash

    result = store.interrupt_work(
        intent_id, work["work_id"], cause,
        reason=f"test {cause}", expected_revision_hash=revision_hash,
        idempotency_key=f"interrupt-{cause}")
    duplicate = store.interrupt_work(
        intent_id, work["work_id"], cause,
        reason=f"test {cause}", expected_revision_hash=revision_hash,
        idempotency_key=f"interrupt-{cause}")

    assert result["state"] == target
    assert result["attempt_id"] == attempt["attempt_id"]
    assert result["record"]["payload"]["schema"] == (
        "ozagia.outcomes.work_interruption.v1")
    assert duplicate["duplicate"] is True
    replayed = OutcomeStore(root).materialize()
    assert replayed.work[work["work_id"]].state == target
    closed = replayed.attempts[attempt["attempt_id"]]
    assert closed.state == "terminal"
    assert closed.outcome == attempt_outcome
    assert closed.finish_record_id == result["record_id"]


def test_interrupt_work_scope_revocation_is_explicit_and_project_bound(
        tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo", project="project-a")
    link_one = store.link_project(intent_id, "project-a", link_id="link-one")
    link_two = store.link_project(intent_id, "project-a", link_id="link-two")
    store.grant_project_scope(intent_id, link_one["link_id"], ["read"])
    store.grant_project_scope(intent_id, link_two["link_id"], ["read"])
    work = store.add_work(intent_id, "Read scoped project",
                          work_id="work-project", project_ref="project-a",
                          project_link_id="link-one")

    revoked_one = store.revoke_project_scope(
        intent_id, link_one["link_id"], reason="remove first link")
    # Scope revocation does not fan out implicitly; work remains queued until
    # an explicit per-work transition references the revoke record.
    assert store.materialize().work[work["work_id"]].state == "queued"
    store.grant_project_scope(intent_id, link_one["link_id"], ["read"])
    revoked_two = store.revoke_project_scope(
        intent_id, link_one["link_id"], reason="remove regranted link")
    with pytest.raises(OutcomeStaleError, match="superseded"):
        store.interrupt_work(
            intent_id, work["work_id"], "revocation",
            reason="old scope event", revocation_ref=revoked_one["record_id"],
            idempotency_key="revocation-stale-ref")
    result = store.interrupt_work(
        intent_id, work["work_id"], "revocation",
        reason="project authorization withdrawn",
        revocation_ref=revoked_two["record_id"],
        idempotency_key="revocation-work-one")
    assert result["state"] == "stale"
    replayed = OutcomeStore(tmp_path / "repo").materialize()
    stale = replayed.work[work["work_id"]]
    assert stale.stale_reference == revoked_two["record_id"]
    assert stale.stale_reason == "project authorization withdrawn"


def test_interrupt_work_fences_revision_and_unresolved_effect_per_work(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root)
    work_a = store.add_work(intent_id, "Change A", work_id="work-a")
    attempt_a = store.start_attempt(intent_id, work_a["work_id"])
    work_b = store.add_work(intent_id, "Change B", work_id="work-b")
    attempt_b = store.start_attempt(intent_id, work_b["work_id"])
    store.record_effect(
        intent_id, attempt_a["attempt_id"], "effect-a",
        state_name="intended", target="a.py", expected_base="base-a")
    current_revision = store.materialize().intent(intent_id).revision_hash

    with pytest.raises(OutcomeStaleError, match="expected a stale intent revision"):
        store.interrupt_work(
            intent_id, work_b["work_id"], "operator_stop",
            reason="stop", expected_revision_hash="0" * 64,
            idempotency_key="stale-stop")
    with pytest.raises(OutcomeTransitionError, match="effect is unresolved"):
        store.interrupt_work(
            intent_id, work_a["work_id"], "operator_stop",
            reason="stop A", expected_revision_hash=current_revision,
            idempotency_key="stop-A")

    # An unresolved effect on A does not block independently safe work B.
    result = store.interrupt_work(
        intent_id, work_b["work_id"], "operator_stop",
        reason="stop B", expected_revision_hash=current_revision,
        idempotency_key="stop-B")
    assert result["state"] == "cancelled"
    replayed = OutcomeStore(root).materialize()
    assert replayed.attempts[attempt_b["attempt_id"]].outcome == "cancelled"
    assert replayed.attempts[attempt_a["attempt_id"]].state == "running"
    rendered = view(intent_id, OutcomeStore(root))
    interruption = next(
        event for event in rendered["records"]
        if event.get("type") == "work.interrupted")
    assert interruption["display_type"] == "work"
    assert interruption["status"] == "cancelled"
    assert "operator_stop" in interruption["summary"]


def test_interrupt_work_validates_causes_and_timeout_scope(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Wait in queue", work_id="work-queued")
    assert set(WORK_INTERRUPTION_CAUSES) == set(WORK_INTERRUPTION_TARGETS)
    with pytest.raises(OutcomeValidationError, match="cause must be"):
        store.interrupt_work(intent_id, work["work_id"], "kill",
                             reason="invalid cause")
    with pytest.raises(OutcomeTransitionError, match="timeout applies only"):
        store.interrupt_work(intent_id, work["work_id"], "timeout",
                             reason="queued timeout")


def test_operator_stop_signals_registered_same_process_executor(tmp_path) -> None:
    store, intent_id = _store(tmp_path / "repo")
    work = store.add_work(intent_id, "Cooperative work", work_id="work-coop")
    entered = Event()
    returned = Event()
    results: list[dict] = []

    def executor(attempt: dict) -> WorkerResult:
        entered.set()
        assert attempt["cancel_event"].wait(2)
        returned.set()
        # A late success must lose to the already committed interruption.
        return WorkerResult("succeeded")

    def run() -> None:
        result = run_once(store, intent_id, worker_ref="cooperative-worker",
                          executor=executor)
        assert result is not None
        results.append(result)

    thread = Thread(target=run)
    thread.start()
    assert entered.wait(2)
    revision = store.materialize().intent(intent_id).revision_hash
    interrupted = store.interrupt_work(
        intent_id, work["work_id"], "operator_stop", reason="operator stop",
        expected_revision_hash=revision, idempotency_key="cooperative-stop")
    thread.join(2)

    assert not thread.is_alive()
    assert returned.is_set()
    assert interrupted["state"] == "cancelled"
    assert results[0]["interrupted"] is True
    replayed = OutcomeStore(tmp_path / "repo").materialize()
    assert replayed.work[work["work_id"]].state == "cancelled"


def test_journaled_cancellation_waits_for_backend_receipt_then_finalizes(
        tmp_path) -> None:
    (store, intent_id, link_id, _scope, mapping, work, attempt,
     effect) = _backend_cancel_fixture(tmp_path / "repo")
    revision = store.materialize().intent(intent_id).revision_hash
    request = store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="operator_stop", reason="stop this write",
        effect_ref=effect["effect_ref"], expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="request-stop")
    duplicate = store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="operator_stop", reason="stop this write",
        effect_ref=effect["effect_ref"], expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="request-stop")

    assert request["status"] == "pending"
    assert duplicate["duplicate"] is True
    state = OutcomeStore(tmp_path / "repo").materialize()
    pending = state.cancellation_requests[request["request_ref"]]
    assert pending.payload["status"] == "pending"
    assert pending.payload["effect_ref"] == effect["effect_ref"]
    assert state.attempts[attempt["attempt_id"]].state == "running"
    assert state.work[work["work_id"]].state == "running"
    with pytest.raises(OutcomeTransitionError, match="reconciliation first"):
        store.finalize_work_cancellation(intent_id, request["request_ref"])
    with pytest.raises(OutcomeTransitionError, match="unresolved"):
        store.interrupt_work(intent_id, work["work_id"], "operator_stop",
                             reason="cannot bypass unresolved effect")

    _resolve_backend_effect_no_write(
        store, intent_id, link_id, mapping, attempt, effect)
    finalized = store.finalize_work_cancellation(
        intent_id, request["request_ref"])
    duplicate_finalization = store.finalize_work_cancellation(
        intent_id, request["request_ref"])
    replayed = OutcomeStore(tmp_path / "repo").materialize()
    assert finalized["status"] == "resolved"
    assert duplicate_finalization["duplicate"] is True
    assert replayed.cancellation_requests[
        request["request_ref"]].payload["status"] == "resolved"
    assert replayed.work[work["work_id"]].state == "cancelled"
    assert replayed.attempts[attempt["attempt_id"]].outcome == "cancelled"


def test_journaled_cancellation_signals_registered_executor_after_append(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _store(root, project="project-cancel")
    link_id = "link-running-cancel"
    store.link_project(intent_id, "project-cancel", link_id=link_id)
    store.grant_project_scope(intent_id, link_id, ["write"])
    mapping = store.bind_project_backend(
        intent_id, "project-cancel", "backend-running-cancel", "issue.json",
        hashlib.sha256(b"base").hexdigest(), capabilities={"write": True})
    work = store.add_work(
        intent_id, "Write scoped project", project_ref="project-cancel",
        project_link_id=link_id)
    entered, signaled = Event(), Event()
    attempt_box: list[dict] = []
    effect_box: list[dict] = []
    errors: list[BaseException] = []

    def executor(attempt: dict) -> WorkerResult:
        attempt_box.append(attempt)
        effect_box.append(prepare_backend_effect(
            store, BackendEffectRequest(
                intent_id, attempt["attempt_id"], mapping["mapping_id"],
                "issue.json", 1,
                {"operation": "replace_json", "document": {"status": "closed"}},
                "effect-running-cancel", link_id,
                lease_generation=attempt["lease_generation"])))
        entered.set()
        if attempt["cancel_event"].wait(2):
            signaled.set()
        return WorkerResult("cancelled")

    def run() -> None:
        try:
            run_once(store, intent_id, worker_ref="cancel-worker",
                     work_id=work["work_id"], executor=executor)
        except BaseException as exc:
            errors.append(exc)

    thread = Thread(target=run)
    thread.start()
    assert entered.wait(2)
    attempt = attempt_box[0]
    revision = store.materialize().intent(intent_id).revision_hash
    request = store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="operator_stop", reason="stop remote write",
        effect_ref=effect_box[0]["effect_ref"],
        expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="signal-journaled-cancel")
    thread.join(2)

    assert not thread.is_alive()
    assert signaled.is_set()
    assert len(errors) == 1
    assert isinstance(errors[0], OutcomeTransitionError)
    pending = OutcomeStore(root).materialize()
    assert pending.cancellation_requests[
        request["request_ref"]].payload["status"] == "pending"
    assert pending.attempts[attempt["attempt_id"]].state == "running"
    _resolve_backend_effect_no_write(
        store, intent_id, link_id, mapping, attempt, effect_box[0])
    store.finalize_work_cancellation(intent_id, request["request_ref"])
    assert OutcomeStore(root).materialize().work[work["work_id"]].state == (
        "cancelled")


def test_pending_cancellation_freezes_same_attempt_backend_effects(
        tmp_path) -> None:
    (store, intent_id, link_id, scope, mapping, work, attempt,
     effect) = _backend_cancel_fixture(tmp_path / "repo")
    revision = store.materialize().intent(intent_id).revision_hash
    store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="operator_stop", reason="stop after current effect",
        effect_ref=effect["effect_ref"], expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="freeze-attempt")
    with pytest.raises(OutcomeTransitionError, match="pending cancellation"):
        prepare_backend_effect(
            store, BackendEffectRequest(
                intent_id, attempt["attempt_id"], mapping["mapping_id"],
                "issue.json", 1,
                {"operation": "replace_json", "document": {"status": "new"}},
                "effect-after-cancel", link_id,
                lease_generation=attempt["lease_generation"]))
    # Explicitly verify that ordinary interruption still cannot bypass the
    # unresolved effect safeguard.
    with pytest.raises(OutcomeTransitionError, match="unresolved"):
        store.interrupt_work(intent_id, work["work_id"], "operator_stop",
                             reason="must reconcile first")
    replayed = OutcomeStore(tmp_path / "repo").materialize()
    assert len(replayed.effects) == 1
    assert replayed.project_scopes[link_id].payload["scope_ref"] == (
        scope["scope_ref"])


@pytest.mark.parametrize("field", [
    "revision_hash", "lease_generation", "effect_ref", "attempt_id",
])
def test_cancellation_request_rejects_stale_bindings_without_append(
        tmp_path, field: str) -> None:
    (store, intent_id, _link_id, _scope, _mapping, work, attempt,
     effect) = _backend_cancel_fixture(tmp_path / "repo")
    revision = store.materialize().intent(intent_id).revision_hash
    args = {
        "intent_id": intent_id,
        "work_id": work["work_id"],
        "attempt_id": attempt["attempt_id"],
        "cause": "operator_stop",
        "reason": "stale request",
        "effect_ref": effect["effect_ref"],
        "expected_revision_hash": revision,
        "lease_generation": attempt["lease_generation"],
        "idempotency_key": f"stale-cancel-{field}",
    }
    if field == "revision_hash":
        args["expected_revision_hash"] = "0" * 64
    elif field == "lease_generation":
        args["lease_generation"] = attempt["lease_generation"] + 1
    elif field == "effect_ref":
        args["effect_ref"] = "missing-effect-record"
    else:
        args["attempt_id"] = "different-attempt"
    before = store.materialize().cursor
    with pytest.raises((OutcomeStaleError, OutcomeTransitionError)):
        store.request_work_cancellation(**args)
    assert store.materialize().cursor == before
    assert not store.materialize().cancellation_requests


def test_pending_revocation_freezes_link_and_finalizes_restart_safely(
        tmp_path, monkeypatch) -> None:
    (store, intent_id, link_id, _scope, mapping, work, attempt,
     effect) = _backend_cancel_fixture(tmp_path / "repo")
    revision = store.materialize().intent(intent_id).revision_hash
    request = store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="revocation", reason="revoke project write access",
        effect_ref=effect["effect_ref"], expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="request-revoke")
    work_two = store.add_work(
        intent_id, "Second scoped write", project_ref="project-cancel",
        project_link_id=link_id)
    attempt_two = store.start_attempt(intent_id, work_two["work_id"])
    with pytest.raises(OutcomeTransitionError, match="pending cancellation"):
        prepare_backend_effect(
            store, BackendEffectRequest(
                intent_id, attempt_two["attempt_id"], mapping["mapping_id"],
                "issue.json", 1,
                {"operation": "replace_json", "document": {"status": "new"}},
                "effect-on-revoking-scope", link_id,
                lease_generation=attempt_two["lease_generation"]))
    _resolve_backend_effect_no_write(
        store, intent_id, link_id, mapping, attempt, effect)

    original_interrupt = store.interrupt_work
    called = False

    def fail_once(*args, **kwargs):
        nonlocal called
        if not called:
            called = True
            raise RuntimeError("simulated interruption after scope revoke")
        return original_interrupt(*args, **kwargs)

    monkeypatch.setattr(store, "interrupt_work", fail_once)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        store.finalize_work_cancellation(intent_id, request["request_ref"])
    after_revoke = OutcomeStore(tmp_path / "repo").materialize()
    assert link_id not in after_revoke.project_scopes
    assert after_revoke.cancellation_requests[
        request["request_ref"]].payload["status"] == "pending"

    monkeypatch.setattr(store, "interrupt_work", original_interrupt)
    finalized = store.finalize_work_cancellation(
        intent_id, request["request_ref"])
    replayed = OutcomeStore(tmp_path / "repo").materialize()
    assert finalized["status"] == "resolved"
    assert replayed.cancellation_requests[
        request["request_ref"]].payload["status"] == "resolved"
    assert replayed.work[work["work_id"]].state == "stale"
    assert replayed.work[work["work_id"]].stale_reference == (
        finalized["revocation_ref"])


def test_attempt_cancellation_event_observes_request_from_other_store_handle(
        tmp_path) -> None:
    (store, intent_id, _link_id, _scope, _mapping, work, attempt,
     effect) = _backend_cancel_fixture(tmp_path / "repo")
    from ozagia.core.outcomes.worker import _AttemptCancellationEvent

    event = _AttemptCancellationEvent(store, attempt["attempt_id"])
    assert not event.is_set()
    revision = store.materialize().intent(intent_id).revision_hash
    # This event is deliberately not registered in the process-local signal
    # map; it must observe the durable request by reading the canonical journal.
    store.request_work_cancellation(
        intent_id, work["work_id"], attempt["attempt_id"],
        cause="operator_stop", reason="request from another client",
        effect_ref=effect["effect_ref"], expected_revision_hash=revision,
        lease_generation=attempt["lease_generation"],
        idempotency_key="cancel-from-other-client")
    assert event.is_set()


@pytest.mark.parametrize(("cause", "expected_work_state"), [
    ("operator_stop", "cancelled"),
    ("revocation", "stale"),
])
def test_spawned_executor_observes_explicit_interrupt_from_parent_process(
        tmp_path, cause: str, expected_work_state: str) -> None:
    root = tmp_path / f"spawned-{cause}"
    store, intent_id = _store(root, project="project-spawned")
    link = store.link_project(intent_id, "project-spawned",
                              link_id="link-spawned")
    store.grant_project_scope(intent_id, link["link_id"], ["read"])
    work = store.add_work(
        intent_id, "Read project state", work_id="work-spawned",
        project_ref="project-spawned", project_link_id=link["link_id"])

    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    process = context.Process(
        target=_spawn_waiting_executor,
        args=(str(root), intent_id, work["work_id"], result_queue))
    process.start()
    try:
        entered = result_queue.get(timeout=10)
        assert entered["phase"] == "entered", entered

        revocation_ref = None
        if cause == "revocation":
            revoked = store.revoke_project_scope(
                intent_id, link["link_id"], reason="revoke spawned worker")
            revocation_ref = revoked["record_id"]
        revision = store.materialize().intent(intent_id).revision_hash
        stopped = store.interrupt_work(
            intent_id, work["work_id"], cause,
            reason="parent process requested stop",
            revocation_ref=revocation_ref,
            expected_revision_hash=revision,
            idempotency_key="interrupt-spawned-revocation")

        observed = result_queue.get(timeout=5)
        finished = result_queue.get(timeout=5)
        process.join(timeout=5)
        assert not process.is_alive()
        assert process.exitcode == 0
        assert observed == {"phase": "observed", "cancelled": True}
        assert finished["phase"] == "finished", finished
        assert finished["interrupted"] is True
        assert stopped["attempt_id"] == entered["attempt_id"]
        replayed = OutcomeStore(root).materialize()
        assert replayed.work[work["work_id"]].state == expected_work_state
        assert replayed.attempts[entered["attempt_id"]].state == "terminal"
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=2)
        result_queue.close()
