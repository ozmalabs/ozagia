from __future__ import annotations

import json

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.measurements import record_measurement


def _new_store(tmp_path):
    root = tmp_path / "forecast-cli"
    root.mkdir()
    store = OutcomeStore(root)
    submitted = store.submit_intent(
        "Deliver the verified change", intent_id="forecast-cli-intent")
    return root, store, submitted["intent_id"], submitted["revision_hash"]


def _record_measurement_cohort(store, intent_id, revision_hash, count=2):
    for index in range(1, count + 1):
        run_id = f"run-{index}"
        start_ms = index * 100
        record_measurement(
            store, intent_id, kind="run_started",
            measurement_id=f"start-{index}", revision_hash=revision_hash,
            run_id=run_id, observed_at_ms=start_ms)
        finish = record_measurement(
            store, intent_id, kind="run_finished",
            measurement_id=f"finish-{index}", revision_hash=revision_hash,
            run_id=run_id, observed_at_ms=start_ms + 10, duration_ms=10)
        evidence = store.record_evidence(
            intent_id, evidence_id=f"verified-{index}",
            source="operator-verification", method="acceptance-check",
            artifact_digest=str(index) * 64, refs=[finish["event_ref"]],
            revision_hash=revision_hash, require_current_revision=True,
            now_ms=start_ms + 11)
        record_measurement(
            store, intent_id, kind="run_verified",
            measurement_id=f"verify-{index}", revision_hash=revision_hash,
            run_id=run_id, observed_at_ms=start_ms + 12,
            related_id=evidence["evidence_ref"])


def test_forecast_cli_records_explicit_measurement_cohort_idempotently(
        tmp_path, capsys):
    root, store, intent_id, revision_hash = _new_store(tmp_path)
    _record_measurement_cohort(store, intent_id, revision_hash)
    ids_file = tmp_path / "run-ids.json"
    ids_file.write_text(json.dumps(["run-1", "run-2"]), encoding="utf-8")
    args = [
        "forecast", "from-measurements", "--intent", intent_id,
        "--forecast-id", "first-forecast", "--run-ids-file", str(ids_file),
        "--followup-at-ms", "1000", "--deadline-ms", "100",
        "--minimum-sample-size", "2", "--root", str(root), "--json",
    ]

    before = store.materialize().cursor
    assert outcomes_cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema"] == "ozagia.outcomes.forecast_record_result.v1"
    assert result["forecast_id"] == "first-forecast"
    assert result["revision_hash"] == revision_hash
    assert result["cohort"]["run_ids"] == ["run-1", "run-2"]
    assert result["forecast"]["verified_duration_ms"]["median"] == 12
    assert result["duplicate"] is False
    saved_cursor = store.materialize().cursor
    assert saved_cursor == before + 1

    assert outcomes_cli.main(args) == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["duplicate"] is True
    assert replay["forecast_sha256"] == result["forecast_sha256"]
    assert store.materialize().cursor == saved_cursor
    listing_args = ["forecast", "list", "--intent", intent_id,
                    "--root", str(root), "--limit", "10", "--json"]
    assert outcomes_cli.main(listing_args) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["schema"] == "ozagia.outcomes.forecast_list.v1"
    assert listing["items"][0]["forecast_id"] == "first-forecast"
    assert listing["items"][0]["forecast"] == result["forecast"]
    assert store.materialize().cursor == saved_cursor


