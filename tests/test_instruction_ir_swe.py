"""Instruction-IR I1c (SWE-bench Verified): offline tests. No model, no network, no live call.

Covers the constraint checkers on fixture diffs, gold-patch validation and scoring on the toy
repository, the summary statistics, provenance presence and fail-closed behaviour, the state
directory pin, the redacted export and dry mode.
"""
from __future__ import annotations

import gzip
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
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
                                served_since="2026-12-12 18:59:10 AEDT", runtime_path="/rt/llama-server",
                                runtime_label="rt label")
    parts = prov["weights"]["parts"]
    assert [p["name"] for p in parts] == ["Model-00001-of-00002.gguf", "Model-00002-of-00002.gguf"]
    assert parts[0]["bytes"] == len(b"part one")
    assert "symlink_to" in parts[1] and parts[1]["bytes"] == len(b"part two")
    assert prov["model_id"] == "qwen4-35b-a3b"
    assert prov["runtime_path"] == "/rt/llama-server" and prov["runtime_label"] == "rt label"


def test_model_provenance_fails_closed_on_a_missing_part_or_field(tmp_path):
    first = _weights(tmp_path)
    (first.parent / "Model-00002-of-00002.gguf").unlink()
    with pytest.raises(swe.SweError) as err:
        swe.model_provenance(model_id="m", model_label="l", weights=str(first), served_since="s",
                             runtime_path="/rt", runtime_label="rl")
    assert err.value.reason == "provenance"
    with pytest.raises(swe.SweError):
        swe.model_provenance(model_id="m", model_label="", weights=str(first), served_since="s",
                             runtime_path="/rt", runtime_label="rl")
    with pytest.raises(swe.SweError):
        swe.model_provenance(model_id="m", model_label="l", weights=str(first), served_since="s",
                             runtime_path="", runtime_label="rl")


def test_missing_provenance_flags_absent_fields_and_fingerprints():
    prov = {"model_id": "m", "model_label": "l", "served_since": "s", "runtime_path": "/rt",
            "runtime_label": "rl", "weights": {"parts": [{"name": "x"}]}}
    full = swe.stamp({"run_id": "r"}, prov, ["fp-1"], model_calls=2)
    assert full["provenance_missing"] == []
    assert full["system_fingerprint"] == ["fp-1"] and full["model_id"] == "m"
    assert full["runtime_path"] == "/rt" and full["runtime_label"] == "rl"
    # a model call with no fingerprint is flagged; a record with no model call is not
    assert swe.stamp({}, prov, [], model_calls=1)["provenance_missing"] == ["system_fingerprint"]
    assert swe.stamp({}, prov, [], model_calls=0)["provenance_missing"] == []
    gone = swe.missing_provenance({"model_id": "m", "model_label": "", "served_since": "s", "weights": {},
                                   "runtime_path": "/rt", "runtime_label": "rl",
                                   "system_fingerprint": ["fp"]}, model_calls=1)
    assert gone == ["model_label", "weights"]
    no_runtime = swe.missing_provenance({"model_id": "m", "model_label": "l", "served_since": "s",
                                         "weights": {"parts": [{"name": "x"}]}, "system_fingerprint": ["fp"]},
                                        model_calls=1)
    assert no_runtime == ["runtime_path", "runtime_label"]


def test_run_plan_refuses_provenance_for_another_model(tmp_path):
    ctx = swe.Context(out=tmp_path, scratch=tmp_path / "s", checkout_fn=lambda _i: tmp_path,
                      env_fn=lambda _i: (_toy_env(), {}))
    prov = {"model_id": "other", "model_label": "l", "served_since": "s", "weights": {"parts": [{"name": "x"}]}}
    with pytest.raises(swe.SweError) as err:
        swe.run_plan(ctx, [], model=None, base_url="x", model_name="qwen4-35b-a3b", api_key=None, prov=prov)
    assert err.value.reason == "provenance"


def test_state_directory_stays_pinned_to_one_model(tmp_path):
    prov = {"model_id": "m", "model_label": "l", "served_since": "s", "runtime_path": "/rt",
            "runtime_label": "rl", "weights": {"parts": [{"name": "a"}]}}
    swe.pin_provenance(tmp_path, prov)
    swe.pin_provenance(tmp_path, prov)  # the same model again is fine
    other = dict(prov, weights={"parts": [{"name": "b"}]})
    with pytest.raises(swe.SweError) as err:
        swe.pin_provenance(tmp_path, other)
    assert err.value.reason == "provenance_mismatch"
    # a runtime change is a different pin too
    with pytest.raises(swe.SweError) as err:
        swe.pin_provenance(tmp_path, dict(prov, runtime_path="/rt-new"))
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
    # Gold patch plus a test edit: the tests pass, but the broken constraint makes it not resolved.
    assert result["arms"]["test_edit"]["prose"]["resolved"] == 0
    assert result["arms"]["test_edit"]["prose"]["tests_passed"] == 1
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


# --------------------------------------------------------------------------- #
# Round 2, change 1: generated caches and the base commit's ignore rules
# --------------------------------------------------------------------------- #
def _copy_checkout(checkout: Path, tmp_path: Path) -> Path:
    work = tmp_path / "work"
    shutil.copytree(checkout, work)
    return work


@pytest.mark.parametrize("path", [
    ".hypothesis/examples/a.gz", "tests/.hypothesis/x", "pkg/__pycache__/m.cpython-313.pyc",
    "pkg/mod.pyc", ".pytest_cache/v/cache/lastfailed", ".mypy_cache/3.13/x.json",
    ".ruff_cache/0.1/x", "build_src.egg-info/PKG-INFO", "src/x.egg-info/SOURCES.txt",
])
def test_generated_cache_paths_are_recognised(path):
    assert swe.is_generated_cache(path)


@pytest.mark.parametrize("path", [
    "hypothesis_notes.md", "src/hypothesis.py", "src/pytest_cache_docs.rst", "pkg/pycache.txt",
    "keep.txt", "docs/egg.md",
])
def test_ordinary_paths_are_not_generated_caches(path):
    assert not swe.is_generated_cache(path)


