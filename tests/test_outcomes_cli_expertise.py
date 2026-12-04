from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.consultations import (
    create_consultation_gate,
    record_consultation_response,
    resolve_consultation,
)
from ozagia.core.outcomes.expertise import (
    activate_expertise,
    define_expertise,
    project_expertise,
)
from ozagia.core.outcomes.expertise_package import MAX_PACKAGE_BYTES
from ozagia.core.outcomes.workflow_contracts import (
    CONSULTATION_POLICY_SCHEMA,
    EDGE_SCHEMA,
    NODE_SCHEMA,
)


class _TTYInput:
    def __init__(self, value: str):
        self._stream = io.StringIO(value)

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        return self._stream.readline()


class _TTYOutput:
    def __init__(self, wrapped):
        self.wrapped = wrapped

    def isatty(self) -> bool:
        return True

    def write(self, value):
        return self.wrapped.write(value)

    def flush(self):
        return self.wrapped.flush()


def _source(root: Path) -> tuple[OutcomeStore, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Prepare review guidance", intent_id="source-expertise")[
            "intent_id"]
    define_expertise(
        store, intent, "python-review", 1,
        "Inspect changed Python code, callers, and current verification.",
        scope_ref=intent,
        provenance_refs=["evidence:review-guide-v1"],
        applicability={"languages": ["python"]},
    )
    return store, intent


def _recipient(root: Path) -> tuple[OutcomeStore, str, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review a Python change", intent_id="recipient-expertise")[
            "intent_id"]
    work = store.add_work(intent, "Review target change", work_id="review-work")
    return store, intent, work["work_id"]