def test_measurement_cli_reports_operator_attention_separately(
        tmp_path, capsys):
    root, store, intent_id, revision_hash = _new_store(tmp_path)
    run_args = [
        "measurement", "record", "--intent", intent_id,
        "--revision-hash", revision_hash, "--kind", "operator_attention",
        "--measurement-id", "attention-1", "--run-id", "run-1",
        "--observed-at", "100", "--duration-ms", "2500",
        "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(run_args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["duplicate"] is False

    assert outcomes_cli.main([
        "measurement", "summary", "--intent", intent_id,
        "--root", str(root), "--json",
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["counts"]["operator_attention"] == 1
    assert summary["operator_attention_ms"] == 2500
    assert summary["totals"]["duration_ms"] == 0


def test_measurement_cli_records_optional_context_linked_load_rating(
        tmp_path, capsys):
    root, store, intent_id, revision_hash = _new_store(tmp_path)
    store.add_work(intent_id, "Review the change", work_id="review-work")
    args = [
        "measurement", "record", "--intent", intent_id,
        "--revision-hash", revision_hash,
        "--kind", "perceived_cognitive_load",
        "--measurement-id", "load-1", "--run-id", "run-1",
        "--observed-at", "120", "--related-id", "review-work",
        "--rating", "6", "--work-context", "review",
        "--root", str(root), "--json",
    ]
    assert outcomes_cli.main(args) == 0
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["record"]["payload"]["data"]["rating"] == 6
    assert recorded["record"]["payload"]["data"]["related_id"] == "review-work"

    assert outcomes_cli.main([
        "measurement", "summary", "--intent", intent_id,
        "--root", str(root), "--json",
    ]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["perceived_cognitive_load"]["rating_distribution"]["6"] == 1
    assert summary["perceived_cognitive_load"]["context_counts"]["review"] == 1
    assert outcomes_cli.main([
        "measurement", "summary", "--intent", intent_id,
        "--root", str(root),
    ]) == 0
    assert "descriptive only" in capsys.readouterr().out


def test_forecast_cli_records_canonical_attempt_cohort(tmp_path, capsys):
    root, store, intent_id, revision_hash = _new_store(tmp_path)
    store.add_work(intent_id, "Verify change", work_id="verify-work")
    attempt = store.start_attempt(
        intent_id, "verify-work", attempt_id="verify-attempt", now_ms=100)
    evidence = store.record_evidence(
        intent_id, evidence_id="attempt-verification",
        source="operator-verification", method="acceptance-check",
        artifact_digest="a" * 64, refs=[attempt["record_id"]],
        revision_hash=revision_hash, require_current_revision=True,
        now_ms=120)
    store.finish_attempt(
        intent_id, "verify-attempt", "succeeded",
        evidence_refs=[evidence["evidence_ref"]], now_ms=130)
    ids_file = tmp_path / "attempt-ids.json"
    ids_file.write_text(json.dumps(["verify-attempt"]), encoding="utf-8")
    args = [
        "forecast", "from-attempts", "--intent", intent_id,
        "--forecast-id", "attempt-forecast", "--attempt-ids-file",
        str(ids_file), "--followup-at-ms", "200", "--deadline-ms", "100",
        "--minimum-sample-size", "1", "--root", str(root), "--json",
    ]

    assert outcomes_cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["cohort"]["attempt_refs"]
    assert result["cohort"]["evidence_refs"] == [evidence["evidence_ref"]]
    assert result["forecast"]["sample"]["verified"] == 1
    assert result["forecast"]["verified_duration_ms"]["median"] == 20

    listing_args = ["forecast", "list", "--intent", intent_id,
                    "--root", str(root), "--json"]
    assert outcomes_cli.main(listing_args) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["items"][0]["forecast_id"] == "attempt-forecast"
    assert listing["items"][0]["revision_hash"] == revision_hash


def test_forecast_cli_bounds_id_json_file_and_listing_limit(tmp_path, capsys):
    root, store, intent_id, _ = _new_store(tmp_path)
    ids_file = tmp_path / "too-large.json"
    ids_file.write_bytes(b"[" + b" " * (64 * 1024) + b"]")
    args = [
        "forecast", "from-measurements", "--intent", intent_id,
        "--forecast-id", "bounded-forecast", "--run-ids-file", str(ids_file),
        "--followup-at-ms", "1000", "--deadline-ms", "100",
        "--root", str(root), "--json",
    ]
    cursor = store.materialize().cursor
    assert outcomes_cli.main(args) == 2
    assert "exceeds 65536 bytes" in capsys.readouterr().err
    assert store.materialize().cursor == cursor

    long_id_file = tmp_path / "long-id.json"
    long_id_file.write_text(json.dumps(["x" * 129]), encoding="utf-8")
    args[args.index(str(ids_file))] = str(long_id_file)
    assert outcomes_cli.main(args) == 2
    assert "selected run IDs[0]" in capsys.readouterr().err
    assert store.materialize().cursor == cursor

    list_args = ["forecast", "list", "--intent", intent_id,
                 "--root", str(root), "--limit", "1001", "--json"]
    assert outcomes_cli.main(list_args) == 2
    assert "limit must be between 1 and 1000" in capsys.readouterr().err
