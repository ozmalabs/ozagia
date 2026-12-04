from __future__ import annotations

import json
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

import ozagia.core.outcomes.portable_checkpoint as checkpoint_module
import ozagia.core.outcomes.worker as worker_module
from ozagia.core.outcomes.errors import (
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.effects import EffectAdapter, EffectRequest
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.worker import WorkerResult, resume_once
from ozagia.core.outcomes.portable_checkpoint import (
    project_checkpoints,
    replace_attempt_worker,
    record_checkpoint,
    create_checkpoint,
    replacement_recovery_decision,
    validate_checkpoint,
)

REVISION = "a" * 64


def _checkpoint() -> dict[str, object]:
    return create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=REVISION, worker_id="worker-old", lease_generation=3,
        checkpoint_seq=2, next_node_id="verify", completed_node_ids=["edit"],
        safe_point=True, created_at_ms=100,
    )


def test_checkpoint_round_trips_and_replacement_resumes_at_safe_node() -> None:
    checkpoint = json.loads(json.dumps(_checkpoint()))
    result = replacement_recovery_decision(
        checkpoint, replacement_worker_id="worker-new",
        current_revision_hash=REVISION, current_lease_generation=4,
        project_access_active=True,
    )

    assert result["decision"] == "resume"
    assert result["resume_node_id"] == "verify"
    assert result["completed_node_ids"] == ["edit"]
    assert validate_checkpoint(checkpoint)["checkpoint_hash"] == checkpoint["checkpoint_hash"]


@pytest.mark.parametrize(("overrides", "reason"), [
    ({"current_revision_hash": "b" * 64}, "intent_revision_changed"),
    ({"current_lease_generation": 3}, "replacement_lease_not_newer"),
    ({"project_access_active": False}, "project_access_revoked"),
    ({"unresolved_effects": ["effect-1"]},
     "unresolved_effects_require_reconciliation"),
])
def test_replacement_refuses_stale_revoked_or_uncertain_state(
        overrides: dict[str, object], reason: str) -> None:
    args: dict[str, object] = {
        "current_revision_hash": REVISION,
        "current_lease_generation": 4,
        "project_access_active": True,
        "unresolved_effects": (),
    }
    args.update(overrides)
    result = replacement_recovery_decision(
        _checkpoint(), replacement_worker_id="worker-new", **args)
    assert result["decision"] == "refuse"
    assert result["reason"] == reason


def test_checkpoint_corruption_and_unsafe_capture_fail_closed() -> None:
    tampered = _checkpoint()
    tampered["next_node_id"] = "apply"
    with pytest.raises(OutcomeValidationError, match="hash"):
        validate_checkpoint(tampered)

    with pytest.raises(OutcomeValidationError, match="safe point"):
        create_checkpoint(
            assignment_id="assignment-1", intent_id="intent-1",
            revision_hash=REVISION, worker_id="worker-old",
            lease_generation=3, checkpoint_seq=2, next_node_id="verify",
            completed_node_ids=["edit"], safe_point=False, created_at_ms=100,
        )


def test_checkpoint_journal_replays_across_store_reopen(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Deliver the change", intent_id="intent-1")
    checkpoint = create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100,
    )

    first = record_checkpoint(store, checkpoint, now_ms=101)
    retry = record_checkpoint(store, checkpoint, now_ms=102)
    replayed = project_checkpoints(OutcomeStore(root), "intent-1")

    assert first["duplicate"] is False
    assert retry["duplicate"] is True
    assert replayed["assignment-1"][0]["checkpoint_hash"] == checkpoint["checkpoint_hash"]
    assert replayed["assignment-1"][0]["event_ref"] == first["event_ref"]


def test_checkpoint_sequence_gap_is_refused_before_journal_append(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Deliver the change", intent_id="intent-1")
    checkpoint = create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=2, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100)

    with pytest.raises(OutcomeValidationError, match="not consecutive"):
        record_checkpoint(store, checkpoint, now_ms=101)
    assert not project_checkpoints(OutcomeStore(root), "intent-1")


def test_checkpoint_journal_requires_current_revision_on_append(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Deliver the change", intent_id="intent-1")
    checkpoint = create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100,
    )
    store.revise_intent("intent-1", "Updated change", reason="steering")

    with pytest.raises(OutcomeStaleError, match="revision"):
        record_checkpoint(store, checkpoint)


