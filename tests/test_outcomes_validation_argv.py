from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from ozagia import outcomes_cli
from ozagia.core.outcomes import (
    EffectAdapter,
    EffectRequest,
    OutcomeTransitionError,
    OutcomeStore,
    approve_gate,
    create_gate,
    finalize_outcome,
)
from ozagia.core.evidence_store import read_store
from ozagia.core.outcomes import validation as validation_module
from ozagia.core.outcomes.validation import ValidationCheck


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def _applied_fixture(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Validation Test")
    _git(root, "config", "user.email", "validation@example.invalid")
    target = root / "app" / "pilot.py"
    target.parent.mkdir()
    target.write_text("def result():\n    return 1\n", encoding="utf-8")
    _git(root, "add", "app/pilot.py")
    _git(root, "commit", "-qm", "base")
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Change the pilot result", criteria=["result() returns 2"],
        intent_id="argv-validation-intent")
    work = store.add_work(intent["intent_id"], "edit pilot")
    attempt = store.start_attempt(intent["intent_id"], work["work_id"])
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    replacement = "def result():\n    return 2\n"
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=intent["intent_id"], attempt_id=attempt["attempt_id"],
        target="app/pilot.py", expected_base=before,
        new_text=replacement))
    return root, target, store, intent["intent_id"], effect


def _validate(root: Path, intent: str, effect_key: str,
              test_argv: list[str], *, timeout: float = 2.0,
              capsys):
    status = outcomes_cli.main([
        "validate", "--intent", intent, "--effect-key", effect_key,
        "--test-argv-json", json.dumps(test_argv), "--timeout", str(timeout),
        "--root", str(root), "--json",
    ])
    out, err = capsys.readouterr()
    return status, json.loads(out) if out else None, err


def test_cli_runs_argv_test_and_gate_uses_its_bound_evidence(
        tmp_path: Path, capsys) -> None:
    root, target, store, intent, effect = _applied_fixture(tmp_path)
    argv = [sys.executable, "-c",
            "from pathlib import Path; p=Path('app/pilot.py'); "
            "ns={}; exec(p.read_text(), ns); assert ns['result']() == 2"]
    code, result, err = _validate(root, intent, effect.effect_key, argv,
                                  capsys=capsys)
    assert code == 0 and err == ""
    assert result["passed"] is True
    assert result["revision_hash"] == effect.revision_hash
    assert result["artifact_digest"] == effect.new_hash
    assert result["coverage"].endswith("+test_command")
    check = next(row for row in result["checks"] if row["name"] == "argv_test")
    assert check["state"] == "passed" and check["exit_code"] == 0
    evidence = read_store(root, kind="validation")["records"][-1]
    assert evidence["validation"]["checks"][-3]["name"] == "argv_test"
    assert evidence["validation"]["checks"][-3]["command"] == check["command"]
    assert evidence["validation"]["checks"][-3]["output_digest"] == (
        check["output_digest"])
    assert evidence["validation"]["artifact_digest"] == effect.new_hash

    gate = create_gate(
        store, intent, "acceptance-gate", effect=effect,
        evidence_refs=[result["evidence_ref"]])
    assert gate["record"]["payload"]["evidence_refs"] == [
        result["evidence_ref"]]
    decision = approve_gate(
        store, intent, "acceptance-gate", actor="test-operator")
    outcome = finalize_outcome(
        store, intent, gate_id="acceptance-gate",
        decision_ref=decision["decision_ref"],
        criteria_satisfied=["result() returns 2"])
    assert gate["status"] == "pending"
    assert outcome["status"] == "satisfied"


def test_cli_records_nonzero_test_as_failed_validation(
        tmp_path: Path, capsys) -> None:
    root, _, store, intent, effect = _applied_fixture(tmp_path)
    code, result, err = _validate(
        root, intent, effect.effect_key,
        [sys.executable, "-c", "import sys; print('criterion failed'); sys.exit(7)"],
        capsys=capsys)
    assert code == 0 and err == ""
    assert result["passed"] is False
    check = next(row for row in result["checks"] if row["name"] == "argv_test")
    assert check["exit_code"] == 7 and check["state"] == "failed"
    with pytest.raises(OutcomeTransitionError):
        create_gate(store, intent, "failed-test-gate", effect=effect,
                    evidence_refs=[result["evidence_ref"]])


