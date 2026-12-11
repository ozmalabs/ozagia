"""Instruction-IR I1b: constraint checkers, the constrained Exercism arms, InFoBench mapping and
scoring, and dry mode. Everything here runs offline. No test calls the model or the network.

The live paths are exercised with a fake runner and a fake compile model. Dry mode is checked by
making the live model raise if it is ever called.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.eval import instruction_ir_i1b as b

FIXTURES = Path(__file__).parent / "fixtures" / "instruction_ir_i1b"
SYNTHETIC = FIXTURES / "infobench_synthetic.jsonl"


def _tree(src: str) -> ast.Module:
    return ast.parse(src)


# --------------------------------------------------------------------------- #
# Constraint checkers: each kind with a passing and a failing example
# --------------------------------------------------------------------------- #
STUB = "def f(a, b):\n    return a\n\n\nclass C:\n    def m(self, x):\n        return x\n"


def test_api_kept_passes_when_parameter_names_change_but_arity_does_not():
    sol = "def f(x, y):\n    return x\n\n\nclass C:\n    def m(self, z):\n        return z\n"
    assert b.check_constraint({"kind": "api_kept"}, STUB, sol) == []


def test_api_kept_fails_on_missing_function_and_arity_change():
    missing = "class C:\n    def m(self, x):\n        return x\n"
    assert b.check_constraint({"kind": "api_kept"}, STUB, missing) == ["f is missing"]
    changed = "def f(a):\n    return a\n\n\nclass C:\n    def m(self, x):\n        return x\n"
    assert b.check_constraint({"kind": "api_kept"}, STUB, changed) == [
        "f has a different number of parameters"]


def test_api_kept_fails_on_missing_method_and_respects_names_and_methods_options():
    no_method = "def f(a, b):\n    return a\n\n\nclass C:\n    pass\n"
    assert b.check_constraint({"kind": "api_kept"}, STUB, no_method) == ["C.m is missing"]
    # Names restrict the check to the listed functions.
    assert b.check_constraint({"kind": "api_kept", "names": ["f"]}, STUB, no_method) == []
    # With methods false, only the class must exist.
    assert b.check_constraint({"kind": "api_kept", "methods": False}, STUB, no_method) == []


def test_stdlib_only_passes_on_standard_library_and_fails_on_third_party_or_relative():
    assert b.check_constraint({"kind": "stdlib_only"}, STUB,
                              "import json\nfrom collections import deque\n") == []
    problems = b.check_constraint({"kind": "stdlib_only"}, STUB, "import requests\n")
    assert problems and "requests" in problems[0]
    assert b.check_constraint({"kind": "stdlib_only"}, STUB, "from . import x\n")


def test_max_lines_passes_at_the_limit_and_fails_above_it():
    src = "\n".join(["x = 1"] * 5) + "\n"
    assert b.check_constraint({"kind": "max_lines", "n": 5}, STUB, src) == []
    assert b.check_constraint({"kind": "max_lines", "n": 4}, STUB, src) == ["5 lines; the limit is 4"]


def test_no_calls_passes_without_the_name_and_fails_on_a_call():
    names = ["eval", "exec"]
    assert b.check_constraint({"kind": "no_calls", "names": names}, STUB, "x = int('3')\n") == []
    problems = b.check_constraint({"kind": "no_calls", "names": names}, STUB, "y = eval('1')\n")
    assert problems == ["line 1: calls eval"]


def test_no_import_passes_without_the_module_and_fails_when_it_is_imported():
    check = {"kind": "no_import", "module": "re"}
    assert b.check_constraint(check, STUB, "import string\n") == []
    assert b.check_constraint(check, STUB, "import re\n")
    assert b.check_constraint(check, STUB, "from re import match\n")


def test_requires_import_passes_when_imported_and_fails_when_not():
    check = {"kind": "requires_import", "module": "threading"}
    assert b.check_constraint(check, STUB, "import threading\n") == []
    assert b.check_constraint(check, STUB, "import os\n") == ["threading is not imported"]


def test_no_recursion_passes_iterative_code_and_fails_on_direct_or_self_calls():
    iterative = "def f(n):\n    total = 0\n    for i in range(n):\n        total += i\n    return total\n"
    assert b.check_constraint({"kind": "no_recursion"}, STUB, iterative) == []
    direct = "def f(n):\n    return 0 if n == 0 else f(n - 1)\n"
    assert b.check_constraint({"kind": "no_recursion"}, STUB, direct)
    via_self = "class C:\n    def walk(self, n):\n        return self.walk(n - 1) if n else 0\n"
    assert b.check_constraint({"kind": "no_recursion"}, STUB, via_self)


def test_raise_message_passes_long_and_f_string_messages_and_fails_on_short_or_missing():
    check = {"kind": "raise_message", "n": 15}
    ok = ("def f(x):\n    raise ValueError('value is not a positive number')\n"
          "def g(x):\n    raise ValueError(f'value {x} is out of range here')\n")
    assert b.check_constraint(check, STUB, ok) == []
    short = "def f(x):\n    raise ValueError('error!')\n"
    assert b.check_constraint(check, STUB, short)
    bare = "def f(x):\n    raise ValueError\n"
    assert b.check_constraint(check, STUB, bare)
    reraise = "def f(x):\n    try:\n        pass\n    except ValueError:\n        raise\n"
    assert b.check_constraint(check, STUB, reraise) == []


def test_missing_or_unparsable_solution_fails_every_check():
    for check in ({"kind": "api_kept"}, {"kind": "stdlib_only"}, {"kind": "max_lines", "n": 9}):
        assert b.check_constraint(check, STUB, None) == ["solution file is missing"]
        assert b.check_constraint(check, STUB, "def f(:\n")[0].startswith("does not parse")


def test_unknown_check_kind_is_an_error():
    with pytest.raises(ValueError):
        b.check_constraint({"kind": "no_such_check"}, STUB, "x = 1\n")


# --------------------------------------------------------------------------- #
# The ten tasks: specification, and the reference solutions
# --------------------------------------------------------------------------- #
def test_task_specification_is_three_checkable_constraints_per_task():
    assert len(b.TASKS) == 10
    roles = {t["slug"]: t["role"] for t in b.TASKS}
    assert {s for s, r in roles.items() if r == "refactor"} == {"ledger", "markdown", "tree-building"}
    for task in b.TASKS:
        assert 2 <= len(task["constraints"]) <= 3
        for c in task["constraints"]:
            assert c["check"]["kind"] in b.CHECK_KINDS
            assert c["text"].endswith(".")


def test_every_reference_passes_its_tests_and_every_constraint_but_satellite_recursion():
    exercises = b.load_part_a_exercises()
    for task in b.TASKS:
        ex = exercises[task["slug"]]
        stub = (ex.directory / ex.solution).read_text(encoding="utf-8")
        example = (ex.directory / ex.example).read_text(encoding="utf-8")
        rows = b.evaluate_task(task, stub, example)
        failing = [r["id"] for r in rows if not r["passed"]]
        if task["slug"] == "satellite":
            # The reference recurses, which c2 forbids. An iterative solution passes (below).
            assert failing == ["c2"]
        else:
            assert failing == [], (task["slug"], rows)


@pytest.mark.parametrize("slug", [t["slug"] for t in b.TASKS])
def test_reference_passes_the_exercise_tests(slug, tmp_path):
    ex = b.load_part_a_exercises()[slug]
    work = i1.make_workdir(ex, tmp_path / "w")
    shutil.copyfile(ex.directory / ex.example, work / ex.solution)
    assert i1.run_tests(ex, work)["passed"] is True


SATELLITE_ITERATIVE = '''
def tree_from_traversals(preorder, inorder):
    if len(preorder) != len(inorder):
        raise ValueError('traversals must have the same length')
    if set(preorder) != set(inorder):
        raise ValueError('traversals must have the same elements')
    if len(set(preorder)) != len(preorder) != len(set(inorder)):
        raise ValueError('traversals must contain unique items')
    if not preorder:
        return {}
    position = {value: index for index, value in enumerate(inorder)}
    result = None
    stack = [(None, None, 0, len(inorder))]
    next_item = 0
    while stack:
        parent, side, low, high = stack.pop()
        if low >= high:
            node = {}
        else:
            value = preorder[next_item]
            next_item += 1
            mid = position[value]
            node = {'v': value, 'l': {}, 'r': {}}
            stack.append((node, 'r', mid + 1, high))
            stack.append((node, 'l', low, mid))
        if parent is None:
            result = node
        else:
            parent[side] = node
    return result
'''


def test_an_iterative_satellite_solution_passes_tests_and_every_constraint(tmp_path):
    ex = b.load_part_a_exercises()["satellite"]
    work = i1.make_workdir(ex, tmp_path / "w")
    (work / ex.solution).write_text(SATELLITE_ITERATIVE, encoding="utf-8")
    assert i1.run_tests(ex, work)["passed"] is True
    stub = (ex.directory / ex.solution).read_text(encoding="utf-8")
    task = b.TASKS_BY_SLUG["satellite"]
    rows = b.evaluate_task(task, stub, SATELLITE_ITERATIVE)
    assert all(r["passed"] for r in rows), rows


def test_controls_file_records_the_reference_exception(tmp_path):
    controls = b.dry_controls([b.TASKS_BY_SLUG["satellite"], b.TASKS_BY_SLUG["ledger"]], tmp_path)
    ref = {r["exercise"]: r for r in controls["rows"] if r["control"] == "reference"}
    assert ref["ledger"]["constraints_all_passed"] is True
    sat_failing = [c["id"] for c in ref["satellite"]["constraints"] if not c["passed"]]
    assert sat_failing == ["c2"]
    edited = [r for r in controls["rows"] if r["control"] == "test_edited"]
    assert all(not r["scope_ok"] and r["test_file_restored"] for r in edited)


# --------------------------------------------------------------------------- #
# Arms
# --------------------------------------------------------------------------- #
def _exercise(slug: str) -> i1.Exercise:
    return b.load_part_a_exercises()[slug]


def test_prose_and_requirements_arms_carry_the_same_constraint_sentences():
    ex = _exercise("two-bucket")
    texts = b.constraint_texts(b.TASKS_BY_SLUG["two-bucket"])
    prose = b.arm_instruction("prose", ex, texts)
    reqs = b.arm_instruction("prose_requirements", ex, texts)
    for t in texts:
        assert t in prose and t in reqs
    block = reqs.split("Requirements:\n")[1].split("\n\n")[0]
    assert block.splitlines() == ["- " + t for t in texts]
    assert "Requirements:" in reqs and "Requirements:" not in prose
    for arm in (prose, reqs):
        assert arm.startswith(ex.exercise_text)
        assert arm.endswith(ex.scope_sentence)


def test_ir_gold_renders_the_same_requirements_as_prose_requirements():
    ex = _exercise("affine-cipher")
    task = b.TASKS_BY_SLUG["affine-cipher"]
    texts = b.constraint_texts(task)
    gold = b.gold_map(task, ex)
    assert ir.validate_map(gold) == []  # the gold map is valid in strict mode
    gold_texts = i1.compiled_texts(gold)
    assert gold_texts == texts
    assert b.arm_instruction(b.GOLD_ARM, ex, texts) == b.arm_instruction("prose_requirements", ex, texts)


def test_ir_compiled_uses_the_compiled_texts_and_omits_the_block_when_empty():
    ex = _exercise("two-bucket")
    texts = b.constraint_texts(b.TASKS_BY_SLUG["two-bucket"])
    compiled = ["Keep measure with four parameters.", "Use at most eighty lines."]
    text = b.arm_instruction("ir_compiled", ex, texts, compiled)
    assert "Requirements:\n- Keep measure with four parameters.\n- Use at most eighty lines." in text
    assert b.arm_instruction("ir_compiled", ex, texts, []) == ex.exercise_text + "\n\n" + ex.scope_sentence
    with pytest.raises(ValueError):
        b.arm_instruction("ir_compiled", ex, texts, None)


def test_compile_prose_is_the_prose_arm_text():
    ex = _exercise("bank-account")
    texts = b.constraint_texts(b.TASKS_BY_SLUG["bank-account"])
    assert b.compile_prose(ex, texts) == b.arm_instruction("prose", ex, texts)


def test_transcript_facts_flags_reference_access_and_test_runs(tmp_path):
    transcript = tmp_path / "transcript.jsonl"
    rows = [
        {"tools": [{"name": "shell", "input": {"command": "cat /tmp/ozagia_i1b/x/.meta/example.py"}}]},
        {"tools": [{"name": "shell", "input": {"command": "python -m pytest -q x_test.py"}}]},
    ]
    transcript.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    facts = b.transcript_facts_b(transcript, workdir="/tmp/ozagia_ir1_x_nope/work")
    assert facts["tool_calls"] == 2
    assert facts["agent_ran_tests"] is True
    assert facts["reference_access_attempts"] == 1


# --------------------------------------------------------------------------- #
# Part A run, end to end, with a fake runner and a fake compile model
# --------------------------------------------------------------------------- #
class FakeCompileModel:
    """Returns a perfect compile: a map whose acceptance texts are the task's constraints."""

    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.calls = 0

    def describe(self):
        return {"kind": "fake"}

    def complete(self, messages, *, max_tokens, spec):
        self.calls += 1
        acceptance = [{"id": f"a{n}", "criterion": t, "verified_by": [f"k{n}"]}
                      for n, t in enumerate(self.texts, start=1)]
        doc = {"schema": ir.SCHEMA, "id": "fake", "goal": "g",
               "scope": {"write": [], "read_only": [], "forbidden": []},
               "invariants": [], "decisions": [], "acceptance": acceptance,
               "checks": [{"id": f"k{n}", "command": "x"} for n in range(1, len(self.texts) + 1)],
               "questions": [], "rationale": {}}
        return ir.ModelReply(text=json.dumps(doc), prompt_tokens=10, completion_tokens=5,
                             latency_s=0.0, finish_reason="stop")


