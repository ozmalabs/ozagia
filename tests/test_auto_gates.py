"""Automatic gates: the policy approves a pending gate when automatic-v1 holds, and never rejects."""
from __future__ import annotations

import pytest

from auto_gate_fixtures import (
    CHANGED,
    PROJECT,
    audit_lines,
    decisions,
    linked_goal,
    owner,
    registration,
    repo,
    set_policy,
    validated_gate,
)
from ozagia import access_cli
from ozagia.core import auto_gates
from ozagia.core import gate_policy as gp
from ozagia.core.outcomes import OutcomeStore, create_gate
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.gates import decide_gate
from ozagia.core.project_registry import add_project


@pytest.fixture(autouse=True)
def fresh_caches(monkeypatch):
    gp._CACHE.clear()
    monkeypatch.setattr(store_module, "_read_cache", {})
    yield
    gp._CACHE.clear()


def _automatic_gate(tmp_path, gate_id="gate-release"):
    """A project whose policy says automatic, with one validated, pending gate."""
    root = repo(tmp_path)
    store = linked_goal(root, f"goal-{gate_id}")
    gate = validated_gate(root, store, f"goal-{gate_id}", gate_id)
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    return root, home, f"goal-{gate_id}", gate_id, gate


def _row(rows, gate_id):
    [row] = [item for item in rows if item["gate_id"] == gate_id]
    return row


