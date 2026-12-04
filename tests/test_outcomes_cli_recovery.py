"""CLI preview and explicit application for canonical journal recovery."""
from __future__ import annotations

import json
from pathlib import Path

from ozagia import outcomes_cli
from ozagia.core.outcomes import OutcomeStore


def test_recovery_preview_is_read_only_and_apply_truncates_only_torn_tail(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    state_dir = tmp_path / "state"
    journal = state_dir / "journal.jsonl"
    state_dir.mkdir()
    store = OutcomeStore(root, state_dir=state_dir)
    store.submit_intent("Verify preview", intent_id="recovery-intent",
                        idempotency_key="recovery-submit")
    valid_bytes = journal.read_bytes()
    tail = b'{"torn":'
    journal.write_bytes(valid_bytes + tail)

    preview_args = ["recover", "--root", str(root), "--state-dir",
                    str(state_dir), "--json"]
    assert outcomes_cli.main(preview_args) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["schema"] == "ozagia.outcomes.recovery_result.v1"
    assert preview["state"] == "partial"
    assert preview["torn_bytes"] == len(tail)
    assert preview["applied"] is False
    assert journal.read_bytes() == valid_bytes + tail

    assert outcomes_cli.main([*preview_args, "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["state"] == "recovered"
    assert applied["applied"] is True
    assert applied["torn_bytes"] == len(tail)
    assert journal.read_bytes() == valid_bytes
    assert OutcomeStore(root, state_dir=state_dir).materialize().cursor == 1
    assert outcomes_cli.main(preview_args) == 0
    clean = json.loads(capsys.readouterr().out)
    assert clean["state"] == "current"
    assert clean["torn_bytes"] == 0


def test_recovery_preview_does_not_create_missing_state(tmp_path: Path,
                                                        capsys) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    state_dir = tmp_path / "missing-state"
    assert outcomes_cli.main([
        "recover", "--root", str(root), "--state-dir", str(state_dir), "--json",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "absent"
    assert result["applied"] is False
    assert not state_dir.exists()


def test_recovery_rejects_interior_corruption_without_truncating(
        tmp_path: Path, capsys) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    state_dir = tmp_path / "state"
    store = OutcomeStore(root, state_dir=state_dir)
    store.submit_intent("first", intent_id="first-intent",
                        idempotency_key="first-submit")
    store.submit_intent("second", intent_id="second-intent",
                        idempotency_key="second-submit")
    journal = store.journal
    rows = journal.read_bytes().splitlines(keepends=True)
    rows[0] = rows[0].replace(b"first-intent", b"other-intent", 1)
    corrupted = b"".join(rows)
    journal.write_bytes(corrupted)

    assert outcomes_cli.main([
        "recover", "--root", str(root), "--state-dir", str(state_dir),
        "--apply", "--json",
    ]) == 2
    capsys.readouterr()
    assert journal.read_bytes() == corrupted