def _running_assignment(root):
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Deliver the change", intent_id="intent-1")
    store.add_work("intent-1", "Review and verify", work_id="work-1")
    attempt = store.start_attempt(
        "intent-1", "work-1", attempt_id="attempt-1",
        worker_ref="worker-old", assignment_ref="assignment-1",
        lease_generation=3)
    checkpoint = create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100)
    recorded = record_checkpoint(store, checkpoint, now_ms=101)
    return store, intent, attempt, checkpoint, recorded


def test_journaled_worker_replacement_fences_stale_lease_and_replays(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)

    replaced = replace_attempt_worker(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"],
        replacement_worker_ref="worker-new", lease_generation=4)
    assert replaced["duplicate"] is False
    current = OutcomeStore(root).materialize().attempts["attempt-1"]
    assert current.worker_ref == "worker-new"
    assert current.lease_generation == 4
    assert current.lease_ref == replaced["lease_ref"]

    with pytest.raises(OutcomeStaleError, match="lease generation"):
        store.finish_attempt("intent-1", "attempt-1", "succeeded",
                             lease_generation=3)
    with pytest.raises(OutcomeStaleError, match="lease generation"):
        store.finish_attempt("intent-1", "attempt-1", "succeeded")
    with pytest.raises(OutcomeStaleError, match="effect lease generation"):
        store.record_effect(
            "intent-1", "attempt-1", "stale-effect",
            state_name="intended", target="module.py", lease_generation=3)
    with pytest.raises(OutcomeStaleError, match="replacement effects"):
        store.record_effect(
            "intent-1", "attempt-1", "missing-lease-effect",
            state_name="intended", target="module.py")
    assert not OutcomeStore(root).materialize().effects
    finished = OutcomeStore(root).finish_attempt(
        "intent-1", "attempt-1", "succeeded", lease_generation=4)
    assert finished["outcome"] == "succeeded"