def _run(capsys, *args: str) -> dict:
    assert outcomes_cli.main([*args, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_cli_defines_manual_expertise_inactive_with_provenance(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "define-expertise"
    store, intent = _source(root)
    content = tmp_path / "candidate.md"
    content.write_text("Review the exact current gate before acting.\n",
                       encoding="utf-8")
    applicability = tmp_path / "applicability.json"
    applicability.write_text(json.dumps({
        "workflows": ["Ozagia-managed local work"],
        "requires": ["canonical outcomes journal"],
    }), encoding="utf-8")

    result = _run(
        capsys, "expertise-define", "--intent", intent,
        "--expertise-id", "resume-from-state", "--version", "1",
        "--scope-ref", intent, "--content-file", str(content),
        "--provenance-ref", "report:stage1b-pilot",
        "--provenance-ref", "study:parnin-rugaber-2011",
        "--applicability-file", str(applicability), "--root", str(root),
    )

    assert result["schema"] == "ozagia.outcomes.expertise_definition_result.v1"
    assert result["active"] is False
    assert result["provenance_refs"] == [
        "report:stage1b-pilot", "study:parnin-rugaber-2011"]
    assert result["applicability"] == {
        "workflows": ["Ozagia-managed local work"],
        "requires": ["canonical outcomes journal"],
    }
    definition = next(
        item for item in project_expertise(store, intent)
        if item["expertise_id"] == "resume-from-state")
    exact_content = content.read_text(encoding="utf-8")
    assert definition["content"] == exact_content
    assert definition["content_sha256"] == hashlib.sha256(
        exact_content.encode("utf-8")).hexdigest()
    assert definition["active"] is False


def test_cli_expertise_check_reports_missing_activation_without_writing(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "expertise-check"
    store, intent = _source(root)
    work = store.add_work(intent, "Apply the review procedure",
                          work_id="review-work")
    before = store.materialize().cursor

    result = _run(
        capsys, "expertise-check", "--intent", intent,
        "--work-id", work["work_id"], "--expertise-id", "python-review",
        "--root", str(root))

    assert result["ready"] is False
    assert result["gaps"] == [{
        "code": "inactive", "expertise_id": "python-review",
        "required_by": None, "version": 1,
    }]
    assert store.materialize().cursor == before


def test_cli_package_export_import_and_confirmed_activation_revocation(
        tmp_path: Path, capsys, monkeypatch) -> None:
    source_root = tmp_path / "source"
    source, source_intent = _source(source_root)
    package_file = tmp_path / "python-review.ozagia-expertise.json"
    exported = _run(
        capsys,
        "expertise-export", "--intent", source_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--output", str(package_file), "--root", str(source_root),
    )
    assert package_file.is_file()
    assert package_file.stat().st_mode & 0o777 == 0o600
    assert exported["package_sha256"]
    original = package_file.read_bytes()

    # Existing package files are protected unless replacement is explicit.
    assert outcomes_cli.main([
        "expertise-export", "--intent", source_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--output", str(package_file), "--root", str(source_root), "--json",
    ]) == 2
    assert "--overwrite" in capsys.readouterr().err
    assert package_file.read_bytes() == original
    _run(
        capsys,
        "expertise-export", "--intent", source_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--output", str(package_file), "--overwrite",
        "--root", str(source_root),
    )
    assert package_file.read_bytes() == original

    recipient_root = tmp_path / "recipient"
    recipient, recipient_intent, work_id = _recipient(recipient_root)
    applicability_file = tmp_path / "applicability.json"
    applicability_file.write_text(
        json.dumps({"languages": ["python", "rust"]}), encoding="utf-8")
    imported = _run(
        capsys,
        "expertise-import", "--intent", recipient_intent,
        "--scope-ref", recipient_intent, "--input", str(package_file),
        "--applicability-file", str(applicability_file),
        "--root", str(recipient_root),
    )
    assert imported["active"] is False
    assert "expertise-source-revision:" in imported["provenance_refs"][-1]
    assert project_expertise(recipient, recipient_intent)[0]["active"] is False

    cursor_before = recipient.materialize().cursor
    assert outcomes_cli.main([
        "expertise-activate", "--intent", recipient_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--scope-ref", recipient_intent, "--root", str(recipient_root), "--json",
    ]) == 2
    assert "interactive terminal" in capsys.readouterr().err
    assert recipient.materialize().cursor == cursor_before

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        _TTYInput("wrong phrase\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        _TTYOutput(outcomes_cli.sys.stderr))
    assert outcomes_cli.main([
        "expertise-activate", "--intent", recipient_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--scope-ref", recipient_intent, "--root", str(recipient_root), "--json",
    ]) == 2
    assert "confirmation did not match" in capsys.readouterr().err
    assert recipient.materialize().cursor == cursor_before

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        _TTYInput(f"ACTIVATE python-review v1 scope {recipient_intent}\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        _TTYOutput(outcomes_cli.sys.stderr))
    activated = _run(
        capsys,
        "expertise-activate", "--intent", recipient_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--scope-ref", recipient_intent, "--root", str(recipient_root),
    )
    assert activated["expertise_id"] == "python-review"
    started = recipient.start_attempt(
        recipient_intent, work_id, attempt_id="expertise-cli-attempt",
        expertise_ids=["python-review"])
    assert started["expertise_pins"][0]["content_sha256"] == (
        activated["content_sha256"])

    monkeypatch.setattr(outcomes_cli.sys, "stdin",
                        _TTYInput(f"REVOKE python-review v1 scope {recipient_intent}\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        _TTYOutput(outcomes_cli.sys.stderr))
    revoked = _run(
        capsys,
        "expertise-revoke", "--intent", recipient_intent,
        "--expertise-id", "python-review", "--version", "1",
        "--scope-ref", recipient_intent, "--root", str(recipient_root),
    )
    assert revoked["expertise_id"] == "python-review"
    state = OutcomeStore(recipient_root).materialize()
    assert state.attempts["expertise-cli-attempt"].outcome == "cancelled"
    assert state.attempts["expertise-cli-attempt"].expertise_pins == (
        started["expertise_pins"])


def test_cli_expertise_import_refuses_oversized_package_without_mutation(
        tmp_path: Path, capsys) -> None:
    recipient_root = tmp_path / "recipient"
    recipient, intent, _work_id = _recipient(recipient_root)
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"{" + b" " * MAX_PACKAGE_BYTES + b"}")
    cursor = recipient.materialize().cursor

    assert outcomes_cli.main([
        "expertise-import", "--intent", intent,
        "--scope-ref", intent, "--input", str(oversized),
        "--root", str(recipient_root), "--json",
    ]) == 2
    assert "exceeds" in capsys.readouterr().err
    assert recipient.materialize().cursor == cursor
    assert project_expertise(recipient, intent) == []


def test_cli_expertise_score_uses_bounded_caller_supplied_cases(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "score-root"
    root.mkdir()
    cases_file = tmp_path / "cases.json"
    cases_file.write_text(json.dumps([{
        "case_id": "case-one", "held_out": True, "expected": "verified",
        "expected_evidence_ref": "label:expected-outcome",
        "arms": {
            "baseline": {
                "observed": "verified", "duration_ms": 100,
                "cost_microusd": 12, "evidence_ref": "evidence:base",
            },
            "with_expertise": {
                "observed": "verified", "duration_ms": 90,
                "cost_microusd": 10, "evidence_ref": "evidence:expertise",
            },
        },
    }]), encoding="utf-8")
    report = _run(
        capsys, "expertise-score", "--cases-file", str(cases_file),
        "--authoring-ms", "20", "--review-ms", "5",
        "--authoring-cost-microusd", "50", "--review-cost-microusd", "0",
        "--maintenance-cost-microusd", "0", "--root", str(root),
    )
    result = report["arms"]["with_expertise"]
    assert result["total_duration_per_verified_outcome_ms"] == 115
    assert result["total_cost_per_verified_outcome_microusd"] == 60
    assert "not validated" in report["interpretation_limit"]


def test_cli_expertise_score_preserves_unknown_cost_as_null(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "unknown-cost-root"
    root.mkdir()
    cases_file = tmp_path / "unknown-cost-cases.json"
    cases_file.write_text(json.dumps([{
        "case_id": "local-run", "held_out": True, "expected": "verified",
        "expected_evidence_ref": "label:expected-outcome",
        "arms": {
            "baseline": {
                "observed": "verified", "duration_ms": 100,
                "cost_microusd": None, "evidence_ref": "evidence:base",
            },
            "with_expertise": {
                "observed": "verified", "duration_ms": 90,
                "cost_microusd": None, "evidence_ref": "evidence:expertise",
            },
        },
    }]), encoding="utf-8")
    report = _run(capsys, "expertise-score", "--cases-file", str(cases_file),
                  "--root", str(root))
    assert report["schema"] == "ozagia.outcomes.expertise_held_out_comparison.v3"
    assert report["arms"]["baseline"]["execution_cost_microusd"] is None
    assert report["arms"]["with_expertise"][
        "total_cost_per_verified_outcome_microusd"] is None
    assert outcomes_cli.render_text(report) == (
        "scored 1 caller-supplied held-out case(s); descriptive only")


def test_cli_expertise_list_projects_active_and_inactive_without_appending(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "expertise-list"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Inspect active expertise", intent_id="expertise-list-intent")[
            "intent_id"]
    for expertise_id in ("active-review", "inactive-review"):
        define_expertise(
            store, intent, expertise_id, 1, f"Content for {expertise_id}.",
            scope_ref=intent, provenance_refs=[f"source:{expertise_id}"])
    activate_expertise(store, intent, "active-review", 1, scope_ref=intent)
    cursor = store.materialize().cursor

    result = _run(capsys, "expertise-list", "--intent", intent,
                  "--root", str(root))
    statuses = {item["expertise_id"]: item["active"]
                for item in result["items"]}
    assert statuses == {"active-review": True, "inactive-review": False}
    assert store.materialize().cursor == cursor


def test_cli_consultation_status_projects_all_states_without_appending(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "consultation-status"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review then continue", intent_id="consultation-status-intent")[
            "intent_id"]
    store.add_work(intent, "Review inputs", work_id="consult")
    store.add_work(intent, "Continue", work_id="continue", depends_on=["consult"])
    policy = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "review-policy",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
    }
    store.set_workflow_graph(intent, {
        "consult": {
            "schema": NODE_SCHEMA, "node_type": "consultation",
            "consultation_policy_ref": "review-policy",
        },
        "continue": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [{
        "schema": EDGE_SCHEMA, "parent_id": "consult",
        "child_id": "continue", "edge_type": "depends_on",
    }])
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps(policy), encoding="utf-8")

    cursor = store.materialize().cursor
    invalid_policy = {**policy, "policy_ref": "untrusted-policy"}
    invalid_policy_file = tmp_path / "invalid-policy.json"
    invalid_policy_file.write_text(json.dumps(invalid_policy), encoding="utf-8")
    assert outcomes_cli.main([
        "consultation-status", "--intent", intent, "--work-id", "consult",
        "--policy-file", str(invalid_policy_file), "--root", str(root), "--json",
    ]) == 2
    assert "policy does not match" in capsys.readouterr().err
    assert store.materialize().cursor == cursor

    pending = _run(
        capsys, "consultation-status", "--intent", intent,
        "--work-id", "consult", "--policy-file", str(policy_file),
        "--root", str(root))
    assert pending["status"] == "pending"
    assert store.materialize().cursor == cursor

    for response_id, respondent in (("response-a", "reviewer-a"),
                                    ("response-b", "reviewer-b")):
        record_consultation_response(
            store, intent, "consult", policy,
            response_id=response_id, respondent_ref=respondent,
            outcome="accept", observed_at_ms=100)
    cursor = store.materialize().cursor
    proposed = _run(
        capsys, "consultation-status", "--intent", intent,
        "--work-id", "consult", "--root", str(root))
    assert proposed["status"] == "proposed"
    assert proposed["proposed_outcome"] == "accept"
    assert store.materialize().cursor == cursor

    gate = create_consultation_gate(
        store, intent, "consult", "accept", "consult-gate",
        idempotency_key="consult-gate")
    gate_payload = store.materialize().gates["consult-gate"].payload
    decision = store.record_decision(
        intent, "consult-gate", "approved",
        revision_hash=gate_payload["revision_hash"],
        action_digest=gate_payload["action_digest"], target="consult",
        policy_version="consultation-resolution.v1",
        idempotency_key="consult-decision")
    assert gate["required"] is True
    resolve_consultation(
        store, intent, "consult", "accept", gate_id="consult-gate",
        decision_ref=decision["decision_ref"],
        idempotency_key="consult-resolution")
    cursor = store.materialize().cursor
    resolved = _run(
        capsys, "consultation-status", "--intent", intent,
        "--work-id", "consult", "--root", str(root))
    assert resolved["status"] == "resolved"
    assert resolved["resolved_outcome"] == "accept"
    assert store.materialize().cursor == cursor
