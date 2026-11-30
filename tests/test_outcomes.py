"""Tests for the durable outcome journal and Stage 1 lifecycle (S1-A)."""

from __future__ import annotations

import json
import multiprocessing
import threading
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozagia.core import contracts as C
from ozagia.core.outcomes import (
    BackendEffectRequest,
    OutcomeBoundsError,
    OutcomeConflictError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeStore,
    OutcomeTransitionError,
    OutcomeValidationError,
    WorkerResult,
    dispatch_once,
    run_local_effect_once,
    EffectUncertainError,
    prepare_backend_effect,
    reconcile_backend_effect,
    journal_path,
    recover,
    run_once,
    sha256_bytes,
)
from ozagia.core.outcomes import records as R


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


def _store(tmp_path: Path, *, name: str = "repo",
           state: str = "state") -> OutcomeStore:
    root = tmp_path / name
    root.mkdir(exist_ok=True)
    return OutcomeStore(root, state_dir=root / state)


def _lines(store: OutcomeStore) -> list[str]:
    return store.journal.read_text(encoding="utf-8").splitlines()


def _records(store: OutcomeStore) -> list[dict]:
    return [json.loads(line) for line in _lines(store)]


def _intent(store: OutcomeStore, intent_id: str = "intent-1") -> str:
    result = store.submit_intent(
        "Add a module docstring", criteria=["docstring present"],
        context_refs=["workspace:fixture"], project_ref="project:fixture",
        interpretation="one-file documentation change",
        conversation_ref="conversation:1", intent_id=intent_id)
    return result["intent_id"]


def _process_submit(root: str, state: str, index: int, barrier) -> None:
    store = OutcomeStore(Path(root), state_dir=Path(state))
    barrier.wait(timeout=20)
    store.submit_intent(f"process intent {index}",
                        intent_id=f"intent-process-{index}")


# ---------------------------------------------------------------------------
# Store, submit, reload and replay
# ---------------------------------------------------------------------------


def test_submit_is_canonical_reloads_and_replays(tmp_path: Path) -> None:
    store = _store(tmp_path)
    result = store.submit_intent(
        "Add a module docstring", criteria=["docstring present", "no change"],
        context_refs=["workspace:fixture"], project_ref="project:fixture",
        interpretation="documentation only", principal="alice",
        conversation_ref="conversation:1", intent_id="intent-1")

    assert result["intent_id"] == "intent-1"
    assert result["revision"] == 1
    assert result["state"] == "accepted"
    assert result["duplicate"] is False

    lines = _lines(store)
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["schema"] == "ozagia.outcomes.record.v1"
    assert record["seq"] == 1
    assert record["event"] == "intent.submitted"
    assert record["intent_id"] == "intent-1"
    assert record["actor"] == "operator"
    assert isinstance(record["timestamp"], int)
    assert record["correlation_id"] is None
    assert record["causation_id"] is None
    assert record["prev_hash"] is None
    assert record["payload"]["revision"] == 1
    assert record["payload"]["parent"] is None
    assert record["payload"]["criteria"] == ["docstring present", "no change"]
    assert record["payload"]["project_ref"] == "project:fixture"
    assert record["payload"]["interpretation"] == "documentation only"
    assert lines[0] == C.canonical_json(record)
    assert record["record_hash"] == C.content_hash({
        key: value for key, value in record.items() if key != "record_hash"
    })
    assert (store.directory / "journal.jsonl").exists()
    assert (store.directory / ".lock").exists()

    reloaded = _store(tmp_path)
    page = reloaded.inspect("intent-1")
    assert page["journal"]["state"] == "current"
    assert page["intent"]["state"] == "accepted"
    assert page["intent"]["revision"] == 1
    assert page["intent"]["principal"] == "alice"
    assert page["revisions"][0]["requested_outcome"] == (
        "Add a module docstring")
    assert page["revisions"][0]["revision_hash"] == result["revision_hash"]
    assert page["work"] == []
    assert page["attempts"] == []
    assert len(page["events"]) == 1

    state = reloaded.materialize()
    assert state.cursor == 1
    assert state.intents["intent-1"].current_revision.revision_hash == (
        result["revision_hash"])

    assert not (reloaded.root / ".ozagia" / "graph.json").exists()
    assert not (reloaded.root / "graph.json").exists()


# ---------------------------------------------------------------------------
# Immutable steering and stale queued work
# ---------------------------------------------------------------------------