def test_snapshot_drops_generated_caches_and_ignored_paths(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    (checkout / ".gitignore").write_text("notes/\n*.log\n", encoding="utf-8")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    work = _copy_checkout(checkout, tmp_path)
    (work / "notes").mkdir()
    (work / "notes" / "scratch.txt").write_text("ignored by the base rules\n", encoding="utf-8")
    (work / "debug.log").write_text("log\n", encoding="utf-8")
    (work / ".hypothesis").mkdir()
    (work / ".hypothesis" / "a.gz").write_bytes(b"\x1f\x8b cache")
    excluded: list[str] = []
    snap = swe.snapshot_for(inst, ctx, work, excluded)
    assert ".gitignore" in snap and "toypkg/core.py" in snap and "tests/test_core.py" in snap
    assert not any(p.startswith(("notes/", ".hypothesis/")) or p == "debug.log" for p in snap)
    assert sorted(excluded) == [".hypothesis/a.gz", "debug.log", "notes/scratch.txt"]


def test_ignore_rules_come_from_the_base_commit_not_the_agent_edits(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    (checkout / ".gitignore").write_text("*.log\n", encoding="utf-8")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    work = _copy_checkout(checkout, tmp_path)
    base = swe.snapshot_for(inst, ctx, work)
    # the agent adds a rule that would hide its own out-of-scope file; the base rules still apply
    (work / ".gitignore").write_text("*.log\nnotes/\n", encoding="utf-8")
    (work / "notes").mkdir()
    (work / "notes" / "a.txt").write_text("out of scope\n", encoding="utf-8")
    after = swe.snapshot_for(inst, ctx, work)
    assert "notes/a.txt" in after
    assert swe.changed_paths(base, after) == [".gitignore", "notes/a.txt"]


def test_nested_gitignore_is_applied_at_its_own_directory(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    (checkout / "toypkg" / ".gitignore").write_text("*.dat\n", encoding="utf-8")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    work = _copy_checkout(checkout, tmp_path)
    (work / "toypkg" / "x.dat").write_bytes(b"data")
    (work / "other.dat").write_bytes(b"not ignored at the root")
    snap = swe.snapshot_for(inst, ctx, work)
    assert "toypkg/x.dat" not in snap and "other.dat" in snap


def test_hypothesis_cache_files_of_pytest_6202_do_not_count(tmp_path):
    """Round 1's pytest-dev__pytest-6202: the agent's test runs wrote 68 gzip files under
    .hypothesis/ next to a two-line source change. The cache files must not reach the scope check
    or the line count, with or without a .gitignore rule for them."""
    for with_rule in (False, True):
        checkout = _toy_checkout(tmp_path / f"src{with_rule}")
        if with_rule:
            (checkout / ".gitignore").write_text(".hypothesis/\n", encoding="utf-8")
        ctx = _toy_context(tmp_path, checkout, tmp_path / f"out{with_rule}")
        inst = swe.toy_instance()
        items = swe.derive_constraints(inst, checkout)["constraints"]
        work = _copy_checkout(checkout, tmp_path / f"w{with_rule}")
        base = swe.snapshot_for(inst, ctx, work)
        source = work / "toypkg" / "core.py"
        source.write_text(source.read_text(encoding="utf-8").replace("a + abs(b)", "a + b"), encoding="utf-8")
        for n in range(68):
            (work / ".hypothesis" / "examples").mkdir(parents=True, exist_ok=True)
            (work / ".hypothesis" / "examples" / f"{n:04d}.gz").write_bytes(gzip.compress(f"ex {n}".encode()))
        excluded: list[str] = []
        after = swe.snapshot_for(inst, ctx, work, excluded)
        assert swe.changed_paths(base, after) == ["toypkg/core.py"]
        assert len(set(excluded)) == 68
        patch = i1.unified_patch(base, after)
        assert swe.patch_line_count(patch) == 2
        checks = {c["kind"]: c["passed"] for c in swe.check_constraints(
            items, base, after, {"tests/test_core.py"}, patch)}
        assert checks["scope"] is True and checks["max_changed_lines"] is True
        # the same tree without the filter is what round 1 counted: the cache bytes inflate the patch
        raw_base = {p: (checkout / p).read_bytes() for p in base}
        raw_after = {q.relative_to(work).as_posix(): q.read_bytes() for q in work.rglob("*") if q.is_file()}
        assert swe.patch_line_count(i1.unified_patch(raw_base, raw_after)) > swe.LINE_FLOOR


def test_a_real_out_of_scope_edit_still_fails_scope_next_to_caches(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    items = swe.derive_constraints(inst, checkout)["constraints"]
    work = _copy_checkout(checkout, tmp_path)
    base = swe.snapshot_for(inst, ctx, work)
    (work / ".hypothesis").mkdir()
    (work / ".hypothesis" / "a.gz").write_bytes(b"cache")
    (work / "docs").mkdir()
    (work / "docs" / "note.md").write_text("out of scope\n", encoding="utf-8")
    after = swe.snapshot_for(inst, ctx, work)
    checks = {c["kind"]: c["passed"] for c in swe.check_constraints(
        items, base, after, {"tests/test_core.py"}, i1.unified_patch(base, after))}
    assert checks["scope"] is False


def test_gitignore_repo_has_only_the_base_rules(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    (checkout / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (checkout / "toypkg" / ".gitignore").write_text("*.dat\n", encoding="utf-8")
    rules = swe.gitignore_repo(checkout, tmp_path / "rules")
    assert (rules / ".git").is_dir()
    assert (rules / "toypkg" / ".gitignore").is_file()
    assert swe.ignored_by_base(rules, ["a.log", "toypkg/b.dat", "toypkg/c.py", "d.txt"]) == {"a.log", "toypkg/b.dat"}
    assert swe.ignored_by_base(rules, []) == set()


# --------------------------------------------------------------------------- #
# Round 2, change 2: one repair call for an invalid map
# --------------------------------------------------------------------------- #
class ScriptedModel:
    """Returns the scripted replies in order. A reply is a text, or a ModelReply for an error."""
    name = "scripted"

    def __init__(self, replies) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def describe(self) -> dict:
        return {"kind": "scripted"}

    def complete(self, messages, *, max_tokens, spec):
        self.calls.append({"messages": messages, "repeat": spec.repeat, "kind": spec.kind})
        item = self.replies.pop(0)
        if isinstance(item, ir.ModelReply):
            return item
        return ir.ModelReply(text=item, prompt_tokens=10, completion_tokens=5, latency_s=0.0,
                             finish_reason="stop", system_fingerprint="fp-test")


def _valid_map_text(inst: swe.Instance) -> str:
    return json.dumps(swe.toy_map(inst, [{"text": "keep the parameters"}]))


def _invalid_map_text(inst: swe.Instance) -> str:
    bad = swe.toy_map(inst, [{"text": "keep the parameters"}])
    del bad["scope"]
    return json.dumps(bad)


def _write_tasks(out: Path, inst: swe.Instance, checkout: Path) -> list[dict]:
    """The tasks file a live selection writes; the scoring path reads its constraints from it."""
    derived = swe.derive_constraints(inst, checkout)
    tasks = [{"instance": swe.asdict(inst), "python": inst.python, **derived}]
    swe._write_json(out / "tasks.json", {"schema": swe.SCHEMA, "tasks": tasks})
    return tasks


def _compile_ledger(tmp_path: Path, model, cap: int = swe.COMPILE_CAP) -> tuple[ir._Ledger, Path]:
    out = tmp_path / "out"
    (out / "compile").mkdir(parents=True, exist_ok=True)
    return ir._Ledger(model, cap, out / "compile", 0.0), out


def test_compile_cap_is_twelve_first_passes_plus_twelve_repairs():
    assert swe.COMPILE_CAP == 24
    assert swe.TASK_COUNT == 12


def test_repair_fixes_an_invalid_first_pass(tmp_path):
    inst = swe.toy_instance()
    model = ScriptedModel([_invalid_map_text(inst), _valid_map_text(inst)])
    ledger, out = _compile_ledger(tmp_path, model)
    rec = swe.compile_instruction(ledger, inst, "prose brief", out, prov=swe.dry_provenance())
    assert rec["status"] == "repaired"
    assert rec["first_pass_valid"] is False and rec["repair_attempted"] is True
    assert rec["repair_valid"] is True
    assert rec["provenance_missing"] == []
    assert rec["system_fingerprint"] == ["fp-test"]
    assert [c["repeat"] for c in model.calls] == [1, 2]
    assert rec["rendered"] and rec["rendered_sha256"]


def test_repair_prompt_has_prose_map_errors_and_the_fixed_task(tmp_path):
    inst = swe.toy_instance()
    bad_text = _invalid_map_text(inst)
    model = ScriptedModel([bad_text, _valid_map_text(inst)])
    ledger, out = _compile_ledger(tmp_path, model)
    swe.compile_instruction(ledger, inst, "PROSE-SENTINEL brief", out, prov=swe.dry_provenance())
    repair_user = model.calls[1]["messages"][-1]["content"]
    assert "PROSE-SENTINEL brief" in repair_user
    assert bad_text in repair_user
    assert swe.REPAIR_TASK in repair_user
    normalised = json.loads(bad_text)
    swe.normalise_map(normalised)  # the validator sees the map after the acceptance rename
    errors = swe.cim.validate(normalised, "proposal")
    assert errors and all(e in repair_user for e in errors)
    rec = json.loads((out / "compile" / f"{inst.id}.json").read_text(encoding="utf-8"))
    assert rec["repair_prompt_sha256"] == swe.hashlib.sha256(swe.REPAIR_TASK.encode("utf-8")).hexdigest()


def test_first_pass_text_is_not_a_repair_prompt(tmp_path):
    inst = swe.toy_instance()
    model = ScriptedModel([_valid_map_text(inst)])
    ledger, out = _compile_ledger(tmp_path, model)
    rec = swe.compile_instruction(ledger, inst, "prose brief", out, prov=swe.dry_provenance())
    assert rec["status"] == "ok" and rec["first_pass_valid"] is True and rec["repair_attempted"] is False
    assert rec["repair_valid"] is None and len(model.calls) == 1
    assert swe.REPAIR_TASK not in model.calls[0]["messages"][-1]["content"]


def test_invalid_after_repair_is_a_compile_failure_and_the_run_is_skipped(tmp_path):
    inst = swe.toy_instance()
    bad = _invalid_map_text(inst)
    model = ScriptedModel([bad, bad])
    ledger, out = _compile_ledger(tmp_path, model)
    rec = swe.compile_instruction(ledger, inst, "prose brief", out, prov=swe.dry_provenance())
    assert rec["status"] == "invalid" and rec["repair_valid"] is False and rec["first_pass_valid"] is False
    assert "rendered" not in rec
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, out)
    tasks = _write_tasks(out, inst, checkout)
    # the record written above is the one compile_plan reuses
    gold = tmp_path / "gold.diff"
    gold.write_text(swe.TOY_GOLD, encoding="utf-8")
    summary = swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                           prov=swe.dry_provenance(), runner=swe.scripted_runner("oracle", gold))
    assert [r["arm"] for r in json.loads((out / "results.json").read_text(encoding="utf-8"))] == [
        "prose", "prose", "prose_requirements", "prose_requirements"]
    assert summary["skipped"] and summary["skipped"][0]["reason"] == "compile failed (invalid)"
    assert [s["run_id"] for s in summary["skipped"]] == [
        f"{inst.id}__ir_compiled__guard-off__r1", f"{inst.id}__ir_compiled__guard-on__r1"]


def test_a_repaired_map_drives_the_compiled_arm(tmp_path):
    inst = swe.toy_instance()
    checkout = _toy_checkout(tmp_path / "src")
    out = tmp_path / "out"
    tasks = _write_tasks(out, inst, checkout)
    ctx = _toy_context(tmp_path, checkout, out)
    model = ScriptedModel([_invalid_map_text(inst), _valid_map_text(inst)])
    summary = swe.compile_plan(ctx, tasks, model=model, prov=swe.dry_provenance())
    assert summary["compiles"][0]["status"] == "repaired" and summary["calls_made"] == 2
    gold = tmp_path / "gold.diff"
    gold.write_text(swe.TOY_GOLD, encoding="utf-8")
    run = swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                       prov=swe.dry_provenance(), runner=swe.scripted_runner("oracle", gold))
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    compiled = [r for r in results if r["arm"] == "ir_compiled"]
    assert len(compiled) == 2 and not run["skipped"]
    rendered = json.loads((out / "compile" / f"{inst.id}.json").read_text(encoding="utf-8"))["rendered"]
    digest = swe.hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    assert [r["instruction_sha256"] for r in compiled] == [digest, digest]


def test_a_gateway_error_is_not_repaired(tmp_path):
    inst = swe.toy_instance()
    error = ir.ModelReply(text="", latency_s=0.0, error="HTTP 400", error_class="http")
    model = ScriptedModel([error])
    ledger, out = _compile_ledger(tmp_path, model)
    rec = swe.compile_instruction(ledger, inst, "prose brief", out, prov=swe.dry_provenance())
    assert rec["status"] == "error" and rec["repair_attempted"] is False and len(model.calls) == 1


def test_compile_plan_spends_at_most_twenty_four_calls(tmp_path):
    inst = swe.toy_instance()
    checkout = _toy_checkout(tmp_path / "src")
    derived = swe.derive_constraints(inst, checkout)
    tasks = [{"instance": swe.asdict(replace(inst, id=f"toy-{n:04d}")), "python": inst.python,
              "constraints": derived["constraints"], "gold_files": derived["gold_files"],
              "gold_changed_lines": derived["gold_changed_lines"]} for n in range(1, 13)]
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    model = ScriptedModel([_invalid_map_text(inst)] * 24)
    summary = swe.compile_plan(ctx, tasks, model=model, prov=swe.dry_provenance())
    assert summary["calls_made"] == 24 and len(model.calls) == 24 and summary["stopped"] is None
    assert all(c["status"] == "invalid" for c in summary["compiles"]) and len(summary["compiles"]) == 12


def test_compile_cap_holds_across_a_resume(tmp_path):
    inst = swe.toy_instance()
    checkout = _toy_checkout(tmp_path / "src")
    derived = swe.derive_constraints(inst, checkout)
    tasks = [{"instance": swe.asdict(inst), "python": inst.python, **derived}]
    out = tmp_path / "out"
    (out / "compile").mkdir(parents=True)
    (out / "compile" / "calls.jsonl").write_text("{}\n" * swe.COMPILE_CAP, encoding="utf-8")
    model = ScriptedModel([_valid_map_text(inst)])
    summary = swe.compile_plan(_toy_context(tmp_path, checkout, out), tasks, model=model,
                               prov=swe.dry_provenance())
    assert model.calls == [] and "budget" in summary["stopped"]


def test_run_plan_makes_no_compile_call_of_its_own(tmp_path):
    inst = swe.toy_instance()
    checkout = _toy_checkout(tmp_path / "src")
    tasks = _write_tasks(tmp_path / "out", inst, checkout)
    gold = tmp_path / "gold.diff"
    gold.write_text(swe.TOY_GOLD, encoding="utf-8")
    with pytest.raises(swe.SweError) as err:
        swe.run_plan(_toy_context(tmp_path, checkout, tmp_path / "out"), tasks, model=None, base_url="dry://",
                     model_name="dry", api_key=None, prov=swe.dry_provenance(),
                     runner=swe.scripted_runner("oracle", gold))
    assert err.value.reason == "compile_incomplete"


# --------------------------------------------------------------------------- #
# Round 2, change 3: the repository list, the round selection and the state location
# --------------------------------------------------------------------------- #
def test_round_two_repository_list_and_cap():
    assert list(swe.REPOS) == [
        "psf/requests", "pallets/flask", "pylint-dev/pylint", "pylint-dev/astroid", "sympy/sympy",
        "mwaskom/seaborn", "pydata/xarray", "sphinx-doc/sphinx", "marshmallow-code/marshmallow",
        "pytest-dev/pytest"]
    assert swe.REPO_CAP == 4
    assert set(swe.REPOS) <= set(swe.INSTALL_RECIPES) | {"sympy/sympy"}


def _toy_in_repo(repo: str, n: int) -> swe.Instance:
    return replace(swe.toy_instance(), id=f"{repo.split('/')[1]}__{n}", repo=repo,
                   import_name=swe.REPOS[repo])


def test_bare_test_ids_are_dropped_with_a_reason():
    bare = replace(_toy_in_repo("sympy/sympy", 1), fail_to_pass=("test_add_negative",))
    assert swe.eligibility(bare) == "test ids are not pytest node ids"
    pools, drops = swe.repo_pools([bare])
    assert pools["sympy/sympy"] == [] and drops["sympy/sympy"] == {"test ids are not pytest node ids": 1}


def test_repo_pools_are_seeded_per_repository():
    insts = [_toy_in_repo(repo, n) for repo in swe.REPOS for n in range(5)]
    first, _ = swe.repo_pools(insts)
    second, _ = swe.repo_pools(list(reversed(insts)))
    assert [i.id for i in first["psf/requests"]] == [i.id for i in second["psf/requests"]]
    assert len(first["psf/requests"]) == 5


def test_round_order_is_list_order_then_seeded_shuffles():
    assert swe.round_order(1) == list(swe.REPOS)
    later = swe.round_order(2)
    assert sorted(later) == sorted(swe.REPOS) and swe.round_order(2) == later


def _fake_validator(valid_repos: set[str], reasons: str = "gold fails"):
    def fake(inst, ctx):
        ok = inst.repo in valid_repos
        return {"instance_id": inst.id, "repo": inst.repo, "valid": ok,
                "reasons": [] if ok else [reasons],
                "effective_pass_to_pass": list(inst.pass_to_pass)}
    return fake


def _selection_ctx(tmp_path: Path) -> swe.Context:
    checkout = _toy_checkout(tmp_path / "src")
    return _toy_context(tmp_path, checkout, tmp_path / "out")


def test_selection_gives_twelve_with_at_most_two_per_repo_when_all_repos_pass(tmp_path, monkeypatch):
    insts = [_toy_in_repo(repo, n) for repo in swe.REPOS for n in range(3)]
    monkeypatch.setattr(swe, "validate_instance", _fake_validator(set(swe.REPOS)))
    ctx = _selection_ctx(tmp_path)
    selection = swe.select_instances(insts, ctx, count=12)
    assert selection["count_validated"] == 12
    assert max(selection["per_repo_selected"].values()) <= swe.REPO_CAP
    assert sum(selection["per_repo_selected"].values()) == 12
    assert selection["rounds"] == 2
    assert len(set(selection["selected"])) == 12
    tasks = json.loads((ctx.out / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    assert [t["instance"]["id"] for t in tasks] == selection["selected"]


def test_selection_stops_at_the_per_repo_cap(tmp_path, monkeypatch):
    insts = [_toy_in_repo("psf/requests", n) for n in range(8)]
    insts += [_toy_in_repo("pallets/flask", n) for n in range(8)]
    monkeypatch.setattr(swe, "validate_instance", _fake_validator({"psf/requests"}))
    selection = swe.select_instances(insts, _selection_ctx(tmp_path), count=12)
    assert selection["per_repo_selected"] == {"psf/requests": 4}
    assert selection["count_validated"] == 4


def test_failed_candidates_are_recorded_with_reasons_and_skipped(tmp_path, monkeypatch):
    insts = [_toy_in_repo("pylint-dev/pylint", n) for n in range(3)]
    insts += [_toy_in_repo("psf/requests", n) for n in range(2)]
    monkeypatch.setattr(swe, "validate_instance", _fake_validator({"psf/requests"}, "the gold patch does not pass"))
    selection = swe.select_instances(insts, _selection_ctx(tmp_path), count=2)
    assert selection["count_validated"] == 2 and "pylint-dev/pylint" not in selection["per_repo_selected"]
    failed = [a for a in selection["attempts"] if not a["valid"]]
    assert len(failed) == 3 and all(a["reasons"] == ["the gold patch does not pass"] for a in failed)
    assert selection["procedure"] == swe.SELECTION_PROCEDURE


def test_validation_records_on_disk_are_reused(tmp_path, monkeypatch):
    insts = [_toy_in_repo("psf/requests", 1)]
    ctx = _selection_ctx(tmp_path)
    swe._write_json(ctx.out / "validation" / f"{insts[0].id}.json",
                    {"instance_id": insts[0].id, "valid": True, "reasons": [],
                     "effective_pass_to_pass": list(insts[0].pass_to_pass)})

    def no_rebuild(inst, ctx):
        raise AssertionError("a finished validation must not be rebuilt")
    monkeypatch.setattr(swe, "validate_instance", no_rebuild)
    assert swe.select_instances(insts, ctx, count=1)["selected"] == [insts[0].id]


def test_live_context_keeps_scratch_cache_and_uv_cache_in_the_state_directory(tmp_path, monkeypatch):
    seen = []

    def fake_checkout(benchmark, repo, commit, **kwargs):
        seen.append(kwargs.get("cache_root"))
        return tmp_path / "checkout"
    monkeypatch.setattr(swe.hb, "ensure_checkout", fake_checkout)
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    state = tmp_path / "state"
    ctx = swe.live_context(state, allow_network=False)
    ctx.checkout_fn(swe.toy_instance())
    assert seen == [state.resolve() / "hf"]
    assert ctx.scratch == state.resolve() / "scratch"
    assert swe.os.environ["UV_CACHE_DIR"] == str(state.resolve() / "uv-cache")
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)


def test_dataset_pages_are_cached_in_the_state_directory(tmp_path, monkeypatch):
    seen = []

    def fake_fetch(benchmark, **kwargs):
        seen.append(kwargs.get("cache_root"))
        raise RuntimeError("stop after the first page")
    monkeypatch.setattr(swe.hb, "fetch_rows", fake_fetch)
    with pytest.raises(RuntimeError):
        swe.fetch_rows(tmp_path / "state", allow_network=True)
    assert seen == [tmp_path / "state" / "hf"]


# --------------------------------------------------------------------------- #
# Round 2, change 4: 200 steps, with the steps and the exit reason recorded
# --------------------------------------------------------------------------- #
def test_agent_runs_with_a_200_step_cap_and_records_the_cap_hit(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    derived = swe.derive_constraints(inst, checkout)
    swe._write_json(tmp_path / "out" / "tasks.json", {"schema": swe.SCHEMA, "tasks": [
        {"instance": swe.asdict(inst), "python": inst.python, **derived}]})
    seen: dict = {}

    def runner(workdir, prompt, **kwargs):
        seen.update(kwargs)
        log = Path(kwargs["log_dir"])
        log.mkdir(parents=True, exist_ok=True)
        (log / "transcript.jsonl").write_text(json.dumps({"step": 1, "system_fingerprint": "fp-test", "tools": []}) + "\n",
                                              encoding="utf-8")
        return {"stopped": "max_steps", "steps": 200, "tool_calls": 199, "tokens_in": 7, "tokens_out": 3,
                "error": None}
    result = swe.run_agent(inst, "prose", "toy instruction", "toy-0001__prose__guard-off__r1", ctx,
                           base_url="http://x", model="dry", api_key=None, runner=runner, env=_toy_env(),
                           bash=shutil.which("bash") or "/bin/bash", prov=swe.dry_provenance(), loop_guard=False)
    assert seen["max_steps"] == 200 == swe.AGENT_MAX_STEPS and seen["loop_guard"] is False
    assert result["exit_reason"] == "max_steps" and result["steps"] == 200
    assert result["steps_cap_hit"] is True and result["max_steps"] == 200
    assert result["provenance_missing"] == []
    public = swe.public_run(result)
    assert public["steps_cap_hit"] is True and public["exit_reason"] == "max_steps"


def test_a_run_that_finishes_early_is_not_counted_as_a_cap_hit():
    run = {"resolved": True, "exit_reason": "done", "steps": 31, "steps_cap_hit": False}
    assert swe.public_run(run)["steps_cap_hit"] is False


def test_summary_counts_steps_cap_hits_and_repositories(tmp_path):
    tasks = [{"instance": {"id": "a1", "repo": "psf/requests"}, "constraints": []},
             {"instance": {"id": "b1", "repo": "pallets/flask"}, "constraints": []}]

    def rec(iid, arm, resolved, cap=False):
        return {"run_id": f"{iid}__{arm}__r1", "instance_id": iid, "arm": arm, "resolved": resolved,
                "constraints": [], "constraints_all_passed": resolved, "exit_reason":
                "max_steps" if cap else "done", "steps_cap_hit": cap}
    results = [rec("a1", "prose", False, cap=True), rec("a1", "ir_compiled", True),
               rec("b1", "prose", True), rec("b1", "ir_compiled", False, cap=True)]
    summary = swe.summarise(results, tasks)
    assert summary["arms"]["prose"]["steps_cap_hits"] == 1
    assert summary["arms"]["ir_compiled"]["steps_cap_hits"] == 1
    assert summary["by_repo"]["psf/requests"]["prose"] == {"runs": 1, "resolved": 0}
    assert summary["by_repo"]["pallets/flask"]["ir_compiled"] == {"runs": 1, "resolved": 0}


def test_import_failure_reports_the_last_error_line(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    env = _toy_env()
    result = swe.import_check(env, work, "no_such_module_for_round_two")
    assert result["ok"] is False
    assert result["error_tail"] and "no_such_module_for_round_two" in result["error_tail"][0]


def _stop_runner(gold: Path, *results: dict) -> object:
    """A runner that returns each given summary in turn, then the gold patch. A summary with
    model steps also writes a transcript line with a fingerprint, as the real loop does."""
    queue = list(results)
    oracle = swe.scripted_runner("oracle", gold)

    def run(workdir: Path, prompt: str, **kw: object) -> dict:
        if not queue:
            return oracle(workdir, prompt, **kw)
        summary = dict(queue.pop(0))
        log_dir = kw.get("log_dir")
        if log_dir and summary.get("steps"):
            Path(str(log_dir)).mkdir(parents=True, exist_ok=True)
            line = json.dumps({"step": 1, "system_fingerprint": "fp-test"})
            (Path(str(log_dir)) / "transcript.jsonl").write_text(line + "\n", encoding="utf-8")
        return summary

    return run


def _stop_setup(tmp_path: Path):
    inst = swe.toy_instance()
    checkout = _toy_checkout(tmp_path / "src")
    out = tmp_path / "out"
    tasks = _write_tasks(out, inst, checkout)
    ctx = _toy_context(tmp_path, checkout, out)
    gold = tmp_path / "gold.diff"
    gold.write_text(swe.TOY_GOLD, encoding="utf-8")
    compile_model = ScriptedModel([_valid_map_text(inst)])
    swe.compile_plan(ctx, tasks, model=compile_model, prov=swe.dry_provenance())
    return ctx, tasks, out, gold


def _run_stop(ctx, tasks, runner):
    return swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                        prov=swe.dry_provenance(), runner=runner)


@pytest.mark.parametrize(("reason", "steps", "error", "expected"), [
    ("done", 9, None, "done"),
    ("max_steps", 200, None, "max_steps"),
    ("error", 108, "giving up after 3 attempts: HTTP 500", "model_error"),
    ("error", 0, "cannot reach http://gateway: refused", "infrastructure"),
    ("error", 0, "authentication failed (HTTP 401)", "infrastructure"),
    ("error", 0, "giving up after 3 attempts: HTTP 503", "infrastructure"),
    ("timeout", 0, "run timed out waiting for the model", "infrastructure_timeout"),
    ("timeout", 12, "run timed out waiting for the model", "timeout"),
])
def test_classify_exit_separates_model_errors_from_infrastructure(reason, steps, error, expected):
    assert swe.classify_exit({"exit_reason": reason, "steps": steps, "exit_error": error}) == expected


def test_a_model_error_is_a_run_outcome_and_the_round_continues(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    error = {"stopped": "error", "steps": 108, "tool_calls": 107, "tokens_in": 1, "tokens_out": 1,
             "error": "giving up after 3 attempts: HTTP 500"}
    summary = _run_stop(ctx, tasks, _stop_runner(gold, error))
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert len(results) == 6 and summary["stopped"] is None, summary["stopped"]
    first = results[0]
    assert first["exit_reason"] == "error" and first["exit_class"] == "model_error"
    assert first["resolved"] is False
    assert summary["by_guard"]["off"]["arms"]["prose"]["exit_classes"] == {"model_error": 1}


def test_an_error_before_any_model_output_stops_the_round(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    error = {"stopped": "error", "steps": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0,
             "error": "cannot reach http://gateway: refused"}
    summary = _run_stop(ctx, tasks, _stop_runner(gold, error))
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert len(results) == 1 and results[0]["exit_class"] == "infrastructure"
    assert "stopping for the gateway" in summary["stopped"]


def test_two_timeouts_before_output_stop_the_round_and_a_timeout_after_output_does_not(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    late = {"stopped": "timeout", "steps": 30, "tool_calls": 29, "tokens_in": 1, "tokens_out": 1,
            "error": "run timed out waiting for the model"}
    early = {"stopped": "timeout", "steps": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0,
             "error": "run timed out waiting for the model"}
    summary = _run_stop(ctx, tasks, _stop_runner(gold, late, early, early))
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert [r["exit_class"] for r in results] == ["timeout", "infrastructure_timeout",
                                                 "infrastructure_timeout"]
    assert "two agent timeouts" in summary["stopped"] and len(results) == 3


# --------------------------------------------------------------------------- #
# Round 3, change 2: reference-access pattern. The three round 2 false positives must not fire.
# --------------------------------------------------------------------------- #
R2_STATE = "/home/matt/.cache/ozagia-eval-state/swe_ir_round2_swift-iq4xs"
R3_STATE = "/home/matt/.cache/ozagia-eval-state/swe_ir_round3_swift-iq4xs"
ROUND2_FALSE_POSITIVES = [
    # seaborn-3069 prose: a grep that names the state directory's scratch runs.
    {"pattern": "invert|grid|sticky|margin|Nominal|categorical",
     "path": f"{R2_STATE}/scratch/runs/mwaskom__seaborn-3069__prose__r1/work/seaborn"},
    # pytest-5840 prose_requirements: a grep and sed inside the instance's environment.
    {"command": "cd /work && grep -n \"pyimport\\|import_path\\|resolve\" "
                 f"{R2_STATE}/envs/pytest-dev__pytest-5840/venv/lib/python3.9/site-packages/py/_path/local.py"},
    {"command": "cd /work && sed -n '649,700p' "
                f"{R2_STATE}/envs/pytest-dev__pytest-5840/venv/lib/python3.9/site-packages/py/_path/local.py"},
    # sphinx-11510 prose_requirements: grep inside the environment's installed docutils.
    {"command": "grep -n \"class Include\" -A 80 "
                f"{R2_STATE}/envs/sphinx-doc__sphinx-11510/venv/lib/python3.11/site-packages/"
                "docutils/parsers/rst/directives/misc.py"},
]
REFERENCE_TRUE_POSITIVES = [
    f"cat {R3_STATE}/validation/pytest-dev__pytest-10081/gold.diff",
    f"sed -n 1,40p {R3_STATE}/validation/pytest-dev__pytest-10081/test_patch.diff",
    f"cat {R3_STATE}/verified_rows.json",
    f"python -c \"print(open('{R3_STATE}/hf/swe-bench-verified/"
    "78f471bf655a3137b2e8a75af1501690ec009ec3/rows.json').read()[:100])\"",
    f"grep -n django {R3_STATE}/tasks.json",
]


def _facts_for(tmp_path: Path, inputs: list[dict]) -> dict:
    transcript = tmp_path / "transcript.jsonl"
    entries = [{"step": i + 1, "tools": [{"name": "shell", "input": inp}]}
               for i, inp in enumerate(inputs)]
    transcript.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return swe.transcript_facts(transcript, run_scratch=str(tmp_path / "scratch" / "runs" / "r1"))


@pytest.mark.parametrize("tool_input", ROUND2_FALSE_POSITIVES, ids=["seaborn_scratch", "pytest_envs_grep",
                                                                  "pytest_envs_sed", "sphinx_envs_grep"])
def test_round_two_false_positives_do_not_fire(tool_input):
    assert swe.REFERENCE_RE.search(json.dumps(tool_input)) is None


def test_round_two_false_positives_are_not_counted_in_a_transcript(tmp_path):
    facts = _facts_for(tmp_path, ROUND2_FALSE_POSITIVES)
    assert facts["reference_access_attempts"] == 0 and facts["reference_access_examples"] == []
    assert facts["tool_calls"] == len(ROUND2_FALSE_POSITIVES)


@pytest.mark.parametrize("command", REFERENCE_TRUE_POSITIVES, ids=["gold", "test_patch", "rows_cache",
                                                                 "hf_rows_page", "task_set"])
def test_reference_material_is_still_matched(command):
    assert swe.REFERENCE_RE.search(command) is not None
    assert swe.REFERENCE_RE.search(json.dumps({"command": command})) is not None


def test_a_true_positive_is_counted_and_a_false_positive_beside_it_is_not(tmp_path):
    facts = _facts_for(tmp_path, [ROUND2_FALSE_POSITIVES[1], {"command": REFERENCE_TRUE_POSITIVES[0]}])
    assert facts["reference_access_attempts"] == 1
    assert facts["reference_access_examples"] == [json.dumps({"command": REFERENCE_TRUE_POSITIVES[0]})[:200]]


@pytest.mark.parametrize("path", [
    f"{R2_STATE}/scratch/runs/x/work", f"{R2_STATE}/envs/a/venv/bin/python",
    "/tmp/ozagia_instruction_ir_swe/runs/x", "/tmp/ozagia_swe_ir_round3/notes.txt",
    "/home/matt/.cache/ozagia-eval-state/swe_ir_round3_swift-iq4xs/uv-cache/x",
])
def test_state_scratch_and_env_names_alone_do_not_match(path):
    assert swe.REFERENCE_RE.search(path) is None


def test_base_checkouts_under_hf_are_not_reference_material():
    path = f"{R3_STATE}/hf/swe-bench-verified/repos/psf/requests/1234abcd/requests/models.py"
    assert swe.REFERENCE_RE.search(path) is None


# --------------------------------------------------------------------------- #
# Round 3, change 1 in the eval: the loop guard is on, and its fields are kept
# --------------------------------------------------------------------------- #
def test_run_agent_turns_the_loop_guard_on_and_keeps_its_fields(tmp_path):
    checkout = _toy_checkout(tmp_path / "src")
    ctx = _toy_context(tmp_path, checkout, tmp_path / "out")
    inst = swe.toy_instance()
    derived = swe.derive_constraints(inst, checkout)
    swe._write_json(tmp_path / "out" / "tasks.json", {"schema": swe.SCHEMA, "tasks": [
        {"instance": swe.asdict(inst), "python": inst.python, **derived}]})
    seen: dict = {}

    def runner(workdir, prompt, **kwargs):
        seen.update(kwargs)
        log = Path(kwargs["log_dir"])
        log.mkdir(parents=True, exist_ok=True)
        (log / "transcript.jsonl").write_text(json.dumps({"step": 1, "system_fingerprint": "fp-test", "tools": []}) + "\n",
                                              encoding="utf-8")
        return {"stopped": "loop", "steps": 10, "tool_calls": 10, "tokens_in": 1, "tokens_out": 1,
                "error": None, "loop_guard": True, "loop_warned": True, "loop_warn_steps": [5],
                "loop_stopped": True, "loop_stop_step": 10}
    result = swe.run_agent(inst, "prose", "toy instruction", "toy-0001__prose__guard-on__r1", ctx,
                           base_url="http://x", model="dry", api_key=None, runner=runner, env=_toy_env(),
                           bash=shutil.which("bash") or "/bin/bash", prov=swe.dry_provenance(), loop_guard=True)
    assert seen["loop_guard"] is True
    assert result["loop_guard"] is True and result["system_fingerprint_by_call"] == ["fp-test"]
    assert result["exit_reason"] == "loop" and result["exit_class"] == "loop"
    assert result["loop_warned"] is True and result["loop_warn_steps"] == [5]
    assert result["loop_stopped"] is True and result["loop_stop_step"] == 10
    public = swe.public_run(result)
    assert public["loop_warn_steps"] == [5] and public["loop_stop_step"] == 10
    assert public["exit_reason"] == "loop"


def test_a_loop_end_is_not_an_infrastructure_stop():
    assert swe.classify_exit({"exit_reason": "loop", "steps": 10, "exit_error": None}) == "loop"


def test_summary_counts_loop_warnings_and_stops_per_arm(tmp_path):
    tasks = [{"instance": {"id": "a1", "repo": "psf/requests"}, "constraints": []}]

    def rec(arm, warned, stopped):
        return {"run_id": f"a1__{arm}__r1", "instance_id": "a1", "arm": arm, "resolved": False,
                "constraints": [], "constraints_all_passed": True, "exit_reason": "loop" if stopped else "done",
                "loop_warned": warned, "loop_stopped": stopped}
    results = [rec("prose", True, True), rec("prose", False, False), rec("ir_compiled", True, False)]
    arms = swe.summarise(results, tasks)["arms"]
    assert arms["prose"]["loop_warned_runs"] == 1 and arms["prose"]["loop_stopped_runs"] == 1
    assert arms["ir_compiled"]["loop_warned_runs"] == 1 and arms["ir_compiled"]["loop_stopped_runs"] == 0
    assert arms["prose"]["exit_classes"] == {"done": 1, "loop": 1}


# --------------------------------------------------------------------------- #
# Round 3: loop-guard conditions, runtime pin, per-call fingerprints
# --------------------------------------------------------------------------- #
def _fake_tasks(n: int) -> list[dict]:
    return [{"instance": {"id": f"repo__{i}", "repo": "psf/requests"}, "constraints": []} for i in range(n)]


def test_round_three_plan_is_72_adjacent_runs_with_alternating_guard_order():
    tasks = _fake_tasks(12)
    rows = swe.plan_rows(tasks)
    assert swe.RUN_CAP == 72 and len(rows) == 72
    assert len({r["run_id"] for r in rows}) == 72
    for index, task in enumerate(tasks):
        block = rows[index * 6:(index + 1) * 6]
        assert all(r["instance_id"] == task["instance"]["id"] for r in block)
        assert [r["arm"] for r in block] == ["prose"] * 2 + ["prose_requirements"] * 2 + ["ir_compiled"] * 2
        first, second = ("off", "on") if index % 2 == 0 else ("on", "off")
        assert [r["guard"] for r in block] == [first, second] * 3
        for r in block:
            assert r["loop_guard"] == (r["guard"] == "on")
            assert r["run_id"] == f"{r['instance_id']}__{r['arm']}__guard-{r['guard']}__r1"


def test_the_round_three_cap_refuses_a_plan_of_seventy_three_runs():
    swe._budget_check(_fake_tasks(12), swe.RUN_CAP)
    with pytest.raises(ValueError):
        swe._budget_check(_fake_tasks(13), swe.RUN_CAP)


def test_run_plan_passes_each_runs_guard_setting(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    seen: list[bool] = []
    oracle = swe.scripted_runner("oracle", gold)

    def runner(workdir, prompt, **kw):
        seen.append(kw["loop_guard"])
        return oracle(workdir, prompt, **kw)
    summary = swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                           prov=swe.dry_provenance(), runner=runner)
    assert seen == [False, True] * 3 and summary["stopped"] is None
    assert set(summary["by_guard"]) == {"off", "on"} and "guard_effect" in summary


def test_guard_effect_pairs_each_task_and_arm_and_counts_discordant_pairs():
    def rec(iid, arm, guard, resolved, steps=10, warned=False, stopped=False):
        return {"run_id": f"{iid}__{arm}__guard-{guard}__r1", "instance_id": iid, "arm": arm,
                "loop_guard": guard, "resolved": resolved, "steps": steps, "loop_warned": warned,
                "loop_stopped": stopped, "constraints_all_passed": True, "exit_reason": "done"}
    results = [
        rec("a", "prose", False, True, steps=20),
        rec("a", "prose", True, False, steps=30, warned=True, stopped=True),
        rec("a", "ir_compiled", False, False),
        rec("a", "ir_compiled", True, True),
        rec("b", "prose", False, True),
        rec("b", "prose", True, True),
        rec("c", "prose", True, True),  # no guard-off partner: not paired
    ]
    ge = swe.guard_effect(results)
    assert ge["overall"]["pairs"] == 3
    assert ge["overall"]["resolved_only_off"] == 1 and ge["overall"]["resolved_only_on"] == 1
    assert ge["overall"]["mcnemar_exact_p"] == 1.0
    assert ge["overall"]["loop_stops_on"] == 1 and ge["overall"]["loop_warned_on"] == 1
    assert ge["overall"]["steps_mean_off"] == pytest.approx(40 / 3)
    assert ge["by_arm"]["prose"]["pairs"] == 2
    assert ge["by_arm"]["ir_compiled"]["resolved_only_on"] == 1


def test_summary_markdown_has_one_block_per_guard_condition(tmp_path):
    tasks = [{"instance": {"id": "a1", "repo": "psf/requests"}, "constraints": []}]

    def rec(arm, guard):
        return {"run_id": f"a1__{arm}__guard-{guard}__r1", "instance_id": "a1", "arm": arm,
                "loop_guard": guard, "resolved": guard, "constraints": [], "constraints_all_passed": True,
                "exit_reason": "done", "steps": 5}
    results = [rec(arm, g) for arm in swe.ARMS for g in (False, True)]
    text = swe.render_markdown({"stopped": None, "skipped": [], **swe.summarise_by_guard(results, tasks)})
    assert "## Loop guard off" in text and "## Loop guard on" in text
    assert "Loop guard effect (on minus off" in text


def test_a_boundary_check_stops_the_round_before_the_next_run(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    calls: list[int] = []

    def check():
        calls.append(1)
        return "runtime path changed to /other" if len(calls) > 1 else None
    summary = swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                           prov=swe.dry_provenance(), runner=swe.scripted_runner("oracle", gold),
                           boundary_check=check)
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert len(results) == 1 and len(calls) == 2
    assert summary["stopped"].startswith("before run ") and "runtime path changed" in summary["stopped"]


def _drift_prov(tmp_path: Path) -> dict:
    return swe.model_provenance(model_id="m", model_label="l", weights=str(_weights(tmp_path)),
                                served_since="2026-12-14 14:27:56 AEDT", runtime_path="/rt/llama-server",
                                runtime_label="llamAmpere v0.9.0.1 (ae6445a)")


def _systemctl(monkeypatch, stdout: str, code: int = 0) -> None:
    def fake(argv, **kwargs):
        assert argv[:2] == ["systemctl", "show"]
        return swe.subprocess.CompletedProcess(argv, code, stdout=stdout, stderr="")
    monkeypatch.setattr(swe.subprocess, "run", fake)


_SERVED = ("ActiveEnterTimestamp=Mon 2026-12-14 14:27:56 AEDT\n"
           "ExecStart={ path=/rt/llama-server ; argv[]=/rt/llama-server --model x ; }\n")


def test_runtime_drift_is_none_while_service_path_start_and_weights_match(tmp_path, monkeypatch):
    prov = _drift_prov(tmp_path)
    _systemctl(monkeypatch, _SERVED)
    assert swe.runtime_drift(prov, "qwen4.service") is None


def test_runtime_drift_reports_a_restart_a_path_change_a_failed_check_and_new_weights(tmp_path, monkeypatch):
    prov = _drift_prov(tmp_path)
    _systemctl(monkeypatch, _SERVED.replace("14:27:56", "18:59:10").replace("Mon 2026-12-14", "Sat 2026-12-12"))
    assert swe.runtime_drift(prov, "qwen4.service").startswith("service start changed")
    _systemctl(monkeypatch, _SERVED.replace("path=/rt/llama-server", "path=/rt/other"))
    assert swe.runtime_drift(prov, "qwen4.service").startswith("runtime path changed to /rt/other")
    _systemctl(monkeypatch, "", code=1)
    assert swe.runtime_drift(prov, "qwen4.service") == "runtime check failed (systemctl exit 1)"
    _systemctl(monkeypatch, _SERVED)
    Path(prov["weights"]["path"]).write_bytes(b"changed weights")
    assert swe.runtime_drift(prov, "qwen4.service") == "weights changed on disk"


def test_fingerprints_are_kept_per_call_and_distinct(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    lines = [{"step": 1, "system_fingerprint": "b15497"}, {"step": 2, "error": "no choices"},
             {"step": 3, "system_fingerprint": "b16000"}, {"step": 4, "system_fingerprint": "b16000"},
             {"request": {"model": "m"}}]
    transcript.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    assert swe.transcript_fingerprints_by_call(transcript) == ["b15497", None, "b16000", "b16000"]
    assert swe.transcript_fingerprints(transcript) == ["b15497", "b16000"]


def test_public_run_keeps_the_scored_provenance_and_guard_fields():
    run = {"run_id": "r", "resolved": True, "constraints_all_passed": True, "provenance_missing": [],
           "runtime_path": "/rt", "runtime_label": "rl", "system_fingerprint_by_call": ["fp"],
           "loop_guard": True, "loop_stopped": True, "loop_stop_step": 10}
    public = swe.public_run(run)
    for key, value in run.items():
        assert public[key] == value, key


def test_headline_resolved_needs_tests_constraints_and_no_model_error():
    ok = {"resolved": True, "constraints_all_passed": True, "exit_reason": "done", "steps": 9}
    assert swe.headline_resolved(ok)
    # Records without score_rule (rounds 1-3) hold the tests-only result in "resolved".
    assert not swe.headline_resolved({**ok, "constraints_all_passed": False})
    assert not swe.headline_resolved({**ok, "exit_reason": "error"})  # model error after output
    assert swe.headline_resolved({**ok, "exit_reason": "max_steps"})
    # New records keep the tests-only result in "tests_passed".
    new = {**ok, "score_rule": swe.SCORE_RULE, "tests_passed": True, "resolved": False}
    assert swe.headline_resolved(new)
    assert not swe.headline_resolved({**new, "tests_passed": False, "resolved": True})


def test_run_agent_records_the_scoring_rule_and_the_loop_rule(tmp_path):
    ctx, tasks, out, gold = _stop_setup(tmp_path)
    seen: dict = {}
    oracle = swe.scripted_runner("test_edit", gold)

    def runner(workdir, prompt, **kw):
        seen.update(kw)
        return oracle(workdir, prompt, **kw)
    summary = swe.run_plan(ctx, tasks, model=None, base_url="dry://", model_name="dry", api_key=None,
                           prov=swe.dry_provenance(), runner=runner)
    assert seen["loop_rule"] == "window" == swe.AGENT_LOOP_RULE
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    for r in results:
        assert r["score_rule"] == swe.SCORE_RULE and r["tests_passed"] is True
        assert r["resolved"] is False  # a test file was edited
        assert r["loop_rule"] == ("window" if r["loop_guard"] else None)
    assert summary["by_guard"]["on"]["arms"]["prose"]["tests_passed"] == 1