def test_ssh_remote_fence_refuses_revoked_scope_before_callback(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    project = "project-1"
    link = "project-link-1"
    intent = store.submit_intent(
        "Update a remote file", project_ref=project,
        intent_id="intent-ssh-fence")
    store.link_project("intent-ssh-fence", project, link_id=link)
    store.grant_project_scope("intent-ssh-fence", link, ["write"])
    store.bind_project_backend(
        "intent-ssh-fence", project,
        "ssh-json-192.168.40.19-test-token", "issue.json", "b" * 64,
        capabilities={"write": True})
    work = store.add_work(
        "intent-ssh-fence", "Update the remote file", project_ref=project,
        project_link_id=link)
    attempt = store.start_attempt(
        "intent-ssh-fence", work["work_id"], attempt_id="attempt-ssh-fence",
        worker_ref="worker-old", assignment_ref="assignment-ssh-fence",
        lease_generation=1)
    checkpoint = create_checkpoint(
        assignment_id="assignment-ssh-fence", intent_id="intent-ssh-fence",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=1, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100)
    recorded = record_checkpoint(store, checkpoint, now_ms=101)
    store.revoke_project_scope("intent-ssh-fence", link,
                               reason="scope revoked before handoff")
    callback_calls = []

    def remote_fence(*_args):
        callback_calls.append(True)
        return {"state": "fenced", "worker_ref": "worker-new",
                "lease_generation": 2}

    with pytest.raises(OutcomeStaleError, match="write scope is unavailable"):
        replace_attempt_worker(
            store, "intent-ssh-fence", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=2,
            scope_link_id=link, remote_fence=remote_fence, now_ms=102)

    state = OutcomeStore(root, state_dir=root / ".ozagia").materialize()
    assert callback_calls == []
    assert state.attempts[attempt["attempt_id"]].lease_generation == 1
    assert not any(record.payload.get("kind") in {
        "assignment.remote_fence_requested",
        "assignment.remote_fence_recorded",
    } for record in state.records if record.event == "event.appended")


def test_ssh_remote_fence_refuses_mapping_for_other_project_before_callback(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent_id = "intent-ssh-mapping"
    work_project = "project-work"
    mapping_project = "project-mapping"
    work_link = "link-work"
    mapping_link = "link-mapping"
    intent = store.submit_intent(
        "Update a remote file", project_ref=work_project,
        intent_id=intent_id)
    store.link_project(intent_id, work_project, link_id=work_link)
    store.grant_project_scope(intent_id, work_link, ["write"])
    store.link_project(intent_id, mapping_project, link_id=mapping_link)
    store.grant_project_scope(intent_id, mapping_link, ["write"])
    store.bind_project_backend(
        intent_id, mapping_project, "ssh-json-192.168.40.19-other-project",
        "issue.json", "b" * 64, capabilities={"write": True})
    work = store.add_work(
        intent_id, "Update the remote file", project_ref=work_project,
        project_link_id=work_link)
    attempt = store.start_attempt(
        intent_id, work["work_id"], attempt_id="attempt-ssh-mapping",
        worker_ref="worker-old", assignment_ref="assignment-ssh-mapping",
        lease_generation=1)
    checkpoint = create_checkpoint(
        assignment_id="assignment-ssh-mapping", intent_id=intent_id,
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=1, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=100)
    recorded = record_checkpoint(store, checkpoint, now_ms=101)
    calls = []

    def remote_fence(*_args):
        calls.append(True)
        return {"state": "fenced", "worker_ref": "worker-new",
                "lease_generation": 2}

    with pytest.raises(OutcomeStaleError, match="mapping does not match"):
        replace_attempt_worker(
            store, intent_id, attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=2,
            scope_link_id=work_link, remote_fence=remote_fence, now_ms=102)

    state = OutcomeStore(root, state_dir=root / ".ozagia").materialize()
    assert calls == []
    assert state.attempts[attempt["attempt_id"]].lease_generation == 1
    assert not any(record.payload.get("kind") ==
                   "assignment.remote_fence_requested"
                   for record in state.records
                   if record.event == "event.appended")


def test_resume_refuses_missing_executor_without_handoff_or_fallback(tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    before_seq = store.materialize().records[-1].seq

    with pytest.raises(OutcomeValidationError, match="executor must be callable"):
        resume_once(
            store, "intent-1", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, executor=None,  # type: ignore[arg-type]
        )

    reopened = OutcomeStore(root).materialize()
    current = reopened.attempts[attempt["attempt_id"]]
    assert reopened.records[-1].seq == before_seq
    assert current.worker_ref == "worker-old"
    assert current.lease_generation == 3
    assert not any(record.payload.get("kind") in {
        "assignment.worker_replaced", "assignment.resume_started"
    } for record in reopened.records if record.event == "event.appended")


def test_worker_replacement_signals_cooperative_old_executor(tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    cancel_event = Event()
    cancel_key = (str(store.directory), attempt["attempt_id"])
    with worker_module._cancel_lock:
        worker_module._cancel_events[cancel_key] = cancel_event
    try:
        replace_attempt_worker(
            store, "intent-1", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=4)
        assert cancel_event.is_set()
    finally:
        with worker_module._cancel_lock:
            worker_module._cancel_events.pop(cancel_key, None)


def test_replaced_worker_cannot_apply_local_file_effect(tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    target = root / "module.py"
    original = b"value = 1\n"
    target.write_bytes(original)
    replace_attempt_worker(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"],
        replacement_worker_ref="worker-current", lease_generation=4)

    request = EffectRequest(
        intent_id="intent-1", attempt_id=attempt["attempt_id"],
        target="module.py", expected_base=hashlib.sha256(original).hexdigest(),
        new_text="value = 2\n", lease_generation=3)
    with pytest.raises(OutcomeStaleError, match="effect lease generation"):
        EffectAdapter(store).apply(request)
    assert target.read_bytes() == original
    assert not store.materialize().effects
    current = OutcomeStore(root).materialize().attempts["attempt-1"]
    assert current.worker_ref == "worker-current"
    assert current.lease_generation == 4
    assert intent["revision_hash"] == current.revision_hash


def test_replacement_executor_receives_checkpoint_and_finishes_new_lease(
        tmp_path) -> None:
    root = tmp_path / "repo"
    _store, _intent, attempt, checkpoint, recorded = _running_assignment(root)
    seen: list[dict[str, object]] = []

    def execute(context):
        seen.append(context)
        return WorkerResult("succeeded", detail="resumed at checkpoint")

    result = resume_once(
        OutcomeStore(root), "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
        lease_generation=4, executor=execute)

    assert result["resumed"] is True
    assert result["finished"]["outcome"] == "succeeded"
    assert seen[0]["portable_checkpoint"]["checkpoint_hash"] == (
        checkpoint["checkpoint_hash"])
    assert seen[0]["worker_ref"] == "worker-new"
    assert seen[0]["lease_generation"] == 4
    assert OutcomeStore(root).materialize().attempts["attempt-1"].state == "terminal"


def test_subprocess_reopens_journal_and_resumes_replacement(tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, checkpoint, recorded = _running_assignment(root)
    handoff = replace_attempt_worker(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], replacement_worker_ref="worker-child",
        lease_generation=4)
    assert handoff["duplicate"] is False

    child = r'''
import json
import sys
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.worker import WorkerResult, resume_once

request = json.load(sys.stdin)
store = OutcomeStore(request["root"])
def execute(context):
    checkpoint = context["portable_checkpoint"]
    print(json.dumps({
        "checkpoint_hash": checkpoint["checkpoint_hash"],
        "worker_ref": context["worker_ref"],
        "lease_generation": context["lease_generation"],
    }))
    return WorkerResult("succeeded", detail="subprocess resumed")

result = resume_once(
    store, request["intent_id"], request["attempt_id"],
    checkpoint_ref=request["checkpoint_ref"],
    worker_ref=request["worker_ref"],
    lease_generation=request["lease_generation"], executor=execute)
print(json.dumps({"resumed": result["resumed"],
                  "outcome": result["finished"]["outcome"]}))
'''
    completed = subprocess.run(
        [sys.executable, "-c", child],
        input=json.dumps({
            "root": str(root), "intent_id": "intent-1",
            "attempt_id": attempt["attempt_id"],
            "checkpoint_ref": recorded["event_ref"],
            "worker_ref": "worker-child", "lease_generation": 4,
        }),
        text=True, capture_output=True, check=False)
    assert completed.returncode == 0, completed.stderr
    output = [json.loads(line) for line in completed.stdout.splitlines()]
    assert output == [
        {"checkpoint_hash": checkpoint["checkpoint_hash"],
         "worker_ref": "worker-child", "lease_generation": 4},
        {"resumed": True, "outcome": "succeeded"},
    ]
    reopened = OutcomeStore(root).materialize().attempts["attempt-1"]
    assert reopened.state == "terminal"
    assert reopened.worker_ref == "worker-child"
    assert reopened.lease_generation == 4


def test_resume_retry_after_handoff_before_admission_can_start(tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    first = replace_attempt_worker(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], replacement_worker_ref="worker-new",
        lease_generation=4)
    assert first["duplicate"] is False
    calls = []
    resumed = resume_once(
        OutcomeStore(root), "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
        lease_generation=4,
        executor=lambda _context: (calls.append(True) or WorkerResult("succeeded")))
    assert resumed["resumed"] is True
    assert calls == [True]


def test_claimed_resume_lease_requires_new_generation_for_crash_recovery(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    replace_attempt_worker(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], replacement_worker_ref="worker-new",
        lease_generation=4)
    checkpoint_module.claim_resume(
        store, "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
        lease_generation=4)
    calls = []
    duplicate = resume_once(
        OutcomeStore(root), "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
        lease_generation=4,
        executor=lambda _context: (calls.append(4) or WorkerResult("succeeded")))
    assert duplicate["resumed"] is False
    assert calls == []

    recovered = resume_once(
        OutcomeStore(root), "intent-1", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"], worker_ref="worker-third",
        lease_generation=5,
        executor=lambda _context: (calls.append(5) or WorkerResult("succeeded")))
    assert recovered["resumed"] is True
    assert calls == [5]
    assert OutcomeStore(root).materialize().attempts["attempt-1"].state == "terminal"


def test_same_resume_lease_admits_only_one_concurrent_executor(tmp_path) -> None:
    root = tmp_path / "repo"
    _running_store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    entered = Event()
    release = Event()
    calls = []

    def execute(_context):
        calls.append(True)
        entered.set()
        assert release.wait(5)
        return WorkerResult("succeeded")

    def resume():
        return resume_once(
            OutcomeStore(root), "intent-1", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, executor=execute)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(resume)
        assert entered.wait(5)
        second = pool.submit(resume)
        duplicate = second.result(timeout=5)
        release.set()
        result = first.result(timeout=5)
    assert result["resumed"] is True
    assert duplicate["resumed"] is False
    assert duplicate["duplicate"] is True
    assert len(calls) == 1


def test_resume_rechecks_effect_state_after_handoff_before_executor(
        tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    original = checkpoint_module.replace_attempt_worker

    def handoff_then_begin_effect(*args, **kwargs):
        result = original(*args, **kwargs)
        store.record_effect(
            "intent-1", "attempt-1", "new-lease-effect",
            state_name="intended", target="module.py", lease_generation=4)
        return result

    monkeypatch.setattr(checkpoint_module, "replace_attempt_worker",
                        handoff_then_begin_effect)
    called = False

    def execute(_context):
        nonlocal called
        called = True
        return WorkerResult("succeeded")

    with pytest.raises(OutcomeTransitionError, match="unresolved effect"):
        resume_once(
            OutcomeStore(root), "intent-1", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, executor=execute)
    assert called is False


def test_resume_refuses_scope_revoked_between_handoff_and_executor(
        tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Project work", intent_id="intent-scoped")
    link = store.link_project("intent-scoped", "project-1", link_id="link-1")
    store.grant_project_scope("intent-scoped", "link-1", ["write"])
    store.add_work("intent-scoped", "Work on project", work_id="work-scoped",
                    project_ref="project-1")
    attempt = store.start_attempt(
        "intent-scoped", "work-scoped", attempt_id="attempt-scoped",
        worker_ref="worker-old", assignment_ref="assignment-scoped",
        lease_generation=3)
    checkpoint = create_checkpoint(
        assignment_id="assignment-scoped", intent_id="intent-scoped",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=200)
    recorded = record_checkpoint(store, checkpoint, now_ms=201)
    original = checkpoint_module.replace_attempt_worker

    def handoff_then_revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        store.revoke_project_scope("intent-scoped", link["link_id"])
        return result

    monkeypatch.setattr(checkpoint_module, "replace_attempt_worker",
                        handoff_then_revoke)
    called = False

    def execute(_context):
        nonlocal called
        called = True
        return WorkerResult("succeeded")

    with pytest.raises(OutcomeStaleError, match="write scope"):
        resume_once(
            OutcomeStore(root), "intent-scoped", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, scope_link_id=link["link_id"],
            executor=execute)
    assert called is False


def test_resume_rechecks_scope_after_durable_admission(tmp_path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Project work", intent_id="intent-scoped")
    link = store.link_project("intent-scoped", "project-1", link_id="link-1")
    store.grant_project_scope("intent-scoped", "link-1", ["write"])
    store.add_work("intent-scoped", "Work on project", work_id="work-scoped",
                    project_ref="project-1")
    attempt = store.start_attempt(
        "intent-scoped", "work-scoped", attempt_id="attempt-scoped",
        worker_ref="worker-old", assignment_ref="assignment-scoped",
        lease_generation=3)
    checkpoint = create_checkpoint(
        assignment_id="assignment-scoped", intent_id="intent-scoped",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=200)
    recorded = record_checkpoint(store, checkpoint, now_ms=201)
    original = checkpoint_module.claim_resume

    def claim_then_revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        store.revoke_project_scope("intent-scoped", link["link_id"])
        return result

    monkeypatch.setattr(checkpoint_module, "claim_resume", claim_then_revoke)
    called = False

    def execute(_context):
        nonlocal called
        called = True
        return WorkerResult("succeeded")

    with pytest.raises(OutcomeStaleError, match="scope changed before executor"):
        resume_once(
            OutcomeStore(root), "intent-scoped", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, scope_link_id=link["link_id"], executor=execute)
    assert called is False


def test_worker_replacement_requires_latest_checkpoint_and_current_scope(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent, attempt, checkpoint, recorded = _running_assignment(root)
    later = create_checkpoint(
        assignment_id="assignment-1", intent_id="intent-1",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=2, next_node_id="review",
        completed_node_ids=["edit", "verify"], safe_point=True,
        created_at_ms=102)
    record_checkpoint(store, later, now_ms=103)
    with pytest.raises(OutcomeValidationError, match="no longer latest"):
        replace_attempt_worker(
            store, "intent-1", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=4)

    root2 = tmp_path / "scoped-repo"
    root2.mkdir()
    scoped = OutcomeStore(root2)
    intent2 = scoped.submit_intent("Project work", intent_id="intent-scoped")
    link = scoped.link_project("intent-scoped", "project-1", link_id="link-1")
    scoped.grant_project_scope(
        "intent-scoped", "link-1", ["write"])
    scoped.add_work("intent-scoped", "Work on project", work_id="work-scoped",
                    project_ref="project-1")
    active = scoped.start_attempt(
        "intent-scoped", "work-scoped", attempt_id="attempt-scoped",
        worker_ref="worker-old", assignment_ref="assignment-scoped",
        lease_generation=3)
    scoped_checkpoint = create_checkpoint(
        assignment_id="assignment-scoped", intent_id="intent-scoped",
        revision_hash=intent2["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=200)
    scoped_record = record_checkpoint(scoped, scoped_checkpoint, now_ms=201)
    scoped.revoke_project_scope("intent-scoped", "link-1")
    with pytest.raises(OutcomeValidationError, match="write scope"):
        replace_attempt_worker(
            scoped, "intent-scoped", active["attempt_id"],
            checkpoint_ref=scoped_record["event_ref"],
            replacement_worker_ref="worker-new", lease_generation=4,
            scope_link_id=link["link_id"])


def test_competing_worker_replacements_serialize_on_journal(tmp_path) -> None:
    root = tmp_path / "repo"
    store, _intent, attempt, _checkpoint_data, recorded = _running_assignment(root)
    stores = [OutcomeStore(root), OutcomeStore(root)]

    def handoff(args):
        index, candidate = args
        try:
            return replace_attempt_worker(
                candidate, "intent-1", attempt["attempt_id"],
                checkpoint_ref=recorded["event_ref"],
                replacement_worker_ref=f"worker-new-{index}",
                lease_generation=4)
        except OutcomeValidationError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(handoff, enumerate(stores)))
    assert sum(result is not None for result in results) == 1
    current = OutcomeStore(root).materialize().attempts["attempt-1"]
    assert current.lease_generation == 4
    assert current.worker_ref in {"worker-new-0", "worker-new-1"}


def test_revoked_scope_interruption_replays_and_blocks_replacement_resume(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Project work", intent_id="intent-revoked")
    link = store.link_project("intent-revoked", "project-1", link_id="link-1")
    store.grant_project_scope("intent-revoked", "link-1", ["write"])
    store.add_work("intent-revoked", "Work on project", work_id="work-revoked",
                    project_ref="project-1")
    attempt = store.start_attempt(
        "intent-revoked", "work-revoked", attempt_id="attempt-revoked",
        worker_ref="worker-old", assignment_ref="assignment-revoked",
        lease_generation=3)
    checkpoint = create_checkpoint(
        assignment_id="assignment-revoked", intent_id="intent-revoked",
        revision_hash=intent["revision_hash"], worker_id="worker-old",
        lease_generation=3, checkpoint_seq=1, next_node_id="verify",
        completed_node_ids=["edit"], safe_point=True, created_at_ms=200)
    recorded = record_checkpoint(store, checkpoint, now_ms=201)
    replace_attempt_worker(
        store, "intent-revoked", attempt["attempt_id"],
        checkpoint_ref=recorded["event_ref"],
        replacement_worker_ref="worker-new", lease_generation=4,
        scope_link_id=link["link_id"])

    revoked = store.revoke_project_scope(
        "intent-revoked", link["link_id"], reason="access withdrawn")
    interruption = store.interrupt_work(
        "intent-revoked", "work-revoked", "revocation",
        reason="project access withdrawn",
        revocation_ref=revoked["record_id"])
    assert interruption["state"] == "stale"

    reopened = OutcomeStore(root)
    replayed = reopened.materialize()
    assert replayed.work["work-revoked"].state == "stale"
    assert replayed.attempts[attempt["attempt_id"]].state == "terminal"
    assert replayed.attempts[attempt["attempt_id"]].outcome == "cancelled"

    entered = False

    def execute(_context):
        nonlocal entered
        entered = True
        return WorkerResult("succeeded")

    with pytest.raises((OutcomeStaleError, OutcomeTransitionError)):
        resume_once(
            reopened, "intent-revoked", attempt["attempt_id"],
            checkpoint_ref=recorded["event_ref"], worker_ref="worker-new",
            lease_generation=4, scope_link_id=link["link_id"], executor=execute)
    assert entered is False
    assert replayed.records[-1].record_id == interruption["record_id"]
