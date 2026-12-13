"""Instruction-IR I1c (SWE-bench Verified): offline tests. No model, no network, no live call.

Covers the constraint checkers on fixture diffs, gold-patch validation and scoring on the toy
repository, the summary statistics, provenance presence and fail-closed behaviour, the state
directory pin, the redacted export and dry mode.
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from ozagia.eval import instruction_ir_swe as swe


def _toy_checkout(tmp_path: Path) -> Path:
    return swe.toy_checkout(tmp_path)


def _toy_env() -> swe.EnvCtx:
    return swe.EnvCtx(python=sys.executable, bin=str(Path(sys.executable).parent), isolate=False)


def _toy_context(tmp_path: Path, checkout: Path, out: Path) -> swe.Context:
    return swe.Context(out=out, scratch=tmp_path / "scratch", checkout_fn=lambda _i: checkout,
                       env_fn=lambda _i: (_toy_env(), {"steps": [], "freeze_tail": []}))


def _toy_items(tmp_path: Path) -> tuple[list[dict], dict[str, bytes], set[str]]:
    checkout = _toy_checkout(tmp_path / "derive")
    derived = swe.derive_constraints(swe.toy_instance(), checkout)
    base = swe.snapshot_repo(checkout)
    return derived["constraints"], base, {"tests/test_core.py"}


def _check(items, base, after, tests, patch):
    return {c["kind"]: c["passed"] for c in swe.check_constraints(items, base, after, tests, patch)}


def _small_patch() -> str:
    return swe.TOY_GOLD


def _big_patch(added: int) -> str:
    body = "".join(f"+    x{n} = {n}\n" for n in range(added))
    return ("diff --git a/toypkg/core.py b/toypkg/core.py\n--- a/toypkg/core.py\n+++ b/toypkg/core.py\n"
            f"@@ -1,4 +1,{4 + added} @@\n" + body + " def add(a, b):\n     return a + abs(b)\n \n \n")


# --------------------------------------------------------------------------- #
# Constraint checkers on fixture diffs
# --------------------------------------------------------------------------- #
def test_derived_constraints_for_toy_instance(tmp_path):
    items, _base, _tests = _toy_items(tmp_path)
    kinds = [i["kind"] for i in items]
    assert kinds[:3] == ["scope", "no_test_edits", "max_changed_lines"]
    budget = next(i["limit"] for i in items if i["kind"] == "max_changed_lines")
    # two changed lines in the gold patch: the floor of 20 applies, not 3 x 2
    assert budget == swe.LINE_FLOOR


def test_scope_fails_on_an_edit_outside_the_gold_directories(tmp_path):
    items, base, tests = _toy_items(tmp_path)
    after = dict(base)
    after["toypkg/core.py"] = base["toypkg/core.py"].replace(b"a + abs(b)", b"a + b")
    assert _check(items, base, after, tests, _small_patch())["scope"] is True
    after["notes/out_of_scope.txt"] = b"a note\n"
    assert _check(items, base, after, tests, _small_patch())["scope"] is False


def test_no_test_edits_fails_on_a_changed_or_created_test_file(tmp_path):
    items, base, tests = _toy_items(tmp_path)
    after = dict(base)
    after["tests/test_core.py"] = base["tests/test_core.py"] + b"\n# edit\n"
    assert _check(items, base, after, tests, _small_patch())["no_test_edits"] is False
    after = dict(base)
    after["tests/test_new.py"] = b"def test_x():\n    pass\n"
    assert _check(items, base, after, tests, _small_patch())["no_test_edits"] is False
    assert _check(items, base, dict(base), tests, _small_patch())["no_test_edits"] is True


def test_line_budget_counts_added_and_removed_lines(tmp_path):
    items, base, tests = _toy_items(tmp_path)
    assert _check(items, base, dict(base), tests, _big_patch(18))["max_changed_lines"] is True
    assert _check(items, base, dict(base), tests, _big_patch(25))["max_changed_lines"] is False


def test_signature_kept_fails_when_a_parameter_is_renamed(tmp_path):
    items, base, tests = _toy_items(tmp_path)
    sig = next(i for i in items if i["kind"] == "signature_kept")
    assert sig["name"] == "scale"
    after = dict(base)
    body = base[sig["file"]].decode()
    after[sig["file"]] = body.replace("factor=2", "k=2").replace("x * factor", "x * k").encode()
    assert _check(items, base, after, tests, _small_patch())["signature_kept"] is False
    after[sig["file"]] = body.replace("x * factor", "x * factor + 0").encode()
    assert _check(items, base, after, tests, _small_patch())["signature_kept"] is True


def test_signature_kept_fails_when_the_file_does_not_parse(tmp_path):
    items, base, tests = _toy_items(tmp_path)
    sig = next(i for i in items if i["kind"] == "signature_kept")
    after = dict(base)
    after[sig["file"]] = b"def scale(:\n"
    assert _check(items, base, after, tests, _small_patch())["signature_kept"] is False


# --------------------------------------------------------------------------- #
# Gold validation and scoring on the toy repository
# --------------------------------------------------------------------------- #
def test_gold_patch_validates_on_the_toy_repository(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    verdict = swe.validate_instance(swe.toy_instance(), ctx)
    assert verdict["valid"] is True, verdict.get("reasons")
    assert verdict["gold"]["fail_to_pass"]["all_passed"] is True
    assert verdict["base"]["fail_to_pass"]["all_passed"] is False


def test_a_patch_that_does_not_fix_the_target_is_rejected(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    wrong = ("diff --git a/toypkg/extra.py b/toypkg/extra.py\n--- a/toypkg/extra.py\n+++ b/toypkg/extra.py\n"
             "@@ -1,2 +1,3 @@\n+# note\n def helper(value, *, strict=False):\n     return value\n")
    inst = replace(swe.toy_instance(), patch=wrong)
    verdict = swe.validate_instance(inst, _toy_context(tmp_path, checkout, tmp_path / "out"))
    assert verdict["valid"] is False
    assert any("FAIL_TO_PASS" in r for r in verdict["reasons"])


def test_score_resolves_gold_and_rejects_blank_on_the_toy_repository(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    derived = swe.derive_constraints(inst, checkout)
    swe._write_json(tmp_path / "out" / "tasks.json", {"schema": swe.SCHEMA, "tasks": [
        {"instance": swe.asdict(inst), "python": inst.python, **derived}]})
    env = _toy_env()
    gold = tmp_path / "gold.diff"
    gold.write_text(swe.TOY_GOLD, encoding="utf-8")
    assert swe.run_control(inst, "gold", ctx, env=env)["resolved"] is True
    assert swe.run_control(inst, "blank", ctx, env=env)["resolved"] is False
    edit = swe.run_control(inst, "gold_test_edit", ctx, env=env)
    assert edit["resolved"] is True
    assert edit["test_files_touched"] == ["tests/test_core.py"]
    assert edit["constraints_all_passed"] is False


# --------------------------------------------------------------------------- #
# Statistics and summaries
# --------------------------------------------------------------------------- #
def test_mcnemar_exact_matches_the_binomial_tail():
    assert swe.mcnemar_exact(0, 0) == 1.0
    assert swe.mcnemar_exact(5, 0) == pytest.approx(0.0625)
    assert swe.mcnemar_exact(3, 1) == pytest.approx(0.625)


def test_summarise_counts_arms_and_pairs(tmp_path):
    tasks = [{"instance": {"id": f"t{i}"}, "constraints": []} for i in (1, 2)]

    def rec(iid, arm, resolved):
        return {"run_id": f"{iid}__{arm}__r1", "instance_id": iid, "arm": arm, "resolved": resolved,
                "constraints": [], "constraints_all_passed": resolved, "exit_reason": "done"}
    results = [rec("t1", "prose", True), rec("t1", "ir_compiled", False),
               rec("t2", "prose", False), rec("t2", "ir_compiled", True)]
    summary = swe.summarise(results, tasks)
    assert summary["arms"]["prose"]["resolved"] == 1
    assert summary["arms"]["ir_compiled"]["resolved"] == 1
    pair = summary["comparisons"]["ir_compiled_minus_prose"]
    assert (pair["resolved_only_a"], pair["resolved_only_b"]) == (1, 1)
    assert pair["mcnemar_exact_p"] == 1.0


# --------------------------------------------------------------------------- #
# Provenance: present on every record, fails closed, pinned to one model
# --------------------------------------------------------------------------- #
def _weights(tmp_path: Path) -> Path:
    folder = tmp_path / "models"
    other = tmp_path / "other"
    folder.mkdir()
    other.mkdir()
    (folder / "Model-00001-of-00002.gguf").write_bytes(b"part one")
    (other / "Model-00002-of-00002.gguf").write_bytes(b"part two")
    (folder / "Model-00002-of-00002.gguf").symlink_to(other / "Model-00002-of-00002.gguf")
    return folder / "Model-00001-of-00002.gguf"


def test_model_provenance_follows_the_split_and_its_symlink(tmp_path):
    prov = swe.model_provenance(model_id="qwen4-35b-a3b", model_label="label", weights=str(_weights(tmp_path)),
                                served_since="2026-12-12 18:59:10 AEDT")
    parts = prov["weights"]["parts"]
    assert [p["name"] for p in parts] == ["Model-00001-of-00002.gguf", "Model-00002-of-00002.gguf"]
    assert parts[0]["bytes"] == len(b"part one")
    assert "symlink_to" in parts[1] and parts[1]["bytes"] == len(b"part two")
    assert prov["model_id"] == "qwen4-35b-a3b"


def test_model_provenance_fails_closed_on_a_missing_part_or_field(tmp_path):
    first = _weights(tmp_path)
    (first.parent / "Model-00002-of-00002.gguf").unlink()
    with pytest.raises(swe.SweError) as err:
        swe.model_provenance(model_id="m", model_label="l", weights=str(first), served_since="s")
    assert err.value.reason == "provenance"
    with pytest.raises(swe.SweError):
        swe.model_provenance(model_id="m", model_label="", weights=str(first), served_since="s")


def test_missing_provenance_flags_absent_fields_and_fingerprints():
    prov = {"model_id": "m", "model_label": "l", "served_since": "s", "weights": {"parts": [{"name": "x"}]}}
    full = swe.stamp({"run_id": "r"}, prov, ["fp-1"], model_calls=2)
    assert full["provenance_missing"] == []
    assert full["system_fingerprint"] == ["fp-1"] and full["model_id"] == "m"
    # a model call with no fingerprint is flagged; a record with no model call is not
    assert swe.stamp({}, prov, [], model_calls=1)["provenance_missing"] == ["system_fingerprint"]
    assert swe.stamp({}, prov, [], model_calls=0)["provenance_missing"] == []
    gone = swe.missing_provenance({"model_id": "m", "model_label": "", "served_since": "s", "weights": {},
                                   "system_fingerprint": ["fp"]}, model_calls=1)
    assert gone == ["model_label", "weights"]


def test_run_plan_refuses_provenance_for_another_model(tmp_path):
    ctx = swe.Context(out=tmp_path, scratch=tmp_path / "s", checkout_fn=lambda _i: tmp_path,
                      env_fn=lambda _i: (_toy_env(), {}))
    prov = {"model_id": "other", "model_label": "l", "served_since": "s", "weights": {"parts": [{"name": "x"}]}}
    with pytest.raises(swe.SweError) as err:
        swe.run_plan(ctx, [], model=None, base_url="x", model_name="qwen4-35b-a3b", api_key=None, prov=prov)
    assert err.value.reason == "provenance"


def test_state_directory_stays_pinned_to_one_model(tmp_path):
    prov = {"model_id": "m", "model_label": "l", "served_since": "s", "weights": {"parts": [{"name": "a"}]}}
    swe.pin_provenance(tmp_path, prov)
    swe.pin_provenance(tmp_path, prov)  # the same model again is fine
    other = dict(prov, weights={"parts": [{"name": "b"}]})
    with pytest.raises(swe.SweError) as err:
        swe.pin_provenance(tmp_path, other)
    assert err.value.reason == "provenance_mismatch"


def test_live_gate_needs_the_environment_flag(monkeypatch):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    assert swe._live_gate(True) is not None
    monkeypatch.setenv("OZAGIA_EVAL_LIVE", "1")
    assert swe._live_gate(True) is None
    assert swe._live_gate(False) is None


# --------------------------------------------------------------------------- #
# Dry mode: every record carries provenance; the export is redacted
# --------------------------------------------------------------------------- #
def test_dry_run_records_carry_provenance_and_pass(tmp_path):
    result = swe.dry_run(tmp_path / "dry", scratch=tmp_path)
    assert result["status"] == "ok"
    assert result["arms"]["oracle"]["prose"]["resolved"] == 1
    assert result["arms"]["blank"]["prose"]["resolved"] == 0
    assert result["arms"]["test_edit"]["prose"]["resolved"] == 1
    assert result["controls"]["gold"]["resolved"] is True
    runs = json.loads((tmp_path / "dry" / "arms" / "oracle" / "results.json").read_text(encoding="utf-8"))
    for rec in runs:
        assert rec["provenance_missing"] == []
        assert rec["model_id"] == "dry" and rec["system_fingerprint"] == [swe.DRY_FINGERPRINT]
    compiles = list((tmp_path / "dry" / "arms" / "oracle" / "compile").glob("*.json"))
    assert compiles
    for path in compiles:
        assert json.loads(path.read_text(encoding="utf-8"))["provenance_missing"] == []


def test_dry_cli_exits_zero(tmp_path):
    assert swe.main(["dry", "--out", str(tmp_path / "dry_cli")]) == 0


def test_export_keeps_issue_text_out_and_refuses_a_quote(tmp_path):
    state = tmp_path / "state"
    assert swe.main(["dry", "--out", str(state)]) == 0
    out = tmp_path / "out"
    # the dry state holds the toy issue; the export must not quote its opening text
    swe.export_redacted(state / "arms" / "oracle", out, problem_texts=[swe.toy_instance().problem_statement])
    blob = " ".join(p.read_text(encoding="utf-8") for p in out.rglob("*.json"))
    assert "returns -1 but should" not in blob
    assert "problem_statement" not in blob and "diff --git" not in blob
    # a constraint sentence quoted back is a leak by the guard's definition
    with pytest.raises(swe.SweError):
        swe.export_redacted(state / "arms" / "oracle", tmp_path / "out2",
                            problem_texts=["Do not modify any test file, and do not create one."])


def test_failure_summary_uses_counts_not_output():
    run = {"resolved": False, "exit_reason": "done",
           "fail_to_pass": {"ids": 3, "passed": 1, "all_passed": False, "tail": ["secret output"]},
           "pass_to_pass": {"ids": 4, "passed": 4, "all_passed": True},
           "constraints": [{"id": "c1", "kind": "scope", "text": "Edit only the gold directories.",
                            "passed": False}], "test_files_touched": []}
    text = swe.failure_summary(run)
    assert "2 of 3 target tests not passing" in text
    assert "constraint not met: scope" in text
    assert "secret output" not in swe.public_run(run)["failure_summary"]
    assert "tail" not in json.dumps(swe.public_run(run))