def oracle_runner(work, instruction, **kwargs):
    """Writes the reference solution of whichever exercise this workdir holds, then stops."""
    for d in sorted(b.EXERCISM_DIR.iterdir()):
        if not d.is_dir():
            continue
        cfg = json.loads((d / ".meta" / "config.json").read_text(encoding="utf-8"))
        test = cfg["files"]["test"][0]
        if (work / test).is_file() and (d / test).read_bytes() == (work / test).read_bytes():
            solution = cfg["files"]["solution"][0]
            (work / solution).write_bytes((d / ".meta" / "example.py").read_bytes())
            break
    log_dir = kwargs.get("log_dir")
    if log_dir:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        (Path(log_dir) / "transcript.jsonl").write_text("", encoding="utf-8")
    return {"stopped": "done", "steps": 1, "tool_calls": 0, "tokens_in": 100,
            "tokens_out": 20, "wall_s": 1.0, "error": None, "tools_by_name": {}}


def test_part_a_end_to_end_with_fakes_records_all_three_arms(tmp_path):
    task = b.TASKS_BY_SLUG["ledger"]
    texts = b.constraint_texts(task)
    model = FakeCompileModel(texts)
    out = tmp_path / "out"
    summary = b.run_part_a(out, [task], list(b.ARMS), model=model, base_url="http://x/v1",
                           model_name="m", api_key=None, scratch=tmp_path / "scratch",
                           runner=oracle_runner)
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert [r["arm"] for r in results] == ["prose", "prose_requirements", "ir_compiled"]
    assert model.calls == 1  # one compile for the one ir_compiled run
    assert all(r["tests_passed"] for r in results)
    assert all(r["constraints_all_passed"] for r in results)
    ir_run = next(r for r in results if r["arm"] == "ir_compiled")
    assert ir_run["compile"]["texts"] == texts
    assert summary["completed_runs"] == 3
    assert (out / "summary.md").is_file()