def test_cli_times_out_argv_test_and_caps_timeout(
        tmp_path: Path, capsys) -> None:
    root, _, _, intent, effect = _applied_fixture(tmp_path)
    code, result, err = _validate(
        root, intent, effect.effect_key,
        [sys.executable, "-c", "import time; time.sleep(2)"],
        timeout=0.05, capsys=capsys)
    assert code == 0 and err == ""
    check = next(row for row in result["checks"] if row["name"] == "argv_test")
    assert check["exit_code"] == 124 and check["state"] == "failed"


def test_cli_hashes_full_test_output_but_only_records_bounded_size(
        tmp_path: Path, capsys) -> None:
    root, _, _, intent, effect = _applied_fixture(tmp_path)
    code, result, err = _validate(
        root, intent, effect.effect_key,
        [sys.executable, "-c", "print('x' * (2 * 1024 * 1024))"],
        capsys=capsys)
    assert code == 0 and err == ""
    check = next(row for row in result["checks"] if row["name"] == "argv_test")
    assert check["state"] == "passed"
    assert check["output_bytes"] > 1_048_576
    assert check["output_truncated"] is True
    assert len(check["output_digest"]) == 64


def test_validation_reader_failure_cannot_pass_with_zero_exit_code(
        tmp_path: Path, monkeypatch) -> None:
    root, _, store, intent, effect = _applied_fixture(tmp_path)
    monkeypatch.setattr(
        validation_module, "_test_argv_check",
        lambda *_args, **_kwargs: ValidationCheck(
            name="argv_test", command="pytest -q", exit_code=0,
            state="failed", stderr="test output collection failed"))
    result = validation_module.validate_effect(
        store, effect, test_argv=["pytest", "-q"])
    assert result.passed is False
    assert next(check for check in result.checks
                if check.name == "argv_test").state == "failed"
    with pytest.raises(OutcomeTransitionError):
        create_gate(store, intent, "reader-error-gate", effect=effect,
                    evidence_refs=[result.evidence_ref])


@pytest.mark.skipif(os.name != "posix", reason="process-group behavior is POSIX")
def test_argv_test_kills_descendant_that_keeps_output_pipe_open(
        tmp_path: Path, capsys) -> None:
    root, _, _, intent, effect = _applied_fixture(tmp_path)
    pid_file = root / "child.pid"
    child_code = (
        "import pathlib,time; pathlib.Path(" + repr(str(pid_file))
        + ").write_text(str(__import__('os').getpid())); time.sleep(30)")
    parent_code = (
        "import subprocess,sys; subprocess.Popen([sys.executable, '-c', "
        + repr(child_code) + "])"
    )
    started = time.monotonic()
    code, result, err = _validate(
        root, intent, effect.effect_key,
        [sys.executable, "-c", parent_code], timeout=0.5, capsys=capsys)
    assert code == 0 and err == ""
    assert time.monotonic() - started < 3
    check = next(row for row in result["checks"] if row["name"] == "argv_test")
    assert check["state"] == "failed"
    child_pid = int(pid_file.read_text(encoding="utf-8"))
    proc_stat = Path(f"/proc/{child_pid}/stat")
    if proc_stat.exists():
        # A killed but not-yet-reaped child can briefly remain as a zombie.
        assert proc_stat.read_text(encoding="utf-8").split()[2] == "Z"


def test_cli_detects_target_mutation_by_test_and_stale_revision(
        tmp_path: Path, capsys) -> None:
    root, target, store, intent, effect = _applied_fixture(tmp_path)
    code, result, err = _validate(
        root, intent, effect.effect_key,
        [sys.executable, "-c",
         "from pathlib import Path; Path('app/pilot.py').write_text('bad')"],
        capsys=capsys)
    assert code == 0 and err == ""
    assert result["passed"] is False and result["freshness"] == "stale"
    unchanged = next(row for row in result["checks"]
                     if row["name"] == "target_unchanged_after_test")
    assert unchanged["state"] == "failed"

    # A fresh effect cannot be validated against a subsequently revised intent.
    second = tmp_path / "second"
    second.mkdir()
    root, _, store, intent, effect = _applied_fixture(second)
    store.revise_intent(intent, "A revised request")
    marker = root / "should-not-run"
    code = outcomes_cli.main([
        "validate", "--intent", intent, "--effect-key", effect.effect_key,
        "--test-argv-json", json.dumps([
            sys.executable, "-c",
            f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')"]),
        "--root", str(root), "--json",
    ])
    _, err = capsys.readouterr()
    assert code == 2 and "outcomes.stale" in err
    assert not marker.exists()

