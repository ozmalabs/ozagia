"""Attention inbox: conditions from journals, snoozes and presentations per principal.

The acceptance cases follow the Ozma attention model: a condition clears only
through the workflow, a recurrence is a new occurrence, snoozing defers
presentation without resolving anything, and nothing records "seen".
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ozagia.core import attention as A
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.project_workspace import ProjectRegistration

NOW = 1_800_000_000_000


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})


def _project(tmp_path: Path, name: str = "proj") -> tuple[ProjectRegistration, OutcomeStore]:
    root = tmp_path / name
    root.mkdir()
    return ProjectRegistration(name, name.title(), root), OutcomeStore(root, actor="tester")


def _linked_goal(store: OutcomeStore, project_id: str, intent_id: str = "goal") -> str:
    store.submit_intent("Ship it", intent_id=intent_id, idempotency_key=f"s-{intent_id}")
    store.link_project(intent_id, project_id, primary=True, idempotency_key=f"l-{intent_id}")
    return intent_id


def _fail(store: OutcomeStore, intent_id: str, work_id: str, attempt_id: str) -> None:
    store.start_attempt(intent_id, work_id, attempt_id=attempt_id,
                        idempotency_key=f"start-{attempt_id}")
    store.finish_attempt(intent_id, attempt_id, "failed", detail="tests broke",
                         idempotency_key=f"finish-{attempt_id}")


def _ids(result):
    return [member["occurrence"] for item in result["items"] for member in item["members"]]


def test_failed_work_needs_attention_and_recurrence_is_a_new_occurrence(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    store.add_work(intent, "Build", work_id="w1", idempotency_key="w1")
    assert A.inbox([project], None, NOW)["items"] == []

    _fail(store, intent, "w1", "a1")
    first = A.inbox([project], None, NOW)
    [item] = first["items"]
    assert item["kind"] == "failed" and item["rank"] == A.RANK_ACTION and not item["urgent"]
    assert item["title"] == "Ship it" and item["project_id"] == "proj"
    assert item["members"][0]["label"] == "Failed: Build"
    first_id = _ids(first)

    # The condition clears only through the workflow: revising the goal
    # makes the failed work historical. New current work that fails again is
    # a new occurrence, and the earlier one stays distinguishable.
    store.revise_intent(intent, "Ship it again", expected_revision=1, idempotency_key="rev")
    store.add_work(intent, "Build", work_id="w2", idempotency_key="w2")
    assert A.inbox([project], None, NOW)["items"] == []
    _fail(store, intent, "w2", "a2")
    second_id = _ids(A.inbox([project], None, NOW))
    assert len(second_id) == 1 and second_id != first_id


def test_unlinked_goals_are_not_attributed_to_the_project(tmp_path):
    project, store = _project(tmp_path)
    store.submit_intent("Loose", intent_id="loose", idempotency_key="loose")
    store.add_work("loose", "Build", work_id="w1", idempotency_key="w1")
    _fail(store, "loose", "w1", "a1")
    assert A.inbox([project], None, NOW)["items"] == []


def test_stale_work_after_a_revision(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    store.add_work(intent, "Old plan", work_id="w1", idempotency_key="w1")
    store.revise_intent(intent, "Ship it better", expected_revision=1, idempotency_key="rev")
    [item] = A.inbox([project], None, NOW)["items"]
    assert item["kind"] == "stale" and item["rank"] == A.RANK_STALE
    assert "out of date" in item["members"][0]["label"]
    # Planning current work clears it.
    store.add_work(intent, "New plan", work_id="w2", idempotency_key="w2")
    assert A.inbox([project], None, NOW)["items"] == []


def test_ranking_puts_decisions_first_then_action_then_stale():
    project = ProjectRegistration("p", "P", Path("/nonexistent"))
    occurrences = [
        A.Occurrence("stale:i1:x", "stale", A.RANK_STALE, "p", "i1", "Stale", 1),
        A.Occurrence("failed:i2:w:a", "failed", A.RANK_ACTION, "p", "i2", "Failed", 2),
        A.Occurrence("decision:i3:r", "decision", A.RANK_DECISION, "p", "i3", "Decide", 3),
    ]
    derived = {"occurrences": occurrences, "titles": {}, "running": [], "sources": [],
               "unlinked_decisions": 0}
    original = A.derive
    try:
        A.derive = lambda projects, now_ms=None, **_: derived
        result = A.inbox([project], None, NOW)
    finally:
        A.derive = original
    assert [item["kind"] for item in result["items"]] == ["decision", "failed", "stale"]
    assert result["items"][0]["urgent"] is True
    assert result["count"] == 3


def test_pending_decision_rows_become_urgent_occurrences(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    state = store.read_snapshot()
    row = {"intent_id": intent, "pending_decision": {"gate_id": "release", "record_id": "or-9"}}
    [occurrence] = A._intent_conditions(project, row, state)
    assert occurrence.kind == "decision" and occurrence.rank == A.RANK_DECISION
    assert occurrence.occurrence_id == f"decision:{intent}:or-9"
    assert "release" in occurrence.label


def test_grouping_keeps_members_and_snoozing_one_does_not_hide_the_rest(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    for work in ("w1", "w2"):
        store.add_work(intent, f"Build {work}", work_id=work, idempotency_key=work)
        _fail(store, intent, work, f"a-{work}")
    log = A.AttentionLog(tmp_path / "owner-state", "local-operator")
    [item] = A.inbox([project], log, NOW)["items"]
    assert len(item["members"]) == 2
    first = item["members"][0]["occurrence"]

    log.snooze([first], NOW + 3_600_000, NOW)
    result = A.inbox([project], log, NOW)
    assert [m["occurrence"] for m in result["items"][0]["members"]] != [first]
    assert result["snoozed"][0]["members"][0]["occurrence"] == first
    assert result["count"] == 1
    # The condition is untouched: the journal still records the failure.
    assert store.read_snapshot().attempts["a-w1"].outcome == "failed"

    # A snooze expires on its own, and unsnoozing presents it again now.
    assert A.inbox([project], log, NOW + 3_600_001)["count"] == 2
    log.snooze([first], None, NOW)
    assert A.inbox([project], log, NOW)["count"] == 2


def test_presentations_are_recorded_without_any_seen_claim(tmp_path):
    log = A.AttentionLog(tmp_path / "owner-state", "local-operator")
    original = log.presented("failed:goal:w1:a1", "notification", NOW)
    replay = log.presented("failed:goal:w1:a1", "notification", NOW + 5, replay_of=original)
    state = log.state(NOW)
    assert [p["presentation"] for p in state["presented"]["failed:goal:w1:a1"]] == [original, replay]
    assert state["presented"]["failed:goal:w1:a1"][1]["replay_of"] == original
    text = log.path.read_text()
    assert "seen" not in text and "read" not in text
    assert oct(log.path.stat().st_mode & 0o777) == "0o600"
    events = [json.loads(line) for line in text.splitlines()]
    assert {event["type"] for event in events} == {"presented"}


@pytest.mark.parametrize("call", [
    lambda log: log.snooze(["bad id with spaces"], NOW + 1, NOW),
    lambda log: log.snooze([], NOW + 1, NOW),
    lambda log: log.snooze(["failed:x"], NOW - 1, NOW),
    lambda log: log.snooze(["failed:x"], NOW + A.MAX_SNOOZE_MS + 1, NOW),
    lambda log: log.presented("failed:x", "toast", NOW),
    lambda log: log.presented("failed:x", "notification", NOW, replay_of="nope"),
])
def test_invalid_requests_are_refused(tmp_path, call):
    log = A.AttentionLog(tmp_path / "owner-state", "local-operator")
    with pytest.raises(A.AttentionError):
        call(log)
    assert not log.path.exists()


def test_a_torn_log_line_is_ignored(tmp_path):
    log = A.AttentionLog(tmp_path / "owner-state", "local-operator")
    log.snooze(["failed:x"], NOW + 10, NOW)
    with open(log.path, "a") as handle:
        handle.write('{"schema": "ozagia.attention.log.v1", "type": "sno')
    assert log.state(NOW)["snoozed"] == {"failed:x": NOW + 10}


def test_sources_report_only_problems_that_affect_the_answer(tmp_path):
    project, store = _project(tmp_path)
    _linked_goal(store, project.project_id)
    absent = ProjectRegistration("empty", "Empty", tmp_path)
    broken_root = tmp_path / "broken"
    (broken_root / ".ozagia" / "outcomes").mkdir(parents=True)
    (broken_root / ".ozagia" / "outcomes" / "journal.jsonl").write_text("not json\n")
    broken = ProjectRegistration("broken", "Broken", broken_root)
    sources = {s["project_id"]: s for s in A.inbox([project, absent, broken], None, NOW)["sources"]}
    assert sources["proj"]["affects_answer"] is False
    assert sources["empty"] == {"project_id": "empty", "name": "Empty", "state": "absent",
                                "affects_answer": False}
    assert sources["broken"]["state"] == "unavailable" and sources["broken"]["affects_answer"]


def test_running_attempts_are_listed_separately(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    store.add_work(intent, "Build", work_id="w1", idempotency_key="w1")
    store.start_attempt(intent, "w1", attempt_id="a1", worker_ref="worker-1", idempotency_key="go")
    result = A.inbox([project], None, NOW)
    assert result["items"] == []
    assert result["running"][0]["title"] == "Build"
    assert result["running"][0]["worker_ref"] == "worker-1"


# --------------------------------------------------------------------------- #
# aware entries: gates the policy approved automatically
# --------------------------------------------------------------------------- #
def _aware(result):
    return [item for item in result["items"] + result["snoozed"] if item["kind"] == "aware"]


def _automatically_approved(tmp_path):
    from auto_gate_fixtures import linked_goal, owner, registration, repo, set_policy, validated_gate
    from ozagia.core import auto_gates

    root = repo(tmp_path)
    store = linked_goal(root, "goal-auto")
    validated_gate(root, store, "goal-auto", "gate-auto")
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    [row] = auto_gates.evaluate([registration(root)], home)
    assert row["decided"]
    return registration(root), row


def test_a_policy_approval_shows_as_an_aware_entry_that_is_not_urgent(tmp_path):
    import time

    project, _ = _automatically_approved(tmp_path)
    now = int(time.time() * 1000)
    # The approved gate also raises the existing "finalize" blocker; the aware entry is separate.
    [item] = _aware(A.inbox([project], None, now))
    assert item["kind"] == "aware" and item["rank"] == A.RANK_AWARE
    assert item["urgent"] is False and item["intent_id"] == "goal-auto"
    assert item["title"] == "Ship it" and item["project_id"] == "proj"
    assert item["members"][0]["label"] == "Approved automatically by policy proj.v1"
    assert A.inbox([project], None, now)["coverage"]["derived"][-1] == "aware"


def test_aware_entries_rank_after_stale_work(tmp_path):
    project = ProjectRegistration("p", "P", Path("/nonexistent"))
    occurrences = [
        A.Occurrence("aware:i1:r1", "aware", A.RANK_AWARE, "p", "i1", "Approved", 1),
        A.Occurrence("stale:i2:x", "stale", A.RANK_STALE, "p", "i2", "Stale", 2),
        A.Occurrence("decision:i3:r", "decision", A.RANK_DECISION, "p", "i3", "Decide", 3),
    ]
    derived = {"occurrences": occurrences, "titles": {}, "running": [], "sources": [],
               "unlinked_decisions": 0}
    original = A.derive
    try:
        A.derive = lambda projects, now_ms=None, **_: derived
        result = A.inbox([project], None, NOW)
    finally:
        A.derive = original
    assert [item["kind"] for item in result["items"]] == ["decision", "stale", "aware"]
    assert result["items"][2]["urgent"] is False and A.RANK_AWARE > A.RANK_STALE


def test_a_policy_approval_older_than_a_week_is_no_longer_shown(tmp_path):
    import time

    project, _ = _automatically_approved(tmp_path)
    later = int(time.time() * 1000) + A.AWARE_WINDOW_MS + 60_000
    assert _aware(A.inbox([project], None, later)) == []


def test_a_person_approval_is_never_an_aware_entry(tmp_path):
    project, store = _project(tmp_path)
    intent = _linked_goal(store, project.project_id)
    store.record_gate(intent, "gate-human", required=False, revision_hash=store.read_snapshot().intent(intent).revision_hash,
                      detail="by hand", actor="tester", idempotency_key="g-human")
    store.record_decision(intent, "gate-human", "approved", detail="reviewed", actor="oidc:alice@issuer",
                          idempotency_key="d-human")
    import time

    assert A.inbox([project], None, int(time.time() * 1000))["items"] == []


def test_an_aware_entry_can_be_snoozed_per_principal(tmp_path):
    import time

    project, _ = _automatically_approved(tmp_path)
    now = int(time.time() * 1000)
    [item] = _aware(A.inbox([project], None, now))
    occurrence = item["members"][0]["occurrence"]
    log = A.AttentionLog(tmp_path / "owner-state", "oidc-alice")
    log.snooze([occurrence], now + 3_600_000, now)
    result = A.inbox([project], log, now)
    assert [row for row in result["items"] if row["kind"] == "aware"] == []
    assert [row["kind"] for row in result["snoozed"]] == ["aware"]
