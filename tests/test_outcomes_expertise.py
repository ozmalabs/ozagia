from __future__ import annotations

import hashlib
from pathlib import Path
from threading import Event, Thread

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.expertise import (
    activate_expertise,
    check_expertise_readiness,
    define_expertise,
    project_expertise,
    revoke_expertise,
    worker_context,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.worker import WorkerResult, run_once


def _setup(root: Path):
    store = OutcomeStore(root)
    submitted = store.submit_intent(
        "Complete a scoped workflow", intent_id="intent-expertise",
        project_ref="project-alpha")
    intent = submitted["intent_id"]
    work = store.add_work(intent, "Use the scoped expertise",
                          work_id="work-alpha")
    define_expertise(
        store, intent, "python-review", 1,
        "Check the changed code and its callers before suggesting edits.",
        scope_ref="project-alpha", provenance_refs=["evidence:review-guide"],
        applicability={"languages": ["python"]})
    return store, intent, work["work_id"]


def test_attempt_pins_active_version_and_replays_after_reopen(tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")

    result = store.start_attempt(
        intent, work_id, attempt_id="attempt-expertise",
        expertise_ids=["python-review"])
    assert result["expertise_pins"] == [{
        "expertise_id": "python-review", "version": 1,
        "scope_ref": "project-alpha",
        "content_sha256": result["expertise_pins"][0]["content_sha256"],
        "definition_ref": result["expertise_pins"][0]["definition_ref"],
        "activation_ref": result["expertise_pins"][0]["activation_ref"],
    }]

    reopened = OutcomeStore(tmp_path)
    attempt = reopened.materialize().attempts["attempt-expertise"]
    assert attempt.expertise_pins == result["expertise_pins"]
    assert project_expertise(reopened, intent)[0]["active"] is True


def test_multiline_expertise_content_is_preserved_and_digest_pinned(
        tmp_path: Path) -> None:
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent(
        "Resume the reviewed task", intent_id="multiline-expertise")["intent_id"]
    work = store.add_work(intent, "Continue the task", work_id="resume-work")
    content = "Step one: read the card.\nStep two: carry the saved assumptions.\n"
    definition = define_expertise(
        store, intent, "resume-flow", 1, content,
        scope_ref=intent, provenance_refs=["review:procedure"])
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    assert project_expertise(store, intent)[0]["content"] == content
    assert project_expertise(store, intent)[0]["content_sha256"] == digest
    activate_expertise(store, intent, "resume-flow", 1, scope_ref=intent)
    started = store.start_attempt(intent, work["work_id"],
                                  expertise_ids=["resume-flow"])
    assert started["expertise_pins"][0]["content_sha256"] == digest
    reopened = OutcomeStore(tmp_path)
    replayed = project_expertise(reopened, intent)[0]
    assert replayed["content"] == content
    assert replayed["content_sha256"] == digest
    assert definition["duplicate"] is False


@pytest.mark.parametrize("content", [
    "procedure\x00hidden",
    "procedure\rline",
    "procedure\x7fhidden",
])
def test_multiline_expertise_rejects_non_lf_control_characters(
        tmp_path: Path, content: str) -> None:
    store = OutcomeStore(tmp_path)
    intent = store.submit_intent(
        "Resume the reviewed task", intent_id="invalid-multiline-expertise")[
            "intent_id"]
    with pytest.raises(OutcomeValidationError, match="control character"):
        define_expertise(store, intent, "resume-flow", 1, content,
                         scope_ref=intent)


def test_expertise_dependencies_are_reported_and_pinned_transitively(
        tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    define_expertise(
        store, intent, "review-flow", 1,
        "Apply the review procedure.", scope_ref="project-alpha",
        provenance_refs=["source:review-flow"],
        applicability={"requires_expertise": ["python-review"]})
    activate_expertise(store, intent, "review-flow", 1,
                       scope_ref="project-alpha")

    incomplete = check_expertise_readiness(
        store, intent, work_id, ["review-flow"])
    assert incomplete["ready"] is False
    assert incomplete["gaps"] == [{
        "code": "inactive", "expertise_id": "python-review",
        "required_by": "review-flow", "version": 1,
    }]
    with pytest.raises(OutcomeStaleError, match="python-review.*not active"):
        store.start_attempt(intent, work_id, expertise_ids=["review-flow"])
    assert store.materialize().attempts == {}

    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    complete = check_expertise_readiness(
        store, intent, work_id, ["review-flow"])
    assert complete["ready"] is True
    assert {pin["expertise_id"] for pin in complete["resolved_pins"]} == {
        "review-flow", "python-review"}
    attempt = store.start_attempt(
        intent, work_id, expertise_ids=["review-flow"])
    assert {pin["expertise_id"] for pin in attempt["expertise_pins"]} == {
        "review-flow", "python-review"}
    context = worker_context(store, intent, attempt["attempt_id"])
    assert {item["expertise_id"] for item in context["expertise"]} == {
        "review-flow", "python-review"}
    reopened = OutcomeStore(tmp_path)
    assert reopened.materialize().attempts[attempt["attempt_id"]].expertise_pins == (
        attempt["expertise_pins"])


def test_expertise_gap_report_finds_cycle_and_start_fails_closed(
        tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    for expertise_id, required in (
            ("cycle-a", "cycle-b"), ("cycle-b", "cycle-a")):
        define_expertise(
            store, intent, expertise_id, 1, f"Apply {expertise_id}.",
            scope_ref="project-alpha", provenance_refs=[f"source:{expertise_id}"],
            applicability={"requires_expertise": [required]})
        activate_expertise(store, intent, expertise_id, 1,
                           scope_ref="project-alpha")

    result = check_expertise_readiness(store, intent, work_id, ["cycle-a"])
    assert result["ready"] is False
    assert result["gaps"][0]["code"] == "dependency_cycle"
    with pytest.raises(OutcomeValidationError, match="dependency cycle"):
        store.start_attempt(intent, work_id, expertise_ids=["cycle-a"])
    assert store.materialize().attempts == {}


@pytest.mark.parametrize(
    ("dependency_scope", "expected_code"),
    [(None, "not_defined"), ("project-beta", "out_of_scope")],
)
def test_expertise_gap_report_identifies_unavailable_dependencies(
        tmp_path: Path, dependency_scope: str | None,
        expected_code: str) -> None:
    store, intent, work_id = _setup(tmp_path)
    if dependency_scope is not None:
        store.add_work(intent, "Related project work", work_id="work-beta",
                       project_ref=dependency_scope)
        define_expertise(
            store, intent, "external-review", 1, "Review the other project.",
            scope_ref=dependency_scope,
            provenance_refs=["source:external-review"])
        activate_expertise(store, intent, "external-review", 1,
                           scope_ref=dependency_scope)
    define_expertise(
        store, intent, "composed-review", 1, "Compose review steps.",
        scope_ref="project-alpha", provenance_refs=["source:composed-review"],
        applicability={"requires_expertise": ["external-review"]})
    activate_expertise(store, intent, "composed-review", 1,
                       scope_ref="project-alpha")

    report = check_expertise_readiness(
        store, intent, work_id, ["composed-review"])

    assert report["ready"] is False
    assert [gap["code"] for gap in report["gaps"]] == [expected_code]
    assert report["gaps"][0]["expertise_id"] == "external-review"
    with pytest.raises((OutcomeNotFoundError, OutcomeStaleError,
                        OutcomeValidationError)):
        store.start_attempt(intent, work_id,
                            expertise_ids=["composed-review"])
    assert store.materialize().attempts == {}


def test_activation_required_and_scope_must_match_work(tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    with pytest.raises(OutcomeStaleError, match="not active"):
        store.start_attempt(intent, work_id, expertise_ids=["python-review"])

    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    other_work = store.add_work(intent, "Other project", work_id="work-beta",
                                project_ref="project-beta")
    with pytest.raises(OutcomeStaleError, match="scope"):
        store.start_attempt(intent, other_work["work_id"],
                            expertise_ids=["python-review"])


def test_revision_change_stales_activation_until_reactivated(tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    store.revise_intent(intent, "Complete the workflow with a tighter review",
                        expected_revision=1)
    new_work = store.add_work(intent, "Review under revised criteria",
                              work_id="work-revised")
    with pytest.raises(OutcomeStaleError, match="not active"):
        store.start_attempt(intent, new_work["work_id"],
                            expertise_ids=["python-review"])

    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    started = store.start_attempt(intent, new_work["work_id"],
                                  expertise_ids=["python-review"])
    assert started["expertise_pins"][0]["version"] == 1


def test_revoke_stops_future_pins_and_preserves_historical_pin(tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    first = store.start_attempt(intent, work_id, attempt_id="attempt-first",
                                expertise_ids=["python-review"])
    store.finish_attempt(intent, first["attempt_id"], "succeeded")
    revoke_expertise(store, intent, "python-review", 1,
                     scope_ref="project-alpha")
    second_work = store.add_work(intent, "Run after revocation",
                                 work_id="work-after-revocation")

    with pytest.raises(OutcomeStaleError, match="not active"):
        store.start_attempt(intent, second_work["work_id"],
                            expertise_ids=["python-review"])
    reopened = OutcomeStore(tmp_path)
    assert reopened.materialize().attempts["attempt-first"].expertise_pins == first["expertise_pins"]
    assert project_expertise(reopened, intent)[0]["active"] is False


def test_expertise_versions_are_immutable_and_sequential(tmp_path: Path) -> None:
    store, intent, _work = _setup(tmp_path)
    with pytest.raises(OutcomeConflictError, match="different content"):
        define_expertise(store, intent, "python-review", 1, "Changed text",
                         scope_ref="project-alpha")
    with pytest.raises(OutcomeStaleError, match="in sequence"):
        define_expertise(store, intent, "python-review", 3, "Skipped version",
                         scope_ref="project-alpha")


def test_same_expertise_id_is_scoped_to_each_intent_in_one_journal(
        tmp_path: Path) -> None:
    store = OutcomeStore(tmp_path)
    work_by_intent: dict[str, str] = {}
    content_by_intent = {
        "intent-alpha": "Resume alpha from its current journal summary.",
        "intent-beta": "Resume beta from its current journal summary.",
    }
    for intent_id, content in content_by_intent.items():
        store.submit_intent("Complete one bounded task", intent_id=intent_id)
        work = store.add_work(intent_id, "Continue the bounded task",
                              work_id=f"work-{intent_id}")
        work_by_intent[intent_id] = work["work_id"]
        defined = define_expertise(
            store, intent_id, "resume-work", 1, content,
            scope_ref=intent_id,
            provenance_refs=[f"source:{intent_id}"],
            applicability={"requires_expertise": []})
        assert defined["duplicate"] is False

    # Exact retries of historical definitions return their existing records;
    # a same-name definition on another intent receives its own journal key.
    for intent_id, content in content_by_intent.items():
        duplicate = define_expertise(
            store, intent_id, "resume-work", 1, content,
            scope_ref=intent_id,
            provenance_refs=[f"source:{intent_id}"],
            applicability={"requires_expertise": []})
        assert duplicate["duplicate"] is True

        activated = activate_expertise(
            store, intent_id, "resume-work", 1, scope_ref=intent_id)
        assert activated["duplicate"] is False
        retried = activate_expertise(
            store, intent_id, "resume-work", 1, scope_ref=intent_id)
        assert retried["duplicate"] is True
        assert retried["event_ref"] == activated["event_ref"]

        attempt = store.start_attempt(
            intent_id, work_by_intent[intent_id],
            attempt_id=f"attempt-{intent_id}", expertise_ids=["resume-work"])
        assert attempt["expertise_pins"][0]["content_sha256"] == (
            project_expertise(store, intent_id)[0]["content_sha256"])
        context = worker_context(store, intent_id, attempt["attempt_id"])
        assert context["expertise"][0]["content"] == content

    reopened = OutcomeStore(tmp_path)
    for intent_id in content_by_intent:
        assert project_expertise(reopened, intent_id)[0]["active"] is True
        assert worker_context(
            reopened, intent_id, f"attempt-{intent_id}")["expertise"][0][
                "content"] == content_by_intent[intent_id]


def test_legacy_expertise_idempotency_records_remain_retryable(
        tmp_path: Path) -> None:
    store = OutcomeStore(tmp_path)
    submitted = store.submit_intent(
        "Resume one task from its journal", intent_id="intent-legacy-expertise")
    intent = submitted["intent_id"]
    content = "Read the current summary before resuming."
    applicability = {"requires_expertise": []}
    definition = store.append_event(
        intent, "expertise.defined", {
            "schema": "ozagia.outcomes.expertise.v1",
            "revision_hash": submitted["revision_hash"],
            "expertise_id": "resume-work",
            "version": 1,
            "scope_ref": intent,
            "content": content,
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "provenance_refs": ["source:legacy"],
            "applicability": applicability,
        },
        expected_revision_hash=submitted["revision_hash"],
        idempotency_key="expertise:resume-work:v1:defined",
    )
    cursor = store.materialize().cursor

    retried = define_expertise(
        store, intent, "resume-work", 1, content, scope_ref=intent,
        provenance_refs=["source:legacy"], applicability=applicability)
    assert retried["duplicate"] is True
    assert retried["event_ref"] == definition["event_ref"]
    assert store.materialize().cursor == cursor

    activation = store.append_event(
        intent, "expertise.activated", {
            "schema": "ozagia.outcomes.expertise_action.v1",
            "expertise_id": "resume-work",
            "version": 1,
            "scope_ref": intent,
            "revision_hash": submitted["revision_hash"],
            "definition_ref": definition["event_ref"],
            "reason": "operator_action",
        },
        expected_revision_hash=submitted["revision_hash"],
        idempotency_key=(
            f"expertise:resume-work:v1:activate:{submitted['revision_hash']}"),
    )
    cursor = store.materialize().cursor
    retried_activation = activate_expertise(
        store, intent, "resume-work", 1, scope_ref=intent)
    assert retried_activation["duplicate"] is True
    assert retried_activation["event_ref"] == activation["event_ref"]
    assert store.materialize().cursor == cursor


def test_revocation_is_scoped_to_one_intent_in_a_shared_journal(
        tmp_path: Path) -> None:
    store = OutcomeStore(tmp_path)
    work_by_intent: dict[str, str] = {}
    for intent_id in ("intent-before", "intent-after"):
        store.submit_intent("Resume one task", intent_id=intent_id)
        work = store.add_work(intent_id, "Continue after interruption",
                              work_id=f"work-{intent_id}")
        work_by_intent[intent_id] = work["work_id"]
        define_expertise(
            store, intent_id, "resume-work", 1,
            f"Use the current summary for {intent_id}.",
            scope_ref=intent_id, provenance_refs=[f"source:{intent_id}"])
        activate_expertise(store, intent_id, "resume-work", 1,
                           scope_ref=intent_id)

    revoke_expertise(store, "intent-before", "resume-work", 1,
                     scope_ref="intent-before")
    assert project_expertise(store, "intent-before")[0]["active"] is False
    assert project_expertise(store, "intent-after")[0]["active"] is True
    with pytest.raises(OutcomeStaleError, match="not active"):
        store.start_attempt(
            "intent-before", work_by_intent["intent-before"],
            attempt_id="attempt-before", expertise_ids=["resume-work"])

    started = store.start_attempt(
        "intent-after", work_by_intent["intent-after"],
        attempt_id="attempt-after", expertise_ids=["resume-work"])
    assert started["expertise_pins"][0]["content_sha256"] == (
        project_expertise(store, "intent-after")[0]["content_sha256"])
    reopened = OutcomeStore(tmp_path)
    assert project_expertise(reopened, "intent-before")[0]["active"] is False
    assert project_expertise(reopened, "intent-after")[0]["active"] is True
    assert worker_context(reopened, "intent-after", "attempt-after")[
        "expertise"][0]["content"] == (
            "Use the current summary for intent-after.")


def test_run_once_delivers_exact_pinned_expertise_to_local_worker(tmp_path: Path) -> None:
    store, intent, _work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    seen = {}

    def execute(attempt):
        seen.update(attempt)
        return WorkerResult("succeeded")

    result = run_once(store, intent, worker_ref="worker:offline",
                      executor=execute, expertise_ids=["python-review"])
    assert result is not None
    context = seen["worker_context"]
    assert context["attempt_id"] == result["attempt"]["attempt_id"]
    assert context["expertise"] == [{
        **result["attempt"]["expertise_pins"][0],
        "content": "Check the changed code and its callers before suggesting edits.",
        "provenance_refs": ["evidence:review-guide"],
        "applicability": {"languages": ["python"]},
    }]


def test_worker_context_refuses_revoked_attempt_but_keeps_pin(
        tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    started = store.start_attempt(intent, work_id, expertise_ids=["python-review"])
    revoke_expertise(store, intent, "python-review", 1,
                     scope_ref="project-alpha")

    with pytest.raises(OutcomeStaleError, match="not running"):
        worker_context(store, intent, started["attempt_id"])
    stopped = store.materialize().attempts[started["attempt_id"]]
    assert stopped.state == "terminal"
    assert stopped.outcome == "cancelled"
    assert store.materialize().attempts[started["attempt_id"]].expertise_pins == (
        started["expertise_pins"])


def test_revocation_cancels_pinned_attempt_and_preserves_unrelated_work(
        tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    affected = store.start_attempt(
        intent, work_id, attempt_id="attempt-pinned",
        expertise_ids=["python-review"])
    unrelated_work = store.add_work(
        intent, "Continue unrelated work", work_id="work-unrelated")
    unrelated = store.start_attempt(intent, unrelated_work["work_id"])

    revoked = revoke_expertise(
        store, intent, "python-review", 1, scope_ref="project-alpha")
    state = OutcomeStore(tmp_path).materialize()

    assert revoked["record"]["payload"]["data"]["affected_attempt_ids"] == [
        affected["attempt_id"]]
    assert state.attempts[affected["attempt_id"]].state == "terminal"
    assert state.attempts[affected["attempt_id"]].outcome == "cancelled"
    assert state.work[work_id].state == "cancelled"
    assert state.attempts[unrelated["attempt_id"]].state == "running"
    assert state.work[unrelated_work["work_id"]].state == "running"


def test_revocation_refuses_an_affected_attempt_with_unresolved_effect(
        tmp_path: Path) -> None:
    store, intent, work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    attempt = store.start_attempt(
        intent, work_id, expertise_ids=["python-review"])
    store.record_effect(
        intent, attempt["attempt_id"], "expertise-effect",
        state_name="intended", target="change.py", expected_base="a" * 64)
    before = store.materialize().cursor

    with pytest.raises(OutcomeTransitionError, match="unresolved effect"):
        revoke_expertise(store, intent, "python-review", 1,
                         scope_ref="project-alpha")

    state = OutcomeStore(tmp_path).materialize()
    assert state.cursor == before
    assert state.attempts[attempt["attempt_id"]].state == "running"
    assert project_expertise(store, intent)[0]["active"] is True


def test_revocation_signals_cooperative_worker_and_wins_attempt_race(
        tmp_path: Path) -> None:
    store, intent, _work_id = _setup(tmp_path)
    activate_expertise(store, intent, "python-review", 1,
                       scope_ref="project-alpha")
    entered = Event()
    result: dict[str, object] = {}

    def execute(attempt):
        entered.set()
        cancel_event = attempt["cancel_event"]
        assert cancel_event.wait(timeout=5)
        return WorkerResult("succeeded")

    thread = Thread(target=lambda: result.update(run_once(
        store, intent, worker_ref="worker-cooperative", executor=execute,
        expertise_ids=["python-review"])))
    thread.start()
    assert entered.wait(timeout=5)
    revoke_expertise(store, intent, "python-review", 1,
                     scope_ref="project-alpha")
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert result["finished"]["outcome"] == "cancelled"
    assert result["interrupted"] is True
    attempt = store.materialize().attempts[result["attempt"]["attempt_id"]]
    assert attempt.outcome == "cancelled"
    assert attempt.detail == "expertise version revoked"
