from __future__ import annotations

import json

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore


def test_attempt_cli_enforces_readiness_and_persists_completion_evidence(
        tmp_path, capsys):
    root = tmp_path / "attempt-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Complete dependent work", intent_id="intent-attempt-cli")
    store.add_work(intent["intent_id"], "Prepare", work_id="prepare")
    store.add_work(intent["intent_id"], "Validate", work_id="validate",
                   depends_on=["prepare"])
    old_revision = intent["revision_hash"]

    blocked_start = [
        "attempt", "start", "--intent", intent["intent_id"],
        "--work-id", "validate", "--idempotency-key", "start-too-early",
        "--root", str(root), "--json",
    ]
    before_blocked = store.materialize().cursor
    assert outcomes_cli.main(blocked_start) == 2
    assert "prerequisites are not complete" in capsys.readouterr().err
    assert store.materialize().cursor == before_blocked

    start = [
        "attempt", "start", "--intent", intent["intent_id"],
        "--work-id", "prepare", "--attempt-id", "attempt-prepare",
        "--worker-ref", "worker:local", "--lease-generation", "3",
        "--revision-hash", old_revision,
        "--idempotency-key", "start-prepare", "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(start) == 0
    started = json.loads(capsys.readouterr().out)
    assert started["state"] == "running"
    assert started["revision_hash"] == old_revision
    assert started["lease_generation"] == 3
    after_start = store.materialize().cursor
    assert outcomes_cli.main(start) == 0
    assert json.loads(capsys.readouterr().out)["duplicate"] is True
    assert store.materialize().cursor == after_start

    refs_file = tmp_path / "attempt-evidence-refs.json"
    empty_refs_file = tmp_path / "empty-attempt-evidence-refs.json"
    empty_refs_file.write_text("[]", encoding="utf-8")
    finish = [
        "attempt", "finish", "--intent", intent["intent_id"],
        "--attempt-id", "attempt-prepare", "--outcome", "succeeded",
        "--detail", "Validation command completed",
        "--lease-generation", "3",
        "--idempotency-key", "finish-prepare", "--root", str(root), "--json",
    ]
    missing_evidence = [*finish, "--evidence-refs-file",
                        str(empty_refs_file)]
    before_missing = store.materialize().cursor
    assert outcomes_cli.main(missing_evidence) == 2
    assert "requires current-revision evidence refs" in capsys.readouterr().err
    assert store.materialize().cursor == before_missing

    evidence = store.record_evidence(
        intent["intent_id"], evidence_id="validation-receipt",
        source="operator-review", method="acceptance-check",
        freshness="current", revision_hash=old_revision,
        require_current_revision=True, refs=["artifact:validation-report"],
        idempotency_key="record-validation-receipt")
    refs_file.write_text(json.dumps([evidence["evidence_ref"]]),
                         encoding="utf-8")
    finish.extend(["--evidence-refs-file", str(refs_file)])
    assert outcomes_cli.main(finish) == 0
    finished = json.loads(capsys.readouterr().out)
    assert finished["state"] == "terminal"
    assert finished["outcome"] == "succeeded"
    assert finished["record"]["payload"]["evidence_refs"] == [
        evidence["evidence_ref"]]
    after_finish = store.materialize().cursor
    assert outcomes_cli.main(finish) == 0
    assert json.loads(capsys.readouterr().out)["duplicate"] is True
    assert store.materialize().cursor == after_finish

    replay = OutcomeStore(root).materialize()
    attempt = replay.attempts["attempt-prepare"]
    assert attempt.state == "terminal"
    assert attempt.outcome == "succeeded"
    assert attempt.evidence_refs == [evidence["evidence_ref"]]
    assert attempt.revision_hash == old_revision
    # A succeeded attempt is a terminal execution outcome; no verification or
    # intent outcome is inferred by this command.
    assert len(replay.evidence) == 1
    assert not replay.outcomes
    assert replay.work["validate"].state == "queued"

    revised = store.revise_intent(
        intent["intent_id"], "Revise work under a new contract",
        idempotency_key="revise-attempt-intent")
    store.add_work(intent["intent_id"], "New revision task", work_id="new-task")
    store.start_attempt(intent["intent_id"], "new-task",
                        attempt_id="attempt-new-revision",
                        idempotency_key="start-new-revision")
    stale_evidence_refs = tmp_path / "stale-evidence-refs.json"
    stale_evidence_refs.write_text(
        json.dumps([evidence["evidence_ref"]]), encoding="utf-8")
    stale_finish = [
        "attempt", "finish", "--intent", intent["intent_id"],
        "--attempt-id", "attempt-new-revision", "--outcome", "succeeded",
        "--detail", "Attempt to reuse stale evidence",
        "--evidence-refs-file", str(stale_evidence_refs),
        "--idempotency-key", "finish-stale-evidence", "--root", str(root),
        "--json",
    ]
    before_stale_evidence = store.materialize().cursor
    assert outcomes_cli.main(stale_finish) == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert store.materialize().cursor == before_stale_evidence
    stale_start = [
        "attempt", "start", "--intent", intent["intent_id"],
        "--work-id", "new-task", "--revision-hash", old_revision,
        "--idempotency-key", "stale-revision-start", "--root", str(root),
        "--json",
    ]
    before_stale = store.materialize().cursor
    assert outcomes_cli.main(stale_start) == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert store.materialize().cursor == before_stale
    assert store.materialize().intent(intent["intent_id"]).revision_hash \
        == revised["revision_hash"]


def test_attempt_finish_cli_bounds_evidence_refs(tmp_path, capsys):
    root = tmp_path / "bounded-attempt-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Bound attempt refs", intent_id="intent-attempt-cli")
    store.add_work(intent["intent_id"], "Run", work_id="run")
    store.start_attempt(intent["intent_id"], "run", attempt_id="attempt-run",
                        idempotency_key="start-run")
    refs_file = tmp_path / "too-many-attempt-refs.json"
    refs_file.write_text(json.dumps([f"evidence:{index}" for index in range(65)]),
                         encoding="utf-8")
    args = [
        "attempt", "finish", "--intent", intent["intent_id"],
        "--attempt-id", "attempt-run", "--outcome", "failed",
        "--detail", "The check failed", "--evidence-refs-file", str(refs_file),
        "--idempotency-key", "finish-run", "--root", str(root), "--json",
    ]

    before = store.materialize().cursor
    assert outcomes_cli.main(args) == 2
    assert "evidence_refs: exceeds 64 items" in capsys.readouterr().err
    assert store.materialize().cursor == before