def test_part_a_refuses_a_plan_over_the_cap(tmp_path):
    with pytest.raises(ValueError):
        b.run_part_a(tmp_path / "o", b.TASKS, list(b.ARMS), model=FakeCompileModel([]),
                     base_url="x", model_name="m", api_key=None, max_runs=29,
                     scratch=tmp_path, runner=oracle_runner)


def test_part_a_plan_has_one_run_per_task_and_arm_in_order():
    plan = b.part_a_plan(b.TASKS, list(b.ARMS))
    assert len(plan) == 30
    assert plan[0]["run_id"] == "ledger__prose__r1"
    assert plan[2]["run_id"] == "ledger__ir_compiled__r1"
    assert len({p["run_id"] for p in plan}) == 30


# --------------------------------------------------------------------------- #
# Part B: InFoBench row mapping, sampling, scoring and the audit
# --------------------------------------------------------------------------- #
def _synthetic_rows():
    return [json.loads(line) for line in SYNTHETIC.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_row_mapping_gives_one_requirement_per_decomposed_question():
    rows = b.validate_rows(_synthetic_rows())
    first = rows[0]
    req = b.gold_requirements(first)
    assert [r["index"] for r in req] == [1, 2, 3]
    assert req[1]["text"] == "Is the letter about a broken boiler?"
    assert req[2]["labels"] == ["Number"]
    assert b.infobench_prose(first) == first["instruction"]
    assert b.infobench_prose(rows[1]).endswith("Ada, 36, teacher.")


def test_validate_rows_rejects_label_mismatch_and_duplicate_ids():
    rows = _synthetic_rows()
    bad = copy.deepcopy(rows)
    bad[0]["question_label"] = [["Content"]]
    with pytest.raises(b.InfobenchError):
        b.validate_rows(bad)
    dup = [rows[0], rows[0]]
    with pytest.raises(b.InfobenchError):
        b.validate_rows(dup)


def test_hard_set_filter_and_seeded_sample_are_deterministic():
    rows = b.validate_rows(_synthetic_rows())
    hard = b.hard_set(rows)
    assert [r["id"] for r in hard] == ["synthetic_hard_1", "synthetic_hard_2"]
    assert [r["id"] for r in b.sample_rows(hard, seed=1, n=2)] == [r["id"] for r in b.sample_rows(hard, seed=1, n=2)]
    with pytest.raises(ValueError):
        b.sample_rows(hard, n=3)


def test_load_infobench_refuses_a_file_that_is_not_the_pinned_one():
    with pytest.raises(b.InfobenchError):
        b.load_infobench(SYNTHETIC)


def _record(row, texts, error=None):
    return {"id": row["id"], "error": error, "map_json_valid": error is None,
            "texts": texts, "prompt_tokens": 1, "completion_tokens": 1, "latency_s": 0.1}


def test_score_infobench_is_lexical_and_reports_matches_and_precision():
    rows = b.validate_rows(_synthetic_rows())
    by_id = {r["id"]: r for r in rows}
    records = [
        _record(rows[0], ["The generated text is a letter about a broken boiler.", "Unrelated topic."]),
        _record(rows[1], []),
    ]
    score = b.score_infobench(records, by_id)
    assert score["gold_requirements"] == 6
    assert score["compiled_texts"] == 2
    assert score["matched"] >= 1
    assert score["maps_with_no_text"] == 1
    assert score["recall"] == score["matched"] / 6
    assert score["precision"] == score["matched"] / 2
    assert "lower bound" in score["primary"]


def test_audit_score_needs_a_class_for_every_requirement_and_reports_rates():
    rows = b.validate_rows(_synthetic_rows())
    by_id = {r["id"]: r for r in rows}
    records = [_record(rows[0], ["Write a letter about a broken boiler in at most 50 words."])]
    classes = {"synthetic_hard_1": {
        "G1": {"class": "captured", "note": ""},
        "G2": {"class": "missed", "note": ""},
        "G3": {"class": "distorted", "note": ""}}}
    score = b.audit_score(classes, records, by_id)
    assert score["counts"] == {"captured": 1, "paraphrased_captured": 0, "missed": 1, "distorted": 1}
    assert score["omission_rate"] == pytest.approx(1 / 3)
    assert score["distortion_rate"] == pytest.approx(1 / 3)
    assert score["audited_recall"] == pytest.approx(1 / 3)
    incomplete = {"synthetic_hard_1": {"G1": {"class": "captured", "note": ""}}}
    with pytest.raises(ValueError):
        b.audit_score(incomplete, records, by_id)
    unknown = {"synthetic_hard_1": {g: {"class": "guessed", "note": ""} for g in ("G1", "G2", "G3")}}
    with pytest.raises(ValueError):
        b.audit_score(unknown, records, by_id)


def test_audit_sheet_hides_scores_and_labels_and_lists_every_requirement():
    rows = b.validate_rows(_synthetic_rows())
    by_id = {r["id"]: r for r in rows}
    records = [_record(rows[0], ["A letter."])]
    sheet = b.audit_sheet(records, by_id, ["synthetic_hard_1"])
    assert "G1. Is the generated text a letter?" in sheet
    assert "C1. A letter." in sheet
    assert "lexical" not in sheet.lower()
    assert "Content" not in sheet  # labels are not shown


def test_infobench_compile_through_the_ledger_counts_one_call_per_row(tmp_path):
    rows = b.validate_rows(_synthetic_rows())[:2]

    class Model:
        def describe(self):
            return {"kind": "fake"}

        def complete(self, messages, *, max_tokens, spec):
            return ir.ModelReply(text=json.dumps({"schema": ir.SCHEMA, "id": "x", "goal": "g",
                                                  "acceptance": [{"id": "a1", "criterion": "c",
                                                                  "verified_by": ["k1"]}],
                                                  "checks": [{"id": "k1", "command": "x"}]}),
                                 latency_s=0.0)

    summary = b.run_infobench(tmp_path / "ib", rows, model=Model(), max_calls=2, backoff_s=0)
    assert summary["compile_calls"] == 2
    assert summary["map_json_valid"] == 2
    with pytest.raises(ValueError):
        b.run_infobench(tmp_path / "ib", rows, model=Model(), max_calls=2, backoff_s=0)


# --------------------------------------------------------------------------- #
# Dry mode: no model call, and the live gates refuse without their switches
# --------------------------------------------------------------------------- #
class _NoCall:
    def complete(self, *args, **kwargs):  # pragma: no cover - reached only if dry mode calls out
        raise AssertionError("dry mode called the model")


@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(ir.LiveModel, "complete", lambda self, *a, **k: (_ for _ in ()).throw(
        AssertionError("dry mode called the model")))


def test_plan_command_writes_thirty_runs_without_calling_the_model(tmp_path, no_model):
    assert b.main(["plan", "--out", str(tmp_path / "plan")]) == 0
    plan = json.loads((tmp_path / "plan" / "plan.json").read_text(encoding="utf-8"))
    assert len(plan["runs"]) == 30 and plan["dry"] is True
    statuses = {r["status"] for r in plan["runs"] if r["arm"] == "ir_compiled"}
    assert statuses == {"needs compile (not run in dry mode)"}


def test_run_without_live_is_dry_and_live_needs_the_env_gate(tmp_path, monkeypatch, no_model):
    monkeypatch.delenv("OZAGIA_EVAL_LIVE", raising=False)
    assert b.main(["run", "--out", str(tmp_path / "a"), "--live"]) == 2
    assert b.main(["run", "--out", str(tmp_path / "b")]) == 0
    assert (tmp_path / "b" / "plan.json").is_file()


def test_ib_compile_without_live_is_dry(tmp_path, monkeypatch, no_model):
    data = str(SYNTHETIC)
    # The fixture is not the pinned file, so the command refuses it.
    assert b.main(["ib-compile", "--data", data, "--out", str(tmp_path / "x")]) == 2
    # With the pinned digest set to the fixture's and a fixture-sized sample, the dry command plans
    # the calls and writes nothing.
    monkeypatch.setattr(b, "IB_FILE_SHA256", hashlib.sha256(SYNTHETIC.read_bytes()).hexdigest())
    monkeypatch.setattr(b, "IB_SAMPLE_SIZE", 2)
    assert b.main(["ib-compile", "--data", data, "--out", str(tmp_path / "y")]) == 0
    assert not (tmp_path / "y").exists()


def test_ib_fetch_refuses_without_the_network_flag(tmp_path):
    assert b.main(["ib-fetch", "--out", str(tmp_path / "f.json")]) == 2
    assert not (tmp_path / "f.json").exists()


def test_fetch_refuses_a_body_that_is_not_the_pinned_file(tmp_path, monkeypatch):
    monkeypatch.setattr(b.hb, "_download", lambda *a, **k: (b"not the file", "u"))
    with pytest.raises(b.InfobenchError):
        b.fetch_infobench(allow_network=True, out_path=tmp_path / "f.json")
    assert not (tmp_path / "f.json").exists()


def test_the_pinned_infobench_identity_and_the_compile_budget_are_as_recorded():
    assert b.IB_REVISION == "cef03a2830944bfb0d201107895ddd0e0e90bf0e"
    assert b.IB_FILE_SHA256 == "66a2ee8d70208a7a879a17f471ba0ffd097b698265ea4796be99a273fdcc6559"
    assert b.IB_LICENSE == "MIT"
    # Part A compiles once per ir_compiled task (10), part B once per sampled instruction.
    assert len(b.TASKS) + b.IB_SAMPLE_SIZE <= b.TOTAL_COMPILE_CAP