def test_all_conditions_met_approves_the_gate_as_the_policy(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    [row] = auto_gates.evaluate([registration(root)], home)
    assert row["eligible"] and row["decided"] and row["unmet"] == [] and row["error"] is None
    assert row["policy_version"] == "proj.v1" and row["decision_ref"]

    [decision] = decisions(root)
    assert decision.actor == "policy:proj@proj.v1"
    assert decision.payload["decision"] == "approved" and decision.payload["gate_id"] == gate_id
    assert "Approved automatically by gate policy proj.v1 (automatic-v1" in decision.payload["detail"]
    assert "validation current and passed for" in decision.payload["detail"]

    [entry] = audit_lines(home)
    assert entry["route"] == "policy:auto-decide" and entry["status"] == 201
    assert entry["assurance_level"] == "automatic" and entry["assurance_policy_version"] == "proj.v1"
    assert entry["record_id"] == row["decision_ref"] and entry["project_id"] == PROJECT
    binding = gp.decision_binding(decision.payload["revision_hash"], decision.payload, PROJECT, intent,
                                  gate_id, "approved", "proj.v1")
    assert entry["binding_digest"] == gp.digest(binding)


def test_a_second_run_and_a_repeated_key_record_one_decision(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    auto_gates.evaluate([registration(root)], home)
    assert auto_gates.evaluate([registration(root)], home) == []   # the gate is decided now
    assert len(decisions(root)) == 1

    key = auto_gates.idempotency_key(PROJECT, intent, gate_id, decisions(root)[0].payload["revision_hash"],
                                     "proj.v1")
    assert key == auto_gates.idempotency_key(PROJECT, intent, gate_id,
                                             decisions(root)[0].payload["revision_hash"], "proj.v1")
    assert key != auto_gates.idempotency_key(PROJECT, intent, gate_id,
                                             decisions(root)[0].payload["revision_hash"], "proj.v2")
    store = OutcomeStore(root)
    revision = store.materialize().intent(intent).revision_hash
    again = decide_gate(store, intent, gate_id, "approved", revision_hash=revision,
                        actor="policy:proj@proj.v1", idempotency_key=key)
    assert again["duplicate"] is True and len(decisions(root)) == 1


def test_a_gate_not_required_is_left_pending_with_its_reason(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-optional")
    create_gate(store, "goal-optional", "gate-optional", required=False, actor="tester",
                idempotency_key="g-optional")
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    row = _row(auto_gates.evaluate([registration(root)], home), "gate-optional")
    assert row["eligible"] is False and "the gate is not required" in row["unmet"]
    assert row["decided"] is False and decisions(root) == []


def test_a_goal_that_is_no_longer_active_is_left_pending(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    OutcomeStore(root, actor="tester").transition_intent(
        intent, "cancelled", reason="stopped", idempotency_key="stop", actor="tester")
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["unmet"] == ["the goal is cancelled"] and row["decided"] is False
    assert decisions(root) == []


def test_a_goal_not_linked_to_the_project_is_not_considered(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-unlinked")
    validated_gate(root, store, "goal-unlinked", "gate-unlinked")
    link_id = store.materialize().project_links_for("goal-unlinked")[0].payload["link_id"]
    store.unlink_project("goal-unlinked", link_id, idempotency_key="unlink", actor="tester")
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    assert auto_gates.evaluate([registration(root)], home) == []
    assert decisions(root) == []


def test_a_gate_without_evidence_references_never_qualifies(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-bare")
    revision = store.materialize().intent("goal-bare").revision_hash
    store.record_gate("goal-bare", "gate-bare", required=True, revision_hash=revision,
                      action_digest="a" * 64, target="app/bare.py", expected_base="b" * 64,
                      policy_version="stage1-policy.v1", evidence_refs=[], actor="tester",
                      idempotency_key="g-bare")
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    row = _row(auto_gates.evaluate([registration(root)], home), "gate-bare")
    assert row["eligible"] is False and row["decided"] is False
    assert any("names no validation evidence" in item for item in row["unmet"])
    assert decisions(root) == []


def test_evidence_that_is_no_longer_current_leaves_the_gate_pending(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    (root / "app" / f"{gate_id}.py").write_text(CHANGED + "# edited after validation\n", encoding="utf-8")
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["eligible"] is False and row["decided"] is False
    assert any(item.startswith("validation evidence is not current and passed") for item in row["unmet"])
    assert decisions(root) == []


def test_unresolved_effects_leave_the_gate_pending(tmp_path, monkeypatch):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    monkeypatch.setattr(auto_gates, "_unresolved_effects", lambda state, intent_id: [object()])
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["unmet"] == ["1 effect(s) on this goal need reconciliation"] and row["decided"] is False
    assert decisions(root) == []


def test_a_policy_that_does_not_say_automatic_leaves_the_gate_pending(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-confirm")
    validated_gate(root, store, "goal-confirm", "gate-confirm")
    home = owner(tmp_path)
    row = _row(auto_gates.evaluate([registration(root)], home), "gate-confirm")
    assert row["unmet"] == ["the gate policy asks for confirm, not automatic"]
    assert decisions(root) == []


def test_a_gate_override_can_keep_one_gate_for_a_person(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    set_policy(home, decision="automatic", gates={gate_id: "confirm"})
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["unmet"] == ["the gate policy asks for confirm, not automatic"]
    assert decisions(root) == []


def test_a_policy_changed_away_from_automatic_before_the_run_records_nothing(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    set_policy(home, assurance="confirm", decision="confirm")
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["unmet"] == ["the gate policy asks for confirm, not automatic"]
    assert decisions(root) == []


def test_an_integrity_failure_records_nothing_and_says_why(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    gp.reference_path(home).write_text("{}")
    [row] = auto_gates.evaluate([registration(root)], home)
    assert row["gate_id"] is None and row["decided"] is False
    assert row["error"] and row["unmet"] == ["the project cannot be read"]
    assert decisions(root) == [] and audit_lines(home) == []


def test_a_revision_change_between_check_and_write_records_nothing(tmp_path, monkeypatch):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    real = auto_gates.decide_gate

    def revise_first(store, intent_id, gate_id_value, decision, **kwargs):
        store.revise_intent(intent_id, "Ship it again", expected_revision=1, idempotency_key="rev-race")
        return real(store, intent_id, gate_id_value, decision, **kwargs)

    monkeypatch.setattr(auto_gates, "decide_gate", revise_first)
    row = _row(auto_gates.evaluate([registration(root)], home), gate_id)
    assert row["decided"] is False and row["error"].startswith("stale:")
    assert decisions(root) == []
    assert audit_lines(home)[-1]["status"] == 409


def test_a_dry_run_reports_eligibility_and_records_nothing(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    row = _row(auto_gates.evaluate([registration(root)], home, dry_run=True), gate_id)
    assert row["eligible"] is True and row["decided"] is False and row["unmet"] == []
    assert decisions(root) == [] and audit_lines(home) == []


def test_the_evaluator_never_rejects_a_gate(tmp_path):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    (root / "app" / f"{gate_id}.py").write_text(CHANGED + "# drift\n", encoding="utf-8")
    auto_gates.evaluate([registration(root)], home)
    assert all(item.payload["decision"] == "approved" for item in decisions(root))
    assert decisions(root) == []


def test_the_policy_actor_is_not_a_person_and_cannot_be_forged_by_a_person(tmp_path):
    assert auto_gates.policy_version_of("policy:proj@proj.v3") == "proj.v3"
    assert auto_gates.policy_version_of("oidc:user-1@https://issuer.example/") is None
    assert auto_gates.policy_version_of("local-console-operator") is None


# --------------------------------------------------------------------------- #
# the command
# --------------------------------------------------------------------------- #
def test_policy_decide_approves_and_says_what_it_did(tmp_path, capsys):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    add_project(home, PROJECT, "Project", root)
    assert access_cli.main(["--root", str(home), "policy", "decide"]) == 0
    out = capsys.readouterr().out
    assert f"approved {PROJECT} {intent} {gate_id} as policy:proj@proj.v1" in out
    assert "1 approved, 0 left pending, 0 error(s)" in out
    assert len(decisions(root)) == 1


def test_policy_decide_dry_run_and_skipped_reasons_are_printed(tmp_path, capsys):
    root, home, intent, gate_id, _ = _automatic_gate(tmp_path)
    (root / "app" / f"{gate_id}.py").write_text(CHANGED + "# drift\n", encoding="utf-8")
    add_project(home, PROJECT, "Project", root)
    assert access_cli.main(["--root", str(home), "policy", "decide", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert f"left pending {PROJECT} {intent} {gate_id}: the gate is stale: the target changed" in out
    assert "0 would be approved, 1 left pending" in out
    assert decisions(root) == []


def test_policy_decide_refuses_an_empty_registry_and_an_unknown_project(tmp_path, capsys):
    home = owner(tmp_path)
    assert access_cli.main(["--root", str(home), "policy", "decide"]) == 2
    assert "no projects are registered" in capsys.readouterr().err
    project_root = tmp_path / "project"
    project_root.mkdir()
    add_project(home, PROJECT, "Project", project_root)
    assert access_cli.main(["--root", str(home), "policy", "decide", "--project", "missing"]) == 2
    assert "is not registered" in capsys.readouterr().err


def test_a_rejection_that_lands_during_the_pass_stands(tmp_path, monkeypatch):
    root, home, intent, gate_id, gate = _automatic_gate(tmp_path)
    real = auto_gates.decide_gate

    def person_first(store, intent_id, gid, decision, **kwargs):
        # A person rejects between the evaluator's checks and its write.
        real(store, intent_id, gid, "rejected", revision_hash=kwargs["revision_hash"],
             detail="no", actor="oidc:person@idp", idempotency_key="person-1")
        return real(store, intent_id, gid, decision, **kwargs)

    monkeypatch.setattr(auto_gates, "decide_gate", person_first)
    [row] = auto_gates.evaluate([registration(root)], home)
    assert row["decided"] is False and row["error"]
    assert [d.payload["decision"] for d in decisions(root)] == ["rejected"]


def test_a_gate_override_also_covers_the_same_action_under_a_new_gate_id(tmp_path):
    root, home, intent, gate_id, gate = _automatic_gate(tmp_path)
    set_policy(home, gates={gate_id: "terminal"})
    store = OutcomeStore(root)
    # The same target and action requested again under an ID of the
    # contributor's choosing, as the site allows.
    create_gate(store, intent, "gate-again", evidence_refs=gate["evidence_refs"],
                target=gate["target"], action_digest=gate["action_digest"],
                expected_base=gate["expected_base"], detail="again",
                actor="oidc:contributor@idp", idempotency_key="g-again")
    rows = auto_gates.evaluate([registration(root)], home)
    row = _row(rows, "gate-again")
    assert not row["eligible"] and not row["decided"]
    assert any("terminal" in reason for reason in row["unmet"])
    assert decisions(root) == []


def test_a_gate_without_a_matching_applied_change_is_not_approved(tmp_path):
    root, home, intent, gate_id, gate = _automatic_gate(tmp_path)
    store = OutcomeStore(root)
    create_gate(store, intent, "gate-other-action", evidence_refs=gate["evidence_refs"],
                target=gate["target"], action_digest="sha256:" + "1" * 64,
                expected_base=gate["expected_base"], detail="other",
                actor="oidc:contributor@idp", idempotency_key="g-other")
    row = _row(auto_gates.evaluate([registration(root)], home, dry_run=True), "gate-other-action")
    assert not row["eligible"]
    assert any("no applied change" in reason for reason in row["unmet"])


def test_integration_gates_are_never_decided_automatically(tmp_path):
    root = repo(tmp_path)
    store = linked_goal(root, "goal-int")
    validated = validated_gate(root, store, "goal-int", "gate-plain")
    create_gate(store, "goal-int", "gate-telemetry", evidence_refs=validated["evidence_refs"],
                target=validated["target"], action_digest=validated["action_digest"],
                expected_base=validated["expected_base"],
                policy_version="ozagia.telemetry.aggregate-baseline-review.v1",
                detail="review", actor="tester", idempotency_key="g-telemetry")
    home = owner(tmp_path)
    set_policy(home, decision="automatic")
    rows = auto_gates.evaluate([registration(root)], home, dry_run=True)
    assert _row(rows, "gate-plain")["eligible"]
    row = _row(rows, "gate-telemetry")
    assert not row["eligible"] and any("not decided automatically" in r for r in row["unmet"])