def test_revision_is_immutable_and_stales_only_queued_work(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    queued = store.add_work(intent, "queued change")
    running = store.add_work(intent, "running change")
    attempt = store.start_attempt(intent, running["work_id"])
    before = store.inspect(intent)
    old_revision = dict(before["revisions"][0])

    revised = store.revise_intent(
        intent, "Investigate only, do not change files",
        criteria=["investigation note"], reason="operator steering")
    assert revised["revision"] == 2
    assert revised["parent"] == old_revision["revision_hash"]
    assert revised["stale_work"] == [queued["work_id"]]

    after = store.inspect(intent)
    assert after["revisions"][0] == old_revision
    assert after["revisions"][1]["parent"] == old_revision["revision_hash"]
    assert after["revisions"][1]["criteria"] == ["investigation note"]
    assert after["revisions"][1]["reason"] == "operator steering"
    assert after["intent"]["revision"] == 2

    states = {item["work_id"]: item for item in after["work"]}
    assert states[queued["work_id"]]["state"] == "stale"
    assert states[queued["work_id"]]["stale_reason"] == "operator steering"
    assert states[queued["work_id"]]["stale_reference"] == (
        revised["revision_hash"])
    assert states[running["work_id"]]["state"] == "running"
    assert after["attempts"][0]["state"] == "running"
    assert after["attempts"][0]["attempt_id"] == attempt["attempt_id"]

    with pytest.raises(OutcomeTransitionError):
        store.start_attempt(intent, queued["work_id"])
    with pytest.raises(OutcomeStaleError):
        store.add_work(intent, "old revision work",
                       revision_hash=old_revision["revision_hash"])

    # Completed/running work keeps its original revision for audit.
    assert states[running["work_id"]]["revision_hash"] == (
        old_revision["revision_hash"])
    reloaded = _store(tmp_path)
    assert reloaded.inspect(intent)["revisions"][0] == old_revision


def test_revision_expected_state_is_checked(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    with pytest.raises(OutcomeStaleError):
        store.revise_intent(intent, "changed", expected_revision=2)
    store.revise_intent(intent, "changed", expected_revision=1)
    with pytest.raises(OutcomeStaleError):
        store.revise_intent(intent, "again", expected_revision=1)


def test_project_links_are_independent_reversible_and_primary_scoped(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    first = store.link_project(
        intent, "project:one", primary=True, provenance="operator",
        access_scope="scope:one", link_id="link-one")
    second = store.link_project(intent, "project:two", primary=True,
                                provenance="inferred", link_id="link-two")
    links = store.inspect(intent)["project_links"]
    assert [(item["link_id"], item["primary"]) for item in links] == [
        (first["link_id"], False), (second["link_id"], True)]
    assert links[0]["access_scope"] == "scope:one"

    removed = store.unlink_project(intent, first["link_id"],
                                   project_id="project:one")
    assert removed["project_id"] == "project:one"
    reloaded = _store(tmp_path)
    assert [item["project_id"] for item in reloaded.inspect(intent)["project_links"]] == [
        "project:two"]
    assert reloaded.inspect(intent)["journal"]["state"] == "current"
    with pytest.raises(OutcomeNotFoundError):
        reloaded.unlink_project(intent, first["link_id"])
    with pytest.raises(OutcomeConflictError, match="already used"):
        reloaded.link_project(intent, "project:three", link_id=first["link_id"])


def test_project_backend_mapping_has_revision_precondition(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.link_project(intent, "project:one", link_id="link-one")
    bound = store.bind_project_backend(
        intent, "project:one", "linear", "issue-1", "etag-1",
        capabilities={"read": True, "write": False}, sync_status="current")
    assert bound["mapping_revision"] == 1
    with pytest.raises(OutcomeValidationError, match="sync_status"):
        store.bind_project_backend(
            intent, "project:one", "other", "x", "etag",
            sync_status="verified")
    assert store.project_backend_operation(
        intent, bound["mapping_id"], "read")["recorded_as_supported"] is True
    assert store.project_backend_operation(
        intent, bound["mapping_id"], "write")["recorded_as_supported"] is False
    capability = store.project_backend_operation(
        intent, bound["mapping_id"], "read")
    assert capability["authorization_established"] is False
    assert capability["execution_established"] is False
    updated = store.update_project_backend(
        intent, bound["mapping_id"], "issue-2", "etag-2",
        expected_mapping_revision=1,
        capabilities={"read": True, "write": True}, sync_status="conflict")
    assert updated["mapping_revision"] == 2
    preserved = store.update_project_backend(
        intent, bound["mapping_id"], "issue-2a", "etag-2a",
        expected_mapping_revision=2)
    assert preserved["mapping_revision"] == 3
    assert store.inspect(intent)["backend_mappings"][0]["sync_status"] == "conflict"
    # The following update uses the current revision after the omitted-status
    # update above, then records a fresh status.
    updated = store.update_project_backend(
        intent, bound["mapping_id"], "issue-2b", "etag-2b",
        expected_mapping_revision=3, sync_status="conflict")
    assert updated["mapping_revision"] == 4
    with pytest.raises(OutcomeStaleError, match="precondition"):
        store.update_project_backend(
            intent, bound["mapping_id"], "issue-3", "etag-3",
            expected_mapping_revision=3)
    reloaded = _store(tmp_path)
    mapping = reloaded.inspect(intent)["backend_mappings"][0]
    assert mapping["backend_ref"] == "issue-2b"
    assert mapping["mapping_revision"] == 4
    assert mapping["sync_status"] == "conflict"
    conflict = reloaded.record_project_backend_conflict(
        intent, bound["mapping_id"], "etag-2b", "etag-remote",
        "issue-remote", detail="external edit won")
    assert conflict["duplicate"] is False
    with pytest.raises(OutcomeStaleError, match="expected revision"):
        reloaded.record_project_backend_conflict(
            intent, bound["mapping_id"], "old-etag", "etag-remote-2",
            "issue-remote-2")
    with pytest.raises(OutcomeValidationError, match="must differ"):
        reloaded.record_project_backend_conflict(
            intent, bound["mapping_id"], "etag-2b", "etag-2b",
            "issue-2b")
    assert reloaded.record_project_backend_conflict(
        intent, bound["mapping_id"], "etag-2b", "etag-remote",
        "issue-remote", detail="external edit won",
        idempotency_key=conflict["record"]["idempotency_key"])["duplicate"] is True
    # the canonical mapping remains unchanged for reconciliation.
    assert reloaded.inspect(intent)["backend_conflicts"][0][
        "observed_backend_revision"] == "etag-remote"
    assert reloaded.inspect(intent)["backend_conflicts"][0][
        "mapping_revision"] == 4
    assert reloaded.inspect(intent)["backend_conflicts"][0][
        "verification"] == "caller_reported_unverified"
    resolved = reloaded.update_project_backend(
        intent, bound["mapping_id"], "wrong-ref", "etag-remote",
        expected_mapping_revision=4)
    assert resolved["mapping_revision"] == 5
    assert "resolution" not in reloaded.inspect(intent)["backend_conflicts"][0]
    resolved = reloaded.update_project_backend(
        intent, bound["mapping_id"], "issue-remote", "etag-remote",
        expected_mapping_revision=5)
    assert resolved["mapping_revision"] == 6
    assert reloaded.inspect(intent)["backend_conflicts"][0][
        "resolution"] == "mapped_to_observed_revision"
    capability = reloaded.project_backend_operation(
        intent, bound["mapping_id"], "read")
    assert capability["recorded_sync_status"] == "conflict"
    assert capability["sync_status_verified"] is False
    reloaded.unlink_project(intent, "link-one", project_id="project:one",
                            idempotency_key="unlink-backend-project")
    assert reloaded.inspect(intent)["backend_mappings"] == []
    assert reloaded.inspect(intent)["backend_conflicts"] == []
    with pytest.raises(OutcomeNotFoundError, match="inactive"):
        reloaded.project_backend_operation(intent, bound["mapping_id"], "read")
    with pytest.raises(OutcomeNotFoundError, match="inactive"):
        reloaded.update_project_backend(
            intent, bound["mapping_id"], "issue-3", "etag-3",
            expected_mapping_revision=6)
    relinked = reloaded.link_project(intent, "project:one", link_id="link-one-new")
    assert relinked["project_id"] == "project:one"
    assert reloaded.inspect(intent)["backend_mappings"][0]["backend_ref"] == "issue-remote"
    assert reloaded.unlink_project(
        intent, relinked["link_id"], project_id="project:one",
        idempotency_key="unlink-relink")["duplicate"] is False
    assert reloaded.unlink_project(
        intent, relinked["link_id"], project_id="project:one",
        idempotency_key="unlink-relink")["duplicate"] is True
    with pytest.raises(OutcomeNotFoundError):
        reloaded.bind_project_backend(
            intent, "project:missing", "linear", "x", "etag")


def test_legacy_backend_mapping_without_sync_status_defaults_unknown(
        tmp_path: Path) -> None:
    (tmp_path / "legacy").mkdir()
    store = _store(tmp_path / "legacy")
    intent = _intent(store)
    store.link_project(intent, "project:one", link_id="link-one")
    store.bind_project_backend(intent, "project:one", "linear", "issue-1",
                               "etag-1")
    records = _records(store)
    records[-1]["payload"].pop("sync_status")
    previous = None
    for seq, record in enumerate(records, start=1):
        record["seq"] = seq
        record["prev_hash"] = previous
        record["record_hash"] = C.content_hash({
            key: value for key, value in record.items()
            if key != "record_hash"
        })
        previous = record["record_hash"]
    store.journal.write_text(
        "\n".join(C.canonical_json(record) for record in records) + "\n",
        encoding="utf-8")
    assert _store(tmp_path / "legacy").inspect(intent)["backend_mappings"][0][
        "sync_status"] == "unknown"


def test_work_dependencies_gate_queue_and_start_until_prerequisite_completes(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    prerequisite = store.add_work(intent, "prepare inputs")
    dependent = store.add_work(
        intent, "run analysis", depends_on=[prerequisite["work_id"]])

    assert dependent["depends_on"] == [prerequisite["work_id"]]
    before = len(_records(store))
    with pytest.raises(OutcomeTransitionError, match="prerequisites"):
        store.queue_attempt(intent, dependent["work_id"])
    with pytest.raises(OutcomeTransitionError, match="prerequisites"):
        store.start_attempt(intent, dependent["work_id"])
    assert len(_records(store)) == before

    first_attempt = store.start_attempt(intent, prerequisite["work_id"])
    store.finish_attempt(intent, first_attempt["attempt_id"], "succeeded")
    second_attempt = store.start_attempt(intent, dependent["work_id"])
    assert second_attempt["state"] == "running"

    reloaded = _store(tmp_path)
    items = {item["work_id"]: item for item in reloaded.inspect(intent)["work"]}
    assert items[dependent["work_id"]]["depends_on"] == [
        prerequisite["work_id"]]


def test_replay_accepts_legacy_multiple_queued_attempts_before_start(
        tmp_path: Path) -> None:
    """Old journals may contain duplicate queued claims; preserve replay."""
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "prepare inputs")
    store.queue_attempt(intent, work["work_id"], attempt_id="attempt-first")
    records = _records(store)
    duplicate = deepcopy(records[2])
    duplicate["seq"] = 4
    duplicate["record_id"] = "or-00000004-abcdef123456"
    duplicate["idempotency_key"] = "legacy-queued-attempt"
    duplicate["timestamp"] = records[2]["timestamp"] + 1
    duplicate["payload"]["attempt_id"] = "attempt-second"
    duplicate["payload"]["request_hash"] = "legacy-request-hash"
    records.insert(3, duplicate)

    previous = None
    for seq, record in enumerate(records, start=1):
        record["seq"] = seq
        record["prev_hash"] = previous
        record["record_hash"] = C.content_hash({
            key: value for key, value in record.items()
            if key != "record_hash"
        })
        previous = record["record_hash"]
    store.journal.write_text(
        "\n".join(C.canonical_json(record) for record in records) + "\n",
        encoding="utf-8")

    page = _store(tmp_path).inspect(intent)
    assert {item["attempt_id"] for item in page["attempts"]} == {
        "attempt-first", "attempt-second"}
    reloaded = _store(tmp_path)
    started = reloaded.start_attempt(intent, work["work_id"],
                                     attempt_id="attempt-first")
    assert started["state"] == "running"
    with pytest.raises(OutcomeTransitionError, match="already running"):
        reloaded.start_attempt(intent, work["work_id"],
                               attempt_id="attempt-second")


def test_work_dependencies_reject_unknown_cross_intent_and_old_revision(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    other_intent = _intent(store, "intent-2")
    with pytest.raises(OutcomeValidationError, match="existing items"):
        store.add_work(intent, "bad unknown dependency",
                       depends_on=["missing"])
    other_work = store.add_work(other_intent, "other intent work")
    with pytest.raises(OutcomeValidationError, match="same intent"):
        store.add_work(intent, "cross intent dependency",
                       depends_on=[other_work["work_id"]])

    old_work = store.add_work(intent, "old revision prerequisite")
    store.revise_intent(intent, "new revision", criteria=["new criteria"])
    with pytest.raises(OutcomeStaleError, match="same intent revision"):
        store.add_work(intent, "new work depending on old revision",
                       depends_on=[old_work["work_id"]])


def test_failed_prerequisite_keeps_dependent_work_blocked(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    prerequisite = store.add_work(intent, "prepare inputs")
    dependent = store.add_work(
        intent, "run analysis", depends_on=[prerequisite["work_id"]])
    attempt = store.start_attempt(intent, prerequisite["work_id"])
    store.finish_attempt(intent, attempt["attempt_id"], "failed")

    with pytest.raises(OutcomeTransitionError, match="prerequisites"):
        store.start_attempt(intent, dependent["work_id"])


def test_failed_work_can_be_explicitly_retried_with_new_attempt(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "retryable work")
    first = store.start_attempt(intent, work["work_id"])
    store.finish_attempt(intent, first["attempt_id"], "failed")
    with pytest.raises(OutcomeTransitionError):
        store.start_attempt(intent, work["work_id"])

    retried = store.retry_work(intent, work["work_id"], reason="transient failure",
                               idempotency_key="retry-1")
    assert retried["state"] == "queued"
    assert store.retry_work(intent, work["work_id"], reason="transient failure",
                            idempotency_key="retry-1")["duplicate"] is True
    second = store.start_attempt(intent, work["work_id"])
    assert second["attempt_id"] != first["attempt_id"]
    store.finish_attempt(intent, second["attempt_id"], "succeeded")
    assert store.inspect(intent)["work"][0]["state"] == "completed"
    assert len(store.inspect(intent)["attempts"]) == 2
    with pytest.raises(OutcomeTransitionError, match="only failed"):
        store.retry_work(intent, work["work_id"])


def test_failed_work_from_old_revision_cannot_be_retried(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "stale retry")
    attempt = store.start_attempt(intent, work["work_id"])
    store.finish_attempt(intent, attempt["attempt_id"], "failed")
    store.revise_intent(intent, "changed objective")
    with pytest.raises(OutcomeStaleError, match="superseded"):
        store.retry_work(intent, work["work_id"], idempotency_key="stale-retry")
    with pytest.raises(OutcomeTransitionError, match="retry_work"):
        store.transition_work(intent, work["work_id"], "queued")
    assert store.inspect(intent)["work"][0]["state"] == "failed"


def test_ready_work_returns_stable_frontier_and_is_read_only(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    first = store.add_work(intent, "prepare inputs")
    joined = store.add_work(
        intent, "run analysis", depends_on=[first["work_id"]])
    independent = store.add_work(intent, "collect separate evidence")
    journal_before = store.journal.read_bytes()

    frontier = store.ready_work(intent)
    assert [item["work_id"] for item in frontier["items"]] == [
        first["work_id"], independent["work_id"]]
    assert frontier["count"] == 2
    assert frontier["truncated"] is False
    assert store.journal.read_bytes() == journal_before
    assert store.ready_work(intent, limit=1)["truncated"] is True

    queued_attempt = store.queue_attempt(intent, independent["work_id"])
    with pytest.raises(OutcomeTransitionError, match="already active"):
        store.queue_attempt(intent, independent["work_id"],
                            attempt_id="another-attempt")
    claimed_frontier = store.ready_work(intent)
    assert [item["work_id"] for item in claimed_frontier["items"]] == [
        first["work_id"]]
    # Polling after the scheduler starts the queued attempt must not expose it
    # again either.
    store.start_attempt(intent, independent["work_id"],
                       attempt_id=queued_attempt["attempt_id"])
    assert [item["work_id"] for item in store.ready_work(intent)["items"]] == [
        first["work_id"]]

    attempt = store.start_attempt(intent, first["work_id"])
    store.finish_attempt(intent, attempt["attempt_id"], "succeeded")
    next_frontier = store.ready_work(intent)
    assert [item["work_id"] for item in next_frontier["items"]] == [
        joined["work_id"]]


def test_legacy_work_record_without_dependencies_replays_as_independent(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "legacy work")
    records = _records(store)
    work_record = records[-1]
    assert work_record["event"] == R.WORK_ADDED
    work_record["payload"].pop("depends_on")
    work_record["record_hash"] = C.content_hash({
        key: value for key, value in work_record.items()
        if key != "record_hash"
    })
    store.journal.write_text(
        "\n".join(C.canonical_json(record) for record in records) + "\n",
        encoding="utf-8")

    reloaded = _store(tmp_path)
    item = next(row for row in reloaded.inspect(intent)["work"]
                if row["work_id"] == work["work_id"])
    assert item["depends_on"] == []
    assert reloaded.start_attempt(intent, work["work_id"])["state"] == (
        "running")


# ---------------------------------------------------------------------------
# Idempotency and conflicts
# ---------------------------------------------------------------------------


def test_idempotent_duplicate_and_payload_conflict(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = store.submit_intent(
        "Add a docstring", intent_id="intent-1", idempotency_key="submit-1")
    duplicate = store.submit_intent(
        "Add a docstring", intent_id="intent-1", idempotency_key="submit-1")
    assert duplicate["duplicate"] is True
    assert duplicate["intent_id"] == first["intent_id"]
    assert duplicate["revision_hash"] == first["revision_hash"]
    assert len(_lines(store)) == 1

    with pytest.raises(OutcomeConflictError) as conflict:
        store.submit_intent(
            "Do something different", intent_id="intent-1",
            idempotency_key="submit-1")
    assert conflict.value.code == "outcomes.conflict"

    event = store.append_event(
        "intent-1", "progress", {"percent": 10}, idempotency_key="event-1")
    repeat = store.append_event(
        "intent-1", "progress", {"percent": 10}, idempotency_key="event-1")
    assert repeat["duplicate"] is True
    assert repeat["event_ref"] == event["event_ref"]
    count = len(_lines(store))
    with pytest.raises(OutcomeConflictError):
        store.append_event(
            "intent-1", "progress", {"percent": 20},
            idempotency_key="event-1")
    assert len(_lines(store)) == count


def test_submit_retry_without_explicit_key_is_a_duplicate(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = store.submit_intent("same", intent_id="intent-1")
    second = store.submit_intent("same", intent_id="intent-1")
    assert second["duplicate"] is True
    assert second["revision_hash"] == first["revision_hash"]
    assert len(_lines(store)) == 1
    with pytest.raises(OutcomeConflictError):
        store.submit_intent("different", intent_id="intent-1")


# ---------------------------------------------------------------------------
# Recovery and integrity
# ---------------------------------------------------------------------------


def test_torn_tail_is_truncated_on_recovery(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.append_event(intent, "note", {"step": 1})
    store.append_event(intent, "note", {"step": 2})
    complete = len(_lines(store))
    with store.journal.open("ab") as handle:
        handle.write(b'{"schema":"ozagia.outcomes.record.v1"')

    page = store.inspect(intent)
    assert page["journal"]["state"] == "partial"
    assert page["journal"]["torn_bytes"] > 0
    assert len(page["events"]) == 3

    report = store.recover()
    assert report["state"] == "recovered"
    assert report["recovered"] is True
    assert report["truncated_bytes"] > 0
    assert report["records"] == complete
    assert len(_lines(store)) == complete
    assert store.recover()["truncated_bytes"] == 0

    store.append_event(intent, "note", {"step": 3})
    assert len(_lines(store)) == complete + 1
    assert store.follow(0)["tail_truncated"] is False


def test_malformed_interior_fails_closed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.append_event(intent, "note", {"step": 1})
    lines = _lines(store)
    damaged = [lines[0], "this is not json", lines[1]]
    store.journal.write_text("\n".join(damaged) + "\n", encoding="utf-8")
    before = store.journal.read_bytes()

    with pytest.raises(OutcomeIntegrityError):
        store.inspect(intent)
    with pytest.raises(OutcomeIntegrityError):
        store.recover()
    with pytest.raises(OutcomeIntegrityError):
        store.append_event(intent, "note", {"step": 2})
    assert store.journal.read_bytes() == before


def test_hash_chain_damage_fails_closed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.append_event(intent, "note", {"step": 1})
    records = _records(store)
    records[1]["payload"]["data"]["step"] = 99
    store.journal.write_text(
        "\n".join(C.canonical_json(record) for record in records) + "\n",
        encoding="utf-8")

    with pytest.raises(OutcomeIntegrityError):
        store.materialize()
    with pytest.raises(OutcomeIntegrityError):
        store.recover()


def test_replay_rejects_an_invalid_transition(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    first = json.loads(_lines(store)[0])
    payload = {
        "schema": R.INTENT_TRANSITION_SCHEMA,
        "from_state": "accepted",
        "to_state": "accepted",
        "reason": "not a real move",
        "outcome_ref": None,
        "decision_ref": None,
        "request_hash": "0" * 64,
    }
    second = R.make_record(
        seq=2, event=R.INTENT_TRANSITIONED, intent_id=intent,
        actor="operator", timestamp=first["timestamp"], payload=payload,
        idempotency_key="bad-transition", prev_hash=first["record_hash"])
    store.journal.write_text(
        C.canonical_json(first) + "\n" +
        C.canonical_json(second.to_dict()) + "\n", encoding="utf-8")

    with pytest.raises(OutcomeIntegrityError):
        store.materialize()
    with pytest.raises(OutcomeIntegrityError):
        store.inspect(intent)
    with pytest.raises(OutcomeIntegrityError):
        store.recover()


def test_recover_on_absent_store_does_not_create_it(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    report = recover(root)
    assert report["state"] == "absent"
    assert report["records"] == 0
    assert not (root / ".ozagia").exists()


# ---------------------------------------------------------------------------
# Intent lifecycle
# ---------------------------------------------------------------------------


def test_invalid_intent_transitions_are_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)

    with pytest.raises(OutcomeValidationError):
        store.transition_intent(intent, "not-a-state")
    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "satisfied")
    store.transition_intent(intent, "running")
    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "accepted")
    store.transition_intent(intent, "waiting_decision")
    with pytest.raises((OutcomeNotFoundError, OutcomeTransitionError)):
        store.start_attempt(intent, "work-missing")
    store.transition_intent(intent, "running")
    store.cancel_intent(intent, reason="operator stop")
    with pytest.raises(OutcomeTransitionError):
        store.cancel_intent(intent)
    with pytest.raises(OutcomeTransitionError):
        store.revise_intent(intent, "after cancel")
    assert store.inspect(intent)["intent"]["state"] == "cancelled"


def test_attempt_lifecycle_and_lease_generation(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "change app/base.py")
    queued = store.queue_attempt(
        intent, work["work_id"], attempt_id="attempt-1",
        worker_ref="worker:old", baseline_ref="git:abc123",
        lease_generation=7)
    assert queued["state"] == "queued"
    reloaded = _store(tmp_path)
    assert reloaded.inspect(intent)["attempts"][0]["state"] == "queued"

    started = reloaded.start_attempt(
        intent, work["work_id"], attempt_id="attempt-1",
        worker_ref="worker:new")
    assert started["state"] == "running"
    assert started["lease_generation"] == 7
    assert reloaded.inspect(intent)["attempts"][0]["baseline_ref"] == (
        "git:abc123")
    assert reloaded.inspect(intent)["intent"]["state"] == "running"

    count = len(_lines(reloaded))
    with pytest.raises(OutcomeStaleError):
        reloaded.finish_attempt(
            intent, "attempt-1", "succeeded", lease_generation=6)
    assert len(_lines(reloaded)) == count

    finished = reloaded.finish_attempt(
        intent, "attempt-1", "succeeded", lease_generation=7,
        evidence_refs=["evidence:test"])
    assert finished["state"] == "terminal"
    assert finished["outcome"] == "succeeded"
    page = reloaded.inspect(intent)
    assert page["work"][0]["state"] == "completed"
    assert page["attempts"][0]["state"] == "terminal"
    assert page["attempts"][0]["outcome"] == "succeeded"

    with pytest.raises(OutcomeTransitionError):
        reloaded.start_attempt(
            intent, work["work_id"], attempt_id="attempt-1")
    with pytest.raises(OutcomeTransitionError):
        reloaded.queue_attempt(intent, work["work_id"])


def test_uncertain_attempt_moves_work_to_waiting(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "uncertain change")
    attempt = store.start_attempt(intent, work["work_id"])
    store.finish_attempt(intent, attempt["attempt_id"], "uncertain",
                         detail="worker disappeared")
    page = store.inspect(intent)
    assert page["attempts"][0]["state"] == "terminal"
    assert page["attempts"][0]["outcome"] == "uncertain"
    assert page["work"][0]["state"] == "waiting"
    with pytest.raises(OutcomeTransitionError):
        store.queue_attempt(intent, work["work_id"])


# ---------------------------------------------------------------------------
# Satisfaction hook
# ---------------------------------------------------------------------------


def test_satisfied_requires_outcome_evidence_and_approved_decision(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.transition_intent(intent, "running")

    store.record_outcome(intent, evidence_refs=[])
    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "satisfied")

    store.record_gate(
        intent, "gate-1", required=True, action_digest="sha256:" + "a" * 64,
        target="app/base.py", expected_base="git:base")
    rejected = store.record_decision(
        intent, "gate-1", "rejected", detail="not yet")
    store.record_outcome(
        intent, evidence_refs=["evidence:validation"],
        decision_ref=rejected["decision_ref"])
    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "satisfied")

    approved = store.record_decision(
        intent, "gate-1", "approved", detail="operator accepted")
    outcome = store.record_outcome(
        intent, evidence_refs=["evidence:validation", "evidence:diff"],
        criteria_satisfied=["docstring present"],
        decision_ref=approved["decision_ref"], summary="verified")
    satisfied = store.transition_intent(
        intent, "satisfied", outcome_ref=outcome["outcome_ref"])
    assert satisfied["state"] == "satisfied"

    page = store.inspect(intent)
    assert page["intent"]["state"] == "satisfied"
    assert page["intent"]["outcome_ref"] == outcome["outcome_ref"]
    assert page["intent"]["decision_ref"] == approved["decision_ref"]
    assert page["outcome"]["decision_ref"] == approved["decision_ref"]
    assert page["decisions"][-1]["decision"] == "approved"

    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "running")
    with pytest.raises(OutcomeTransitionError):
        store.revise_intent(intent, "too late")


def test_satisfaction_is_bound_to_current_revision(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.transition_intent(intent, "running")
    store.record_gate(intent, "gate-1")
    decision = store.record_decision(intent, "gate-1", "approved")
    store.revise_intent(intent, "a narrower request", reason="steer")
    with pytest.raises(OutcomeStaleError):
        store.record_outcome(
            intent, evidence_refs=["evidence:old"],
            decision_ref=decision["decision_ref"])
    store.record_outcome(intent, evidence_refs=["evidence:current"])
    with pytest.raises(OutcomeTransitionError):
        store.transition_intent(intent, "satisfied")


# ---------------------------------------------------------------------------
# Event cursor and bounded reads
# ---------------------------------------------------------------------------


def test_follow_cursor_exactly_once_filter_and_gap(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = _intent(store, "intent-1")
    store.append_event(first, "note", {"n": 1})
    store.append_event(first, "note", {"n": 2})
    second = _intent(store, "intent-2")
    store.append_event(second, "note", {"n": 3})

    page = store.follow(0, limit=2)
    assert page["count"] == 2
    assert page["more"] is True
    assert page["truncated"] is True
    assert [item["seq"] for item in page["records"]] == [1, 2]
    assert page["cursor"] == 2
    rest = store.follow(page["cursor"], limit=100)
    assert rest["more"] is False
    assert [item["seq"] for item in rest["records"]] == [3, 4, 5]

    all_records = store.follow(0, limit=100)["records"]
    assert [item["seq"] for item in all_records] == [1, 2, 3, 4, 5]
    assert len({item["seq"] for item in all_records}) == 5

    filtered = store.follow(0, intent_id=first, limit=100)
    assert {item["intent_id"] for item in filtered["records"]} == {first}
    assert [item["seq"] for item in filtered["records"]] == [1, 2, 3]
    typed = store.follow(0, event_type="event.appended", limit=100)
    assert typed["count"] == 3

    assert store.follow(99, limit=10)["records"] == []
    assert store.follow(99, limit=10)["cursor"] == 99

    # A journal whose leading record was removed reports the gap rather than
    # silently pretending the cursor starts at the first available record.
    gap_root = tmp_path / "gap"
    gap_root.mkdir()
    gap_dir = gap_root / "state"
    gap_dir.mkdir()
    gap_lines = _lines(store)[1:]
    (gap_dir / "journal.jsonl").write_text(
        "\n".join(gap_lines) + "\n", encoding="utf-8")
    gap_store = OutcomeStore(gap_root, state_dir=gap_dir)
    gap = gap_store.follow(0, limit=100)
    assert gap["gap"] == {
        "expected_seq": 1, "first_available_seq": 2, "missing": 1,
    }
    assert gap["records"][0]["seq"] == 2


def test_follow_reports_tail_truncation_and_inspect_is_bounded(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    for index in range(5):
        store.append_event(intent, "note", {"n": index})
    with store.journal.open("ab") as handle:
        handle.write(b'{"torn":')
    page = store.follow(0, limit=100)
    assert page["tail_truncated"] is True
    assert page["torn_bytes"] > 0
    assert page["journal_state"] == "partial"
    assert page["count"] == 6

    inspected = store.inspect(intent, events_limit=2)
    assert len(inspected["events"]) == 2
    assert inspected["event_count"] == 6
    assert inspected["events_truncated"] is True
    assert inspected["events"][-1]["seq"] == 6


def test_list_active_is_bounded_and_deterministic(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = _intent(store, "intent-1")
    second = _intent(store, "intent-2")
    third = _intent(store, "intent-3")
    store.cancel_intent(second)
    store.transition_intent(first, "running")

    page = store.list_active(limit=10)
    assert page["total"] == 2
    assert page["count"] == 2
    assert page["truncated"] is False
    assert [item["intent_id"] for item in page["intents"]] == [
        first, third]
    assert page == store.list_active(limit=10)

    bounded = store.list_active(limit=1)
    assert bounded["count"] == 1
    assert bounded["total"] == 2
    assert bounded["truncated"] is True
    assert all(item["state"] != "cancelled" for item in page["intents"])
    assert third in {item["intent_id"] for item in page["intents"]}


# ---------------------------------------------------------------------------
# Reserved effect/evidence schemas
# ---------------------------------------------------------------------------


def test_reserved_effect_and_evidence_records(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "change")
    attempt = store.start_attempt(intent, work["work_id"])
    evidence = store.record_evidence(
        intent, source="git diff --check", artifact_digest="sha256:" + "b" * 64,
        method="deterministic-shell", coverage="changed file",
        refs=["workspace:fixture"])
    assert evidence["evidence_ref"].startswith("or-")
    intended = store.record_effect(
        intent, attempt["attempt_id"], "effect-1", state_name="intended",
        target="app/base.py", expected_base="git:base")
    applied = store.record_effect(
        intent, attempt["attempt_id"], "effect-1", state_name="applied",
        target="app/base.py", expected_base="git:base",
        observed_receipt={"new_base": "git:new", "bytes": 209})
    assert applied["record_id"] != intended["record_id"]

    page = store.inspect(intent)
    assert page["evidence"][0]["source"] == "git diff --check"
    assert [item["state"] for item in page["effects"]] == [
        "intended", "applied"]
    assert page["effects"][-1]["observed_receipt"]["bytes"] == 209

    with pytest.raises(OutcomeStaleError):
        store.record_effect(
            intent, attempt["attempt_id"], "effect-1", state_name="applied",
            target="app/base.py", lease_generation=999)


# ---------------------------------------------------------------------------
# Bounds, isolation and concurrency
# ---------------------------------------------------------------------------


def test_bounded_values_raise_typed_errors(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(OutcomeBoundsError):
        store.submit_intent("x" * 5000)
    with pytest.raises(OutcomeValidationError):
        store.submit_intent("valid", criteria=["same", "same"])
    intent = _intent(store)
    with pytest.raises(OutcomeBoundsError):
        store.append_event(intent, "note", {"data": "x" * 20_000})
    with pytest.raises(OutcomeValidationError):
        store.follow(-1)


def test_default_state_directory_is_isolated(tmp_path: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    external = tmp_path / "external-state"
    monkeypatch.setenv("OZAGIA_STATE_DIR", str(external))
    store = OutcomeStore(root)
    intent = _intent(store)
    store.append_event(intent, "note", {"ok": True})

    assert (external / "outcomes" / "journal.jsonl").exists()
    assert journal_path(root) == external.resolve() / "outcomes" / "journal.jsonl"
    assert not (root / ".ozagia").exists()
    assert not any(root.rglob("graph.json"))
    assert not any(root.rglob("*.pyc"))


def test_concurrent_writers_serialize(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    state = root / "state"
    count = 12
    barrier = threading.Barrier(count)

    def write(index: int) -> str:
        store = OutcomeStore(root, state_dir=state)
        barrier.wait(timeout=10)
        return store.submit_intent(
            f"intent {index}", intent_id=f"intent-{index}")["intent_id"]

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(write, index) for index in range(count)]
        ids = {future.result(timeout=30) for future in futures}
    assert len(ids) == count

    store = OutcomeStore(root, state_dir=state)
    records = _records(store)
    assert [record["seq"] for record in records] == list(
        range(1, count + 1))
    page = store.follow(0, limit=100)
    assert page["count"] == count
    assert page["gap"] is None
    assert store.materialize().cursor == count


def test_concurrent_process_writers_serialize(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    state = root / "process-state"
    count = 4
    context = multiprocessing.get_context("fork")
    barrier = context.Barrier(count)
    processes = [
        context.Process(
            target=_process_submit,
            args=(str(root), str(state), index, barrier))
        for index in range(count)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
        assert process.exitcode == 0

    store = OutcomeStore(root, state_dir=state)
    records = _records(store)
    assert [record["seq"] for record in records] == list(
        range(1, count + 1))
    assert store.materialize().cursor == count


def test_dispatch_once_starts_one_frontier_item_and_is_empty_on_repoll(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    work = store.add_work(intent, "Dispatch one item", work_id="work-dispatch")
    started = dispatch_once(store, intent, worker_ref="worker:pilot",
                            assignment_ref="assignment:pilot")
    assert started["work_id"] == work["work_id"]
    assert started["state"] == "running"
    assert started["record"]["payload"]["worker_ref"] == "worker:pilot"
    assert dispatch_once(store, intent, worker_ref="worker:pilot") is None


def test_dispatch_once_bounds_worker_key_and_loses_concurrent_race_cleanly(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-dispatch-race")
    store.add_work(intent, "Dispatch race", work_id="work-race")
    workers = ["worker/" + ("x" * 500), "worker with spaces"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda worker: dispatch_once(store, intent, worker_ref=worker),
            workers))
    assert sum(result is not None for result in results) == 1
    assert sum(result is None for result in results) == 1
    assert len(store.inspect(intent)["attempts"]) == 1


def test_dispatch_once_same_worker_gets_new_attempt_after_retry(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-dispatch-retry")
    item = store.add_work(intent, "Retry dispatch", work_id="work-retry")
    first = dispatch_once(store, intent, worker_ref="worker:pilot",
                          assignment_ref="assignment:one")
    store.finish_attempt(intent, first["attempt_id"], "failed")
    store.retry_work(intent, item["work_id"], reason="pilot retry")
    second = dispatch_once(store, intent, worker_ref="worker:pilot",
                           assignment_ref="assignment:two")
    assert second is not None
    assert second["attempt_id"] != first["attempt_id"]
    assert second["record"]["payload"]["assignment_ref"] == "assignment:two"


def test_host_bound_marker_cannot_be_started_before_pin(tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-bound-marker")
    item = store.add_work(intent, "Host-bound work", work_id="work-bound")
    revision = store.inspect(intent)["intent"]["revision_hash"]
    store.append_event(
        intent, "dev_manager.work_bound",
        {"schema": "ozagia.outcomes.dev_manager_work_pin.v1",
         "pin": {"intent_id": intent, "work_id": item["work_id"],
                 "attempt_id": "attempt-bound", "revision_hash": revision}},
        actor="dev_manager_adapter")

    with pytest.raises(OutcomeStaleError, match="latest journaled host work pin"):
        store.start_attempt(intent, item["work_id"], attempt_id="attempt-bound")


def test_unresolved_effect_blocks_new_start_and_direct_running_transition(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-effect-fence")
    item = store.add_work(intent, "Fenced work", work_id="work-fence")
    first = store.start_attempt(intent, item["work_id"], attempt_id="attempt-one")
    store.record_effect(
        intent, first["attempt_id"], "effect-fence", state_name="intended",
        target="app.py", expected_base="a" * 64,
        observed_receipt={}, lease_generation=first["lease_generation"])
    with pytest.raises(OutcomeTransitionError, match="effect is in flight"):
        store.finish_attempt(intent, first["attempt_id"], "succeeded",
                             lease_generation=first["lease_generation"])
    with pytest.raises(OutcomeTransitionError, match="effect is unresolved"):
        store.transition_work(intent, item["work_id"], "completed")
    store.finish_attempt(intent, first["attempt_id"], "uncertain",
                        lease_generation=first["lease_generation"])
    store.record_effect(
        intent, first["attempt_id"], "effect-fence", state_name="reconciled",
        target="app.py", expected_base="a" * 64,
        observed_receipt={"resolution": "failed"},
        lease_generation=first["lease_generation"])
    store.transition_work(intent, item["work_id"], "failed", reason="effect uncertain")
    store.retry_work(intent, item["work_id"], reason="reconcile first")

    item_two = store.add_work(intent, "Other fenced work", work_id="work-two")
    attempt_two = store.start_attempt(intent, item_two["work_id"],
                                      attempt_id="attempt-two-source")
    store.record_effect(
        intent, attempt_two["attempt_id"], "effect-fence",
        state_name="intended", target="other.py", expected_base="b" * 64,
        observed_receipt={}, lease_generation=attempt_two["lease_generation"])
    store.finish_attempt(intent, attempt_two["attempt_id"], "uncertain",
                         lease_generation=attempt_two["lease_generation"])

    store.record_effect(
        intent, first["attempt_id"], "effect-fence", state_name="reconciled",
        target="app.py", expected_base="a" * 64,
        observed_receipt={"resolution": "failed"},
        lease_generation=first["lease_generation"])
    assert store.start_attempt(
        intent, item["work_id"], attempt_id="attempt-two") is not None
    with pytest.raises(OutcomeTransitionError, match="effect is unresolved"):
        store.record_outcome(intent, status="satisfied")


def test_run_once_executes_explicit_worker_and_finishes_attempt(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-run-once")
    work = store.add_work(intent, "Run bounded worker", work_id="work-run")

    seen: list[str] = []

    def execute(attempt: dict) -> WorkerResult:
        seen.append(attempt["attempt_id"])
        return WorkerResult("succeeded", detail="worker completed")

    result = run_once(store, intent, worker_ref="worker:pilot",
                      assignment_ref="assignment:pilot", executor=execute)

    assert result is not None
    assert seen == [result["attempt"]["attempt_id"]]
    assert result["attempt"]["work_id"] == work["work_id"]
    assert result["finished"]["state"] == "terminal"
    assert result["finished"]["outcome"] == "succeeded"
    assert result["finished"]["record"]["payload"]["detail"] == (
        "worker completed")
    assert run_once(store, intent, worker_ref="worker:pilot",
                    executor=execute) is None


def test_run_local_effect_once_applies_one_file_and_records_effect(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "app.py"
    target.write_text("before\n", encoding="utf-8")
    store = OutcomeStore(root, state_dir=tmp_path / "state")
    intent = _intent(store, intent_id="intent-local-effect")
    store.add_work(intent, "Apply local edit", work_id="work-local")

    result = run_local_effect_once(
        store, intent, worker_ref="worker:local", target="app.py",
        expected_base=sha256_bytes(b"before\n"), new_text="after\n")

    assert result is not None
    assert result["finished"]["outcome"] == "succeeded"
    assert target.read_text(encoding="utf-8") == "after\n"
    effect = store.inspect(intent)["effects"][-1]
    assert effect["state"] == "applied"
    assert result["finished"]["record"]["payload"]["evidence_refs"] == [
        effect["record_id"]]


def test_run_local_effect_once_records_stale_refusal_as_failed(
        tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    target = root / "app.py"
    target.write_text("before\n", encoding="utf-8")
    store = OutcomeStore(root, state_dir=tmp_path / "state")
    intent = _intent(store, intent_id="intent-local-stale")
    store.add_work(intent, "Reject stale edit", work_id="work-stale")

    result = run_local_effect_once(
        store, intent, worker_ref="worker:local", target="app.py",
        expected_base="0" * 64, new_text="after\n")

    assert result is not None
    assert result["finished"]["outcome"] == "failed"
    assert target.read_text(encoding="utf-8") == "before\n"


def test_run_local_effect_once_preserves_uncertain_effect_state(
        tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("before\n", encoding="utf-8")
    store = OutcomeStore(root, state_dir=tmp_path / "state")
    intent = _intent(store, intent_id="intent-local-uncertain")
    store.add_work(intent, "Reconcile uncertain edit", work_id="work-uncertain")

    class UncertainAdapter:
        def __init__(self, _store):
            pass

        def apply(self, _request):
            class UncertainEffect:
                effect_ref = "effect-uncertain"
                applied = False

            return UncertainEffect()

    monkeypatch.setattr(
        "ozagia.core.outcomes.worker.EffectAdapter", UncertainAdapter)
    result = run_local_effect_once(
        store, intent, worker_ref="worker:local", target="app.py",
        expected_base=sha256_bytes(b"before\n"), new_text="after\n")

    assert result is not None
    assert result["finished"]["outcome"] == "uncertain"
    assert result["finished"]["state"] == "terminal"
    assert result["finished"]["record"]["payload"]["evidence_refs"] == [
        "effect-uncertain"]


def test_run_once_records_worker_exception_as_uncertain_attempt(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-run-failure")
    store.add_work(intent, "Fail bounded worker", work_id="work-failure")

    def execute(_attempt: dict) -> WorkerResult:
        raise RuntimeError("disposable worker error")

    result = run_once(store, intent, worker_ref="worker:pilot",
                      executor=execute)

    assert result is not None
    assert result["finished"]["outcome"] == "uncertain"
    assert result["finished"]["record"]["payload"]["detail"] == (
        "worker outcome uncertain")


def test_run_once_marks_effect_before_exception_uncertain(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-run-uncertain")
    store.add_work(intent, "Effect then lose response", work_id="work-uncertain")
    applied = False

    def execute(_attempt: dict) -> WorkerResult:
        nonlocal applied
        applied = True
        raise RuntimeError("response lost after effect")

    result = run_once(store, intent, worker_ref="worker:pilot",
                      executor=execute)

    assert applied is True
    assert result["finished"]["outcome"] == "uncertain"


def test_run_once_records_cancellation_uncertain_then_reraises(
        tmp_path: Path) -> None:
    class WorkerCancelled(BaseException):
        pass

    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-run-cancelled")
    store.add_work(intent, "Cancelled worker", work_id="work-cancelled")

    def execute(_attempt: dict) -> WorkerResult:
        raise WorkerCancelled("worker cancelled")

    with pytest.raises(WorkerCancelled, match="worker cancelled"):
        run_once(store, intent, worker_ref="worker:pilot", executor=execute)
    attempt = store.inspect(intent)["attempts"][0]
    assert attempt["outcome"] == "uncertain"


@pytest.mark.parametrize("bad_result", [object(), WorkerResult("bogus"),
                                         WorkerResult([]),
                                         WorkerResult("succeeded", (42,)),
                                         WorkerResult("succeeded", ("",)),
                                         WorkerResult("succeeded", tuple(
                                             f"evidence:{index}" for index in
                                             range(65)))])
def test_run_once_records_malformed_worker_result_as_uncertain(
        tmp_path: Path, bad_result: object) -> None:
    store = _store(tmp_path)
    intent = _intent(store, intent_id="intent-run-malformed")
    store.add_work(intent, "Malformed worker", work_id="work-malformed")

    result = run_once(store, intent, worker_ref="worker:pilot",
                      executor=lambda _attempt: bad_result)  # type: ignore

    assert result["finished"]["outcome"] == "uncertain"


def test_backend_effect_is_durably_fenced_before_adapter_call(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.link_project(intent, "project:one", link_id="link-one")
    mapping = store.bind_project_backend(
        intent, "project:one", "linear", "issue-1", "etag-1",
        capabilities={"write": True})
    work = store.add_work(intent, "Update issue")
    attempt = store.start_attempt(intent, work["work_id"])
    request = BackendEffectRequest(
        intent, attempt["attempt_id"], mapping["mapping_id"], "issue-1", 1,
        {"title": "updated"}, "backend-effect-1")
    prepared = prepare_backend_effect(store, request)
    assert prepared["state"] == "intended"
    assert prepared["fence"]
    receipt = store.inspect(intent)["effects"][-1]["observed_receipt"]
    assert receipt["effect_kind"] == "project_backend"
    assert receipt["mapping_revision"] == 1
    assert receipt["request_digest"]

    with pytest.raises(EffectUncertainError):
        prepare_backend_effect(store, request)
    with pytest.raises(OutcomeConflictError):
        prepare_backend_effect(store, BackendEffectRequest(
            intent, attempt["attempt_id"], mapping["mapping_id"], "issue-1", 1,
            {"title": "different"}, "backend-effect-1"))
    with pytest.raises(OutcomeStaleError):
        prepare_backend_effect(store, BackendEffectRequest(
            intent, attempt["attempt_id"], mapping["mapping_id"], "issue-1", 2,
            {"title": "updated"}, "backend-effect-2"))


def test_backend_effect_same_key_race_has_one_unresolved_owner(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.link_project(intent, "project:one", link_id="link-one")
    mapping = store.bind_project_backend(
        intent, "project:one", "linear", "issue-1", "etag-1",
        capabilities={"write": True})
    work = store.add_work(intent, "Update issue")
    attempt = store.start_attempt(intent, work["work_id"])
    request = BackendEffectRequest(
        intent, attempt["attempt_id"], mapping["mapping_id"], "issue-1", 1,
        {"title": "updated"}, "backend-effect-race")

    def prepare() -> str:
        try:
            prepare_backend_effect(store, request)
            return "prepared"
        except EffectUncertainError:
            return "uncertain"
        except OutcomeConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: prepare(), range(2)))
    assert results.count("prepared") == 1
    assert results.count("uncertain") + results.count("conflict") == 1
    assert len(store.inspect(intent)["effects"]) == 1


def test_backend_effect_reconciliation_survives_mapping_change(
        tmp_path: Path) -> None:
    store = _store(tmp_path)
    intent = _intent(store)
    store.link_project(intent, "project:one", link_id="link-one")
    mapping = store.bind_project_backend(
        intent, "project:one", "linear", "issue-1", "etag-1",
        capabilities={"write": True})
    work = store.add_work(intent, "Update issue")
    attempt = store.start_attempt(intent, work["work_id"])
    request = BackendEffectRequest(
        intent, attempt["attempt_id"], mapping["mapping_id"], "issue-1", 1,
        {"title": "updated"}, "backend-effect-reconcile")
    prepare_backend_effect(store, request)
    with pytest.raises(OutcomeValidationError):
        store.record_effect(
            intent, attempt["attempt_id"], request.effect_key,
            state_name="reconciled", target="issue-1",
            expected_base="etag-1", observed_receipt={"resolution": "failed"},
            revision_hash=attempt["revision_hash"],
            backend_reconcile_resolution="failed")
    store.update_project_backend(
        intent, mapping["mapping_id"], "issue-2", "etag-2",
        expected_mapping_revision=1)
    other_work = store.add_work(intent, "Independent update")
    other_attempt = store.start_attempt(intent, other_work["work_id"])
    with pytest.raises(OutcomeConflictError):
        reconcile_backend_effect(
            store, intent, other_attempt["attempt_id"], request.effect_key,
            "applied", observed_backend_ref="issue-1",
            observed_backend_revision="etag-1")
    with pytest.raises(OutcomeStaleError):
        reconcile_backend_effect(
            store, intent, attempt["attempt_id"], "backend-effect-reconcile",
            "applied", observed_backend_ref="issue-2",
            observed_backend_revision="etag-2")
    resolved = reconcile_backend_effect(
        store, intent, attempt["attempt_id"], request.effect_key, "applied",
        observed_backend_ref="issue-1", observed_backend_revision="etag-1")
    assert resolved["resolution"] == "applied"
    assert resolved["verification"] == "caller_reported_unverified"
    replay = reconcile_backend_effect(
        store, intent, attempt["attempt_id"], request.effect_key, "applied",
        observed_backend_ref="issue-1", observed_backend_revision="etag-1")
    assert replay["duplicate"] is True
    with pytest.raises(OutcomeConflictError):
        reconcile_backend_effect(
            store, intent, other_attempt["attempt_id"], request.effect_key,
            "applied", observed_backend_ref="issue-1",
            observed_backend_revision="etag-1")
    with pytest.raises(OutcomeConflictError):
        reconcile_backend_effect(
            store, intent, attempt["attempt_id"], request.effect_key, "failed",
            note="opposite terminal claim")
