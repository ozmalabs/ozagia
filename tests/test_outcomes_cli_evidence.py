from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore


class _TTYInput(io.StringIO):
    def isatty(self) -> bool:
        return True


class _TTYOutput(io.StringIO):
    def __init__(self, wrapped):
        super().__init__()
        self.wrapped = wrapped

    def isatty(self) -> bool:
        return True

    def write(self, value):
        return self.wrapped.write(value)

    def flush(self):
        return self.wrapped.flush()


def _confirm_cli_evidence(monkeypatch, argv):
    parser = argparse.ArgumentParser()
    outcomes_cli._add_commands(parser)
    parsed = parser.parse_args(argv)
    refs = json.loads(Path(parsed.refs_file).read_text(encoding="utf-8"))
    refs = outcomes_cli.outcome_records.ref_list(refs, "refs", limit=64)
    digest = outcomes_cli._evidence_confirmation_digest(parsed, refs)
    phrase = f"RECORD EVIDENCE {parsed.intent} {digest}"
    wrapped_stderr = outcomes_cli.sys.stderr
    monkeypatch.setattr(outcomes_cli.sys, "stdin", _TTYInput(phrase + "\n"))
    monkeypatch.setattr(outcomes_cli.sys, "stderr",
                        _TTYOutput(wrapped_stderr))


def _args(root, refs_file, revision_hash):
    return [
        "evidence", "record", "--intent", "intent-evidence-cli",
        "--evidence-id", "review-check", "--source", "operator-review",
        "--method", "acceptance-check", "--freshness", "current",
        "--revision-hash", revision_hash, "--refs-file", str(refs_file),
        "--artifact-digest", "sha256:" + "a" * 64,
        "--coverage", "acceptance-criteria", "--detail", "All checks pass",
        "--idempotency-key", "record-review-check", "--root", str(root),
        "--json",
    ]


def test_evidence_record_cli_is_revision_pinned_idempotent_and_replayable(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "evidence-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Record a review result", intent_id="intent-evidence-cli")
    refs_file = tmp_path / "refs.json"
    refs_file.write_text(json.dumps(["artifact:review-report"]),
                         encoding="utf-8")
    args = _args(root, refs_file, intent["revision_hash"])
    before = store.materialize().cursor

    _confirm_cli_evidence(monkeypatch, args)
    assert outcomes_cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["schema"] == "ozagia.outcomes.evidence_record_result.v1"
    assert first["duplicate"] is False
    assert first["record"]["payload"]["revision_hash"] == intent["revision_hash"]
    assert first["record"]["payload"]["source"] == "operator-review"
    assert first["record"]["payload"]["method"] == "acceptance-check"
    assert first["record"]["payload"]["freshness"] == "current"
    evidence_record = next(iter(store.materialize().evidence.values()))
    expected_actor = (
        f"local-tty-uid:{os.getuid()}"
        if hasattr(os, "getuid")
        else f"local-tty-user:{outcomes_cli.getuser()}")
    assert evidence_record.actor == expected_actor
    after_record = store.materialize().cursor
    assert after_record == before + 1

    _confirm_cli_evidence(monkeypatch, args)
    assert outcomes_cli.main(args) == 0
    duplicate = json.loads(capsys.readouterr().out)
    assert duplicate["duplicate"] is True
    assert duplicate["evidence_ref"] == first["evidence_ref"]
    assert store.materialize().cursor == after_record

    revised = store.revise_intent(
        intent["intent_id"], "A new revision requires new evidence",
        idempotency_key="revise-before-stale-evidence")
    stale_args = _args(root, refs_file, intent["revision_hash"])
    stale_args[stale_args.index("review-check")] = "stale-review-check"
    stale_args[stale_args.index("record-review-check")] = "stale-evidence-key"
    _confirm_cli_evidence(monkeypatch, stale_args)
    assert outcomes_cli.main(stale_args) == 2
    assert "outcomes.stale" in capsys.readouterr().err
    assert store.materialize().cursor == after_record + 1

    replay = OutcomeStore(root).materialize()
    saved = replay.evidence[first["evidence_ref"]]
    assert saved.record_id == first["evidence_ref"]
    assert saved.intent_id == intent["intent_id"]
    assert saved.payload["revision_hash"] == intent["revision_hash"]
    assert replay.intent(intent["intent_id"]).revision_hash == revised["revision_hash"]
    assert len(replay.evidence) == 1


def test_evidence_record_cli_bounds_reference_array(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "bounded-evidence-cli"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Reject oversized evidence refs", intent_id="intent-evidence-cli")
    refs_file = tmp_path / "too-many-refs.json"
    refs_file.write_text(json.dumps([f"ref:{index}" for index in range(65)]),
                         encoding="utf-8")

    args = _args(root, refs_file, intent["revision_hash"])
    assert outcomes_cli.main(args) == 2
    assert "refs: exceeds 64 items" in capsys.readouterr().err
    assert store.materialize().cursor == 1
