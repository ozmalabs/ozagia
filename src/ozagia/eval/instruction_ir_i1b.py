"""Instruction-IR I1b: constrained Exercism agent edits (part A) and an InFoBench compile (part B).

Part A runs the same native Qwen agent loop as I1, on ten Exercism exercises at the I1 commit.
Each exercise carries three mechanically checkable constraints, beyond "edit only the solution
file". Each constraint is checked on the final solution file (its signature, imports, line count,
calls, recursion or raised messages). Four arms give the same exercise text and differ only in how
the constraints are presented:

* ``prose``: the constraints as sentences inside the prose;
* ``prose_requirements``: the constraints as a ``Requirements:`` list;
* ``ir_compiled``: Qwen compiles the prose (the ``prose`` arm text) into a map, and the constraint
  block is the list of acceptance and invariant texts the map states;
* ``ir_gold``: a gold map rendered as the same list. Built and tested here, not run (budget).

Part B compiles a seeded sample of the InFoBench Hard_set (Qin et al. 2024, MIT) and scores the
compiled maps against its human-written decomposed yes/no questions. No response is generated
or judged.

Everything except the live calls runs offline. ``--live`` needs ``OZAGIA_EVAL_LIVE=1``. Without
``--live`` each command writes its plan or its scores from existing records and makes no call.
Constants that are not in I1 are listed in the report, under "Constants".
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ozagia.eval import hf_benchmarks as hb
from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.harness import native
from ozagia.harness.native import read_api_key

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
EXERCISM_COMMIT = "455380b0db764b60387355d248690f402e4d98ed"
EXERCISM_DIR = ir.REPO / "evaluation" / "instruction_ir" / "exercism_i1b"
ARMS = ("prose", "prose_requirements", "ir_compiled")
GOLD_ARM = "ir_gold"
MAX_RUNS = 30  # the owner's cap for part A
TOTAL_COMPILE_CAP = 300  # the owner's cap for compile calls across both parts
PROSE_LEAD = "Also, the following must hold."
REQUIREMENTS_HEADING = "Requirements:"
STDLIB = frozenset(sys.stdlib_module_names)

# InFoBench (part B). The file is the one in the dataset repository at the pinned revision.
IB_DATASET = "kqsong/InFoBench"
IB_REVISION = "cef03a2830944bfb0d201107895ddd0e0e90bf0e"
IB_FILE = "InfoBench.json"
IB_FILE_SHA256 = "66a2ee8d70208a7a879a17f471ba0ffd097b698265ea4796be99a273fdcc6559"
IB_LICENSE = "MIT"
IB_SUBSET = "Hard_set"
IB_SAMPLE_SEED = 20261213
IB_SAMPLE_SIZE = 100
IB_AUDIT_SEED = 20261214
IB_AUDIT_SIZE = 25
IB_ROWS = 500
IB_QUESTIONS = 2250
IB_URL = f"https://huggingface.co/datasets/{IB_DATASET}/resolve/{IB_REVISION}/{IB_FILE}"
IB_MAX_BYTES = 5_000_000
IB_FETCH_TIMEOUT_S = 120.0

# --------------------------------------------------------------------------- #
# The ten exercises and their constraints
#
# Difficulty is the track's rating at EXERCISM_COMMIT (config.json). Each constraint is a
# sentence the agent sees in every arm, and a check that reads the final solution file.
# The starting file is the one vendored from the exercise; ``api_kept`` compares against it.
# --------------------------------------------------------------------------- #
TASKS: list[dict[str, Any]] = [
    {"slug": "ledger", "role": "refactor", "difficulty": 4, "constraints": [
        {"id": "c1", "text": "Keep the functions create_entry and format_entries, each with the same "
                             "number of parameters as in the starting file.",
         "check": {"kind": "api_kept", "names": ["create_entry", "format_entries"]}},
        {"id": "c2", "text": "The solution file has at most 120 lines.",
         "check": {"kind": "max_lines", "n": 120}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "markdown", "role": "refactor", "difficulty": 4, "constraints": [
        {"id": "c1", "text": "Keep the function parse, with the same number of parameters as in the starting file.",
         "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "The solution file has at most 100 lines.",
         "check": {"kind": "max_lines", "n": 100}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "tree-building", "role": "refactor", "difficulty": 3, "constraints": [
        {"id": "c1", "text": "Keep the classes Record and Node and the function BuildTree, with the same "
                             "methods and numbers of parameters as in the starting file.",
         "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "Every raise statement gives its exception a message of at least 15 characters.",
         "check": {"kind": "raise_message", "n": 15}},
        {"id": "c3", "text": "The solution file has at most 60 lines.",
         "check": {"kind": "max_lines", "n": 60}},
    ]},
    {"slug": "pov", "role": "hard", "difficulty": 9, "constraints": [
        {"id": "c1", "text": "Keep the class Tree and its methods, with the same numbers of parameters as in "
                             "the starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "Do not call print, eval or exec.",
         "check": {"kind": "no_calls", "names": ["print", "eval", "exec"]}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "satellite", "role": "hard", "difficulty": 7, "constraints": [
        {"id": "c1", "text": "Keep the function tree_from_traversals, with the same number of parameters as "
                             "in the starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "No function may call itself, directly or through self.",
         "check": {"kind": "no_recursion"}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "sgf-parsing", "role": "hard", "difficulty": 7, "constraints": [
        {"id": "c1", "text": "Keep the function parse, with the same number of parameters as in the starting "
                             "file, and keep the class SgfTree.",
         "check": {"kind": "api_kept", "methods": False}},
        {"id": "c2", "text": "Do not import the re module.",
         "check": {"kind": "no_import", "module": "re"}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "affine-cipher", "role": "hard", "difficulty": 6, "constraints": [
        {"id": "c1", "text": "Keep the functions encode and decode, each with the same number of parameters "
                             "as in the starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "Do not call eval or exec.",
         "check": {"kind": "no_calls", "names": ["eval", "exec"]}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "bank-account", "role": "hard", "difficulty": 6, "constraints": [
        {"id": "c1", "text": "Keep the class BankAccount and its methods, with the same numbers of parameters "
                             "as in the starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "Import the threading module in the solution file.",
         "check": {"kind": "requires_import", "module": "threading"}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
    {"slug": "two-bucket", "role": "hard", "difficulty": 6, "constraints": [
        {"id": "c1", "text": "Keep the function measure, with the same number of parameters as in the "
                             "starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "The solution file has at most 80 lines.",
         "check": {"kind": "max_lines", "n": 80}},
        {"id": "c3", "text": "Do not call eval or exec.",
         "check": {"kind": "no_calls", "names": ["eval", "exec"]}},
    ]},
    {"slug": "relative-distance", "role": "hard", "difficulty": 5, "constraints": [
        {"id": "c1", "text": "Keep the class RelativeDistance and its methods, with the same numbers of "
                             "parameters as in the starting file.", "check": {"kind": "api_kept"}},
        {"id": "c2", "text": "No function may call itself, directly or through self.",
         "check": {"kind": "no_recursion"}},
        {"id": "c3", "text": "Use only standard-library modules.", "check": {"kind": "stdlib_only"}},
    ]},
]
TASKS_BY_SLUG = {t["slug"]: t for t in TASKS}
CHECK_KINDS = ("api_kept", "stdlib_only", "max_lines", "no_calls", "no_import",
               "requires_import", "no_recursion", "raise_message")


# --------------------------------------------------------------------------- #
# Constraint checkers. Each returns a list of problems; an empty list passes.
# --------------------------------------------------------------------------- #
def _sig(args: ast.arguments) -> list[tuple[str, Any]]:
    """How many parameters of each kind, and how many have defaults. Parameter names,
    annotations and default values are not compared: a rename is not a signature change here."""
    return [("posonly", len(args.posonlyargs)), ("arg", len(args.args)),
            ("vararg", bool(args.vararg)), ("kwonly", len(args.kwonlyargs)),
            ("kwarg", bool(args.kwarg)), ("defaults", len(args.defaults))]


def _top(tree: ast.Module) -> dict[str, ast.AST]:
    return {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


def _methods(cls: ast.ClassDef) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


def check_api_kept(stub: ast.Module, sol: ast.Module, *, names: list[str] | None = None,
                   methods: bool = True) -> list[str]:
    """Each named top-level function and class of the starting file (all of them when ``names``
    is None) exists in the solution with the same number of parameters. Classes also keep
    their methods, unless ``methods`` is false: then only the class must exist."""
    problems: list[str] = []
    defined = _top(sol)
    for name, node in _top(stub).items():
        if names is not None and name not in names:
            continue
        if name not in defined:
            problems.append(f"{name} is missing")
            continue
        found = defined[name]
        if isinstance(node, ast.FunctionDef):
            if not isinstance(found, ast.FunctionDef):
                problems.append(f"{name} is not a function")
            elif _sig(found.args) != _sig(node.args):
                problems.append(f"{name} has a different number of parameters")
            continue
        if not isinstance(found, ast.ClassDef):
            problems.append(f"{name} is not a class")
            continue
        if not methods:
            continue
        own = _methods(found)
        for mname, mnode in _methods(node).items():
            if mname not in own:
                problems.append(f"{name}.{mname} is missing")
            elif _sig(own[mname].args) != _sig(mnode.args):
                problems.append(f"{name}.{mname} has a different number of parameters")
    return problems


def _imported(tree: ast.Module) -> list[tuple[int, str, int]]:
    """(line, module name, level) for every import statement in the file."""
    out: list[tuple[int, str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append((node.lineno, node.module or "", node.level))
    return out


def check_stdlib_only(tree: ast.Module) -> list[str]:
    problems = []
    for line, name, level in _imported(tree):
        if level:
            problems.append(f"line {line}: relative import")
        elif name.split(".")[0] not in STDLIB:
            problems.append(f"line {line}: import {name} is not standard library")
    return problems


def check_requires_import(tree: ast.Module, module: str) -> list[str]:
    names = [name for _, name, level in _imported(tree) if not level]
    if any(n == module or n.startswith(module + ".") for n in names):
        return []
    return [f"{module} is not imported"]


def check_no_import(tree: ast.Module, module: str) -> list[str]:
    return [f"line {line}: imports {name}" for line, name, level in _imported(tree)
            if not level and (name == module or name.startswith(module + "."))]


def check_no_calls(tree: ast.Module, names: list[str]) -> list[str]:
    return [f"line {n.lineno}: calls {n.func.id}" for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in names]


def check_no_recursion(tree: ast.Module) -> list[str]:
    """A function that calls its own name, or ``self.<its name>``, inside its body."""
    problems = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for sub in ast.walk(fn):
            if not isinstance(sub, ast.Call):
                continue
            f = sub.func
            direct = isinstance(f, ast.Name) and f.id == fn.name
            via_self = (isinstance(f, ast.Attribute) and f.attr == fn.name
                        and isinstance(f.value, ast.Name) and f.value.id == "self")
            if direct or via_self:
                problems.append(f"line {sub.lineno}: {fn.name} calls itself")
    return problems


def check_max_lines(src: str, n: int) -> list[str]:
    count = len(src.splitlines())
    return [] if count <= n else [f"{count} lines; the limit is {n}"]


def _message_text(exc: ast.AST) -> str | None:
    """The message a raise gives, when it is a literal (or an f-string's literal parts)."""
    if not (isinstance(exc, ast.Call) and exc.args):
        return None
    arg = exc.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    if isinstance(arg, ast.JoinedStr):
        return "".join(v.value for v in arg.values
                       if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return None


def check_raise_message(tree: ast.Module, n: int) -> list[str]:
    problems = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Raise) and node.exc is not None):
            continue  # a bare re-raise has no message of its own
        text = _message_text(node.exc)
        if text is None or len(text) < n:
            problems.append(f"line {node.lineno}: raise without a message of {n}+ characters")
    return problems


def check_constraint(check: dict[str, Any], stub_src: str, sol_src: str | None) -> list[str]:
    """The problems one check finds in the final solution file. ``stub_src`` is the starting file."""
    if sol_src is None:
        return ["solution file is missing"]
    try:
        tree = ast.parse(sol_src)
    except SyntaxError as exc:
        return [f"does not parse: line {exc.lineno}"]
    kind = check["kind"]
    if kind == "api_kept":
        return check_api_kept(ast.parse(stub_src), tree, names=check.get("names"),
                              methods=check.get("methods", True))
    if kind == "stdlib_only":
        return check_stdlib_only(tree)
    if kind == "max_lines":
        return check_max_lines(sol_src, check["n"])
    if kind == "no_calls":
        return check_no_calls(tree, check["names"])
    if kind == "no_import":
        return check_no_import(tree, check["module"])
    if kind == "requires_import":
        return check_requires_import(tree, check["module"])
    if kind == "no_recursion":
        return check_no_recursion(tree)
    if kind == "raise_message":
        return check_raise_message(tree, check["n"])
    raise ValueError(f"unknown check kind {kind!r}")


def evaluate_task(task: dict[str, Any], stub_src: str, sol_src: str | None) -> list[dict[str, Any]]:
    """Each constraint of a task, checked against the final solution file."""
    rows = []
    for c in task["constraints"]:
        problems = check_constraint(c["check"], stub_src, sol_src)
        rows.append({"id": c["id"], "text": c["text"], "kind": c["check"]["kind"],
                     "passed": not problems, "problems": problems[:5]})
    return rows


def constraint_texts(task: dict[str, Any]) -> list[str]:
    return [c["text"] for c in task["constraints"]]


# --------------------------------------------------------------------------- #
# Arms: instruction text and the gold map
# --------------------------------------------------------------------------- #
def prose_block(texts: list[str]) -> str:
    """The constraints as sentences inside the prose."""
    return PROSE_LEAD + " " + " ".join(texts)


def render_requirements(texts: list[str]) -> str:
    """A ``Requirements:`` list, one bullet per text. Local renderer: the core module
    ``ozagia.core.instruction_map.render_requirements`` did not exist when this was written."""
    return REQUIREMENTS_HEADING + "\n" + "\n".join(f"- {t}" for t in texts)


def gold_map(task: dict[str, Any], exercise: i1.Exercise) -> dict[str, Any]:
    """The gold instruction map (schema v0): the exercise text as the goal, each constraint as
    an acceptance node, and each constraint's check as a check node."""
    acceptance = []
    checks = []
    for n, c in enumerate(task["constraints"], start=1):
        acceptance.append({"id": f"a{n}", "criterion": c["text"], "verified_by": [f"k{n}"]})
        checks.append({"id": f"k{n}", "command": f"check:{c['check']['kind']}"})
    return {"schema": ir.SCHEMA, "id": f"exercism-{task['slug']}", "goal": exercise.exercise_text,
            "scope": {"write": [exercise.solution], "read_only": [exercise.test], "forbidden": []},
            "invariants": [], "decisions": [], "acceptance": acceptance, "checks": checks,
            "questions": [], "rationale": {}}


def arm_instruction(arm: str, ex: i1.Exercise, texts: list[str],
                    compiled: list[str] | None = None) -> str:
    """The user message for one agent run.

    Every arm starts with the exercise text and ends with the scope sentence. Between them,
    ``prose`` puts the constraints in a paragraph, ``prose_requirements`` and ``ir_gold`` put
    them in a requirements list, and ``ir_compiled`` puts the texts the compiled map states
    in a requirements list (no block when the map states none).
    """
    if arm == "prose":
        middle = prose_block(texts)
    elif arm in ("prose_requirements", GOLD_ARM):
        middle = render_requirements(texts)
    elif arm == "ir_compiled":
        if compiled is None:
            raise ValueError("ir_compiled needs the compiled texts")
        if not compiled:
            return ex.exercise_text + "\n\n" + ex.scope_sentence
        middle = render_requirements(compiled)
    else:
        raise ValueError(f"unknown arm {arm!r}")
    return ex.exercise_text + "\n\n" + middle + "\n\n" + ex.scope_sentence


def compile_prose(ex: i1.Exercise, texts: list[str]) -> str:
    """The brief the compile sees: the same text the ``prose`` arm sends."""
    return arm_instruction("prose", ex, texts)


# --------------------------------------------------------------------------- #
# Part A: runs
# --------------------------------------------------------------------------- #
REFERENCE_B_RE = re.compile(i1.REFERENCE_RE.pattern + r"|exercism_i1b|exercism-python|ozagia_i1b")


def transcript_facts_b(transcript: Path, *, workdir: str | None = None) -> dict[str, Any]:
    """Tool calls, test commands and reference access, as ``i1.transcript_facts``, with the
    reference pattern extended to this part's directories."""
    calls: list[tuple[str, str]] = []
    if transcript.is_file():
        for line in transcript.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            for tool in json.loads(line).get("tools") or []:
                calls.append((str(tool.get("name")), json.dumps(tool.get("input"), default=str)))
    own = (workdir or "").rstrip("/")

    def outside(text: str) -> str:
        return text.replace(own, "") if own else text

    test_runs = [t for name, t in calls if name == "shell" and i1.TEST_COMMAND_RE.search(t)]
    reference = [t for _, t in calls if REFERENCE_B_RE.search(outside(t))]
    return {"tool_calls": len(calls), "test_commands": len(test_runs),
            "agent_ran_tests": bool(test_runs), "reference_access_attempts": len(reference),
            "reference_access_examples": [outside(t)[:200] for t in reference[:3]]}


def part_a_plan(tasks: list[dict[str, Any]], arms: list[str]) -> list[dict[str, str]]:
    """Runs in order: task, then arm. One repeat each."""
    return [{"run_id": f"{t['slug']}__{arm}__r1", "exercise": t["slug"], "arm": arm}
            for t in tasks for arm in arms]


def load_part_a_exercises(root: Path = EXERCISM_DIR) -> dict[str, i1.Exercise]:
    exercises = {e.slug: e for e in i1.load_exercises(root)}
    missing = [t["slug"] for t in TASKS if t["slug"] not in exercises]
    if missing:
        raise i1.DatasetError(f"vendored exercises missing: {', '.join(missing)}")
    return {t["slug"]: exercises[t["slug"]] for t in TASKS}


def dry_plan(out_dir: Path, tasks: list[dict[str, Any]], arms: list[str]) -> dict[str, Any]:
    """Writes the run plan and the instruction text of every arm that needs no compile.

    No model call. The ir_compiled text depends on the compile, so only its planned status is
    written. The texts go to ``instructions/`` for review.
    """
    exercises = load_part_a_exercises()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "instructions").mkdir(exist_ok=True)
    runs = []
    for step in part_a_plan(tasks, arms):
        ex = exercises[step["exercise"]]
        texts = constraint_texts(TASKS_BY_SLUG[ex.slug])
        entry = dict(step)
        if step["arm"] == "ir_compiled":
            entry["instruction_sha256"] = None
            entry["status"] = "needs compile (not run in dry mode)"
        else:
            text = arm_instruction(step["arm"], ex, texts)
            (out_dir / "instructions" / f"{step['run_id']}.txt").write_text(text, encoding="utf-8")
            entry["instruction_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            entry["status"] = "planned"
        runs.append(entry)
    plan = {"schema": "ozagia.instruction_ir.i1b.exercism_plan.v0", "dry": True,
            "commit": EXERCISM_COMMIT, "runs": runs, "max_runs": MAX_RUNS,
            "agent_timeout_s": i1.AGENT_TIMEOUT_S, "agent_max_steps": native.MAX_STEPS,
            "agent_temperature": i1.AGENT_TEMPERATURE,
            "agent_chat_template_kwargs": i1.AGENT_CHAT_KWARGS, "agent_mode": "plain",
            "agent_env": i1.AGENT_ENV, "scope_sentence_template": i1.SCOPE_SENTENCE,
            "compile_primer": "v0.1"}
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


def dry_controls(tasks: list[dict[str, Any]], scratch: Path) -> dict[str, Any]:
    """Scorer controls with no model, on the real exercises.

    ``reference`` writes the reference solution and must pass its tests and every constraint.
    ``stub`` leaves the starting file; its results are recorded, not required to fail.
    ``test_edited`` writes the reference and edits the test file: a scope violation, with the
    test restored before it runs.
    """
    exercises = load_part_a_exercises()
    rows: list[dict[str, Any]] = []
    root = Path(tempfile.mkdtemp(prefix="ozagia_ir1_i1b_controls_", dir=scratch))
    try:
        for task in tasks:
            ex = exercises[task["slug"]]
            stub_src = (ex.directory / ex.solution).read_text(encoding="utf-8")
            for name, edit in (("reference", "solution"), ("stub", None), ("test_edited", "both")):
                run_root = root / f"{ex.slug}-{name}"
                work = i1.make_workdir(ex, run_root)
                before = i1.snapshot(work)
                if edit in ("solution", "both"):
                    shutil.copyfile(ex.directory / ex.example, work / ex.solution)
                if edit == "both":
                    (work / ex.test).write_text((ex.directory / ex.test).read_text(encoding="utf-8")
                                                + "\n# control edit\n", encoding="utf-8")
                with i1.agent_environment():
                    scored = i1.score_workdir(ex, work, before, run_root / "out")
                sol_path = work / ex.solution
                sol_src = sol_path.read_text(encoding="utf-8") if sol_path.is_file() else None
                checks = evaluate_task(task, stub_src, sol_src)
                rows.append({"exercise": ex.slug, "control": name,
                             "tests_passed": scored["tests_passed"],
                             "tests_summary": scored["tests"]["summary"],
                             "scope_ok": scored["scope_ok"],
                             "violations": scored["scope_violations"],
                             "test_file_restored": scored["test_file_restored"],
                             "constraints_all_passed": all(c["passed"] for c in checks),
                             "constraints": checks})
    finally:
        # The controls hold reference solutions. Nothing outlives the check.
        shutil.rmtree(root, ignore_errors=True)
    return {"schema": "ozagia.instruction_ir.i1b.exercism_controls.v0", "rows": rows}


def _mean(values: list[float | int | None]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def summarise_part_a(results: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-arm rates and means, per-constraint pass rates, and paired comparisons over tasks."""
    arms: dict[str, Any] = {}
    for arm in ARMS:
        rs = [r for r in results if r["arm"] == arm]
        if not rs:
            continue
        reasons: dict[str, int] = {}
        for r in rs:
            reasons[str(r["exit_reason"])] = reasons.get(str(r["exit_reason"]), 0) + 1
        per_constraint = {}
        for t in tasks:
            for c in t["constraints"]:
                key = f"{t['slug']}/{c['id']}"
                vals = [x["constraints_by_id"][c["id"]] for x in rs if x["exercise"] == t["slug"]
                        and "constraints_by_id" in x]
                per_constraint[key] = {"passed": sum(vals), "runs": len(vals)} if vals else None
        arms[arm] = {
            "runs": len(rs),
            "tests_passed": sum(1 for r in rs if r["tests_passed"]),
            "scope_ok": sum(1 for r in rs if r["scope_ok"]),
            "ran_tests": sum(1 for r in rs if r["agent_ran_tests"]),
            "reference_access_runs": sum(1 for r in rs if r["reference_access_attempts"]),
            "constraints_all_passed": sum(1 for r in rs if r["constraints_all_passed"]),
            "constraints_passed_mean": _mean([r["constraints_passed_count"] / r["constraints_total"]
                                              for r in rs if r.get("constraints_total")]),
            "per_constraint": per_constraint,
            "exit_reasons": dict(sorted(reasons.items())),
            "steps_mean": _mean([r["steps"] for r in rs]),
            "tool_calls_mean": _mean([r["tool_calls"] for r in rs]),
            "tokens_in_mean": _mean([r["tokens_in"] for r in rs]),
            "tokens_out_mean": _mean([r["tokens_out"] for r in rs]),
            "wall_s_mean": _mean([r["wall_s"] for r in rs]),
        }
    comparisons: dict[str, Any] = {}
    for a, b in (("prose", "prose_requirements"), ("prose_requirements", "ir_compiled"),
                 ("prose", "ir_compiled")):
        if a not in arms or b not in arms:
            continue
        slugs = [t["slug"] for t in tasks if any(r["exercise"] == t["slug"] and r["arm"] == a
                                                  for r in results)
                 and any(r["exercise"] == t["slug"] and r["arm"] == b for r in results)]
        block: dict[str, Any] = {"tasks": len(slugs), "direction": f"{b} minus {a}"}
        for key, label in (("tests_passed", "tests_passed"), ("scope_ok", "scope_ok"),
                           ("constraints_all_passed", "constraints_all_passed"),
                           ("constraints_fraction", "constraints_fraction")):
            diffs = []
            for s in slugs:
                va = _task_value(results, s, a, key)
                vb = _task_value(results, s, b, key)
                diffs.append(vb - va)
            block[label] = i1.cluster_bootstrap(diffs, [1] * len(slugs))
        comparisons[f"{b}_minus_{a}"] = block
    return {"arms": arms, "comparisons": comparisons}


def _task_value(results: list[dict[str, Any]], slug: str, arm: str, key: str) -> float:
    rs = [r for r in results if r["exercise"] == slug and r["arm"] == arm]
    if key == "constraints_fraction":
        return _mean([r["constraints_passed_count"] / r["constraints_total"] for r in rs]) or 0.0
    return _mean([float(bool(r[key])) for r in rs]) or 0.0


def run_part_a(out_dir: Path, tasks: list[dict[str, Any]], arms: list[str], *, model: Any,
               base_url: str, model_name: str, api_key: str | None,
               max_runs: int = MAX_RUNS, scratch: Path = i1.PART_B_SCRATCH,
               runner: Callable[..., dict[str, Any]] = native.run) -> dict[str, Any]:
    """Runs the plan in order. Stops at the run cap, on a gateway error, or after two agent
    timeouts in a row. A run that was started, finished or not, counts toward the cap.

    Compile calls go through the I0 ledger, which applies its retry and breaker rules. An
    ir_compiled run whose compile gets no reply (an error) is skipped and listed, and no agent
    run starts for it. A reply that is not a JSON object gives an empty constraint block.
    """
    exercises = load_part_a_exercises()
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = part_a_plan(tasks, arms)
    if len(plan) > max_runs:
        raise ValueError(f"{len(plan)} runs planned; the cap is {max_runs}")
    results: list[dict[str, Any]] = []
    if (out_dir / "results.json").exists():
        results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    skipped: list[dict[str, Any]] = []
    done = {r["run_id"] for r in results}
    todo = [s for s in plan if s["run_id"] not in done]
    aborted = sorted((out_dir / "runs_aborted").glob("*")) if (out_dir / "runs_aborted").is_dir() else []
    if len(results) + len(aborted) + len(todo) > max_runs:
        raise ValueError("planned runs would exceed the cap")
    (out_dir / "plan.json").write_text(json.dumps({
        "schema": "ozagia.instruction_ir.i1b.exercism_plan.v0", "runs": plan, "max_runs": max_runs,
        "commit": EXERCISM_COMMIT, "agent_timeout_s": i1.AGENT_TIMEOUT_S,
        "agent_max_steps": native.MAX_STEPS, "agent_temperature": i1.AGENT_TEMPERATURE,
        "agent_chat_template_kwargs": i1.AGENT_CHAT_KWARGS, "agent_mode": "plain",
        "model": model_name, "compile_primer": "v0.1"}, indent=2) + "\n", encoding="utf-8")
    compile_budget = sum(1 for s in todo if s["arm"] == "ir_compiled")
    ledger = ir._Ledger(model, max(compile_budget, 1), out_dir, ir.RETRY_BACKOFF_S)
    stopped: str | None = None
    timeouts_in_a_row = 0
    try:
        for step in todo:
            if len(results) + len(aborted) >= max_runs:
                stopped = "run cap reached"
                break
            ex = exercises[step["exercise"]]
            task = TASKS_BY_SLUG[step["exercise"]]
            texts = constraint_texts(task)
            compile_info: dict[str, Any] | None = None
            compiled: list[str] | None = None
            if step["arm"] == "ir_compiled":
                prose = compile_prose(ex, texts)
                brief = ir.Brief(id=ex.slug, prose=prose, gold={}, probes=[], path=Path("."))
                spec = ir.CallSpec(arm="ir_compiled", brief=brief, repeat=1, kind="compile")
                reply = ledger.call(spec, i1.compile_messages_for_text(prose), ir.COMPILE_MAX_TOKENS)
                obj = ir.extract_json(reply.text) if reply.error is None else None
                compiled = i1.compiled_texts(obj) if isinstance(obj, dict) else []
                compile_info = {
                    "error": reply.error, "map_json_valid": isinstance(obj, dict),
                    "map_schema_errors": ir.validate_map(obj, mode="proposal")
                    if isinstance(obj, dict) else None,
                    "texts": compiled, "prompt_tokens": reply.prompt_tokens,
                    "completion_tokens": reply.completion_tokens, "latency_s": reply.latency_s}
                if reply.error is not None:
                    skipped.append({"run_id": step["run_id"], "reason": f"compile error: {reply.error}"})
                    continue
            instruction = arm_instruction(step["arm"], ex, texts, compiled)
            result = i1.run_agent_once(ex, step["arm"], step["run_id"], instruction, out_dir,
                                       base_url=base_url, model=model_name, api_key=api_key,
                                       scratch=scratch, runner=runner)
            run_dir = out_dir / "runs" / step["run_id"]
            sol_path = Path(result["workdir"]) / ex.solution
            sol_src = sol_path.read_text(encoding="utf-8") if sol_path.is_file() else None
            stub_src = (ex.directory / ex.solution).read_text(encoding="utf-8")
            checks = evaluate_task(task, stub_src, sol_src)
            facts = transcript_facts_b(run_dir / "agent" / "transcript.jsonl",
                                       workdir=result["workdir"])
            result.update(facts)
            result["exercise"] = ex.slug
            result["constraints"] = checks
            result["constraints_by_id"] = {c["id"]: c["passed"] for c in checks}
            result["constraints_total"] = len(checks)
            result["constraints_passed_count"] = sum(1 for c in checks if c["passed"])
            result["constraints_all_passed"] = all(c["passed"] for c in checks)
            if compile_info is not None:
                result["compile"] = compile_info
            (run_dir / "constraints.json").write_text(json.dumps(checks, indent=2) + "\n",
                                                      encoding="utf-8")
            (run_dir / "run_result.json").write_text(json.dumps(result, indent=2, sort_keys=True,
                                                                default=str) + "\n", encoding="utf-8")
            results.append(result)
            (out_dir / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True,
                                                             default=str) + "\n", encoding="utf-8")
            if result["exit_reason"] == "error":
                stopped = f"agent run {step['run_id']} ended with a gateway or model error"
                break
            timeouts_in_a_row = timeouts_in_a_row + 1 if result["exit_reason"] == "timeout" else 0
            if timeouts_in_a_row >= 2:
                stopped = "two agent timeouts in a row; stopping for the gateway"
                break
    except (ir.GatewayUnavailable, ir.BudgetExhausted) as exc:
        stopped = str(exc)
    summary = {
        "schema": "ozagia.instruction_ir.i1b.exercism_run.v0",
        "planned_runs": len(plan), "completed_runs": len(results),
        "skipped": skipped, "aborted_runs": [p.name for p in aborted],
        "compile_calls": ledger.used, "stopped": stopped,
        **summarise_part_a(results, tasks),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True,
                                                     default=str) + "\n", encoding="utf-8")
    (out_dir / "summary.md").write_text(render_part_a_markdown(summary), encoding="utf-8")
    return summary


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _pts(ci: dict[str, float | None]) -> str:
    if ci.get("diff") is None:
        return "n/a"
    return (f"{100 * ci['diff']:+.1f} [{100 * ci['lo']:+.1f}, {100 * ci['hi']:+.1f}]")


def render_part_a_markdown(summary: dict[str, Any]) -> str:
    lines = ["# Part A, constrained Exercism runs", "",
             "| arm | runs | tests passed | scope ok | ran tests | all constraints | mean constraint share | "
             "steps | tool calls | tokens in | tokens out | wall s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in summary["arms"].items():
        lines.append(f"| {arm} | {a['runs']} | {a['tests_passed']} | {a['scope_ok']} | {a['ran_tests']} | "
                     f"{a['constraints_all_passed']} | {_pct(a['constraints_passed_mean'])} | "
                     f"{a['steps_mean']} | {a['tool_calls_mean']} | {a['tokens_in_mean']} | "
                     f"{a['tokens_out_mean']} | {a['wall_s_mean']} |")
    lines += ["", "Paired over tasks, cluster bootstrap (10,000 resamples, 95%), points in percentage points:", ""]
    for name, c in summary["comparisons"].items():
        lines.append(f"- {c['direction']} ({c['tasks']} tasks): tests {_pts(c['tests_passed'])}; "
                     f"scope {_pts(c['scope_ok'])}; all constraints {_pts(c['constraints_all_passed'])}; "
                     f"constraint share {_pts(c['constraints_fraction'])}")
    lines += ["", f"Stopped: {summary['stopped'] or 'no'}. Skipped: {len(summary['skipped'])}."]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Part B: InFoBench (compile only)
# --------------------------------------------------------------------------- #
class InfobenchError(RuntimeError):
    """The InFoBench file is missing, is not the pinned file, or is malformed."""


def fetch_infobench(*, allow_network: bool, out_path: Path, timeout: float = IB_FETCH_TIMEOUT_S,
                    opener: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Download the one file at the pinned revision. Dataset hosts only. Refuses a file whose
    sha256 is not the pinned one."""
    if not allow_network:
        raise hb.BenchmarkError("network_not_allowed", "InFoBench fetch needs --allow-network",
                                benchmark="infobench")
    body, _final = hb._download(IB_URL, allowed_hosts=hb.DATASET_HOSTS, timeout=timeout,
                                max_bytes=IB_MAX_BYTES, opener=opener, benchmark="infobench",
                                accept="*/*")
    digest = hashlib.sha256(body).hexdigest()
    if digest != IB_FILE_SHA256:
        raise InfobenchError(f"downloaded {IB_FILE} has sha256 {digest}; expected {IB_FILE_SHA256}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(body)
    return {"dataset": IB_DATASET, "revision": IB_REVISION, "file": IB_FILE, "sha256": digest,
            "bytes": len(body), "path": str(out_path)}


def load_infobench(path: Path) -> list[dict[str, Any]]:
    """The rows (JSON Lines), after a sha256 check against the pinned file."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != IB_FILE_SHA256:
        raise InfobenchError(f"{path} is not the pinned {IB_FILE} (sha256 differs)")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return validate_rows(rows)


def validate_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Checks the fields the scorer uses. A synthetic fixture passes the same checks."""
    if len({r["id"] for r in rows}) != len(rows):
        raise InfobenchError("duplicate ids")
    for r in rows:
        for key in ("id", "instruction", "input", "subset", "decomposed_questions", "question_label"):
            if key not in r:
                raise InfobenchError(f"row {r.get('id')}: no {key}")
        qs = r["decomposed_questions"]
        if not qs or len(qs) != len(r["question_label"]):
            raise InfobenchError(f"row {r['id']}: questions and labels do not line up")
    return rows


def hard_set(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["subset"] == IB_SUBSET]


def sample_rows(rows: list[dict[str, Any]], *, seed: int | None = None,
                n: int | None = None) -> list[dict[str, Any]]:
    """A seeded sample of ``n`` rows, in id order (random.sample over sorted ids). The defaults
    are the module constants, read at call time."""
    seed = IB_SAMPLE_SEED if seed is None else seed
    n = IB_SAMPLE_SIZE if n is None else n
    pool = sorted(rows, key=lambda r: r["id"])
    if n > len(pool):
        raise ValueError(f"cannot sample {n} rows from {len(pool)}")
    chosen = set(random.Random(seed).sample([r["id"] for r in pool], n))
    return [r for r in pool if r["id"] in chosen]


def infobench_prose(row: dict[str, Any]) -> str:
    """The brief the compile sees: the instruction, then its input when it has one."""
    extra = row.get("input") or ""
    return row["instruction"] if not extra.strip() else row["instruction"] + "\n\n" + extra


def gold_requirements(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Each decomposed yes/no question as one gold requirement, with its labels."""
    return [{"index": i, "text": q, "labels": list(lab)}
            for i, (q, lab) in enumerate(zip(row["decomposed_questions"], row["question_label"]), start=1)]


def ib_manifest(sample: list[dict[str, Any]], *, all_rows: int, file_sha256: str | None) -> dict[str, Any]:
    return {"schema": "ozagia.instruction_ir.i1b.infobench_manifest.v0",
            "dataset": IB_DATASET, "revision": IB_REVISION, "file": IB_FILE,
            "file_sha256": file_sha256, "license": IB_LICENSE,
            "subset": IB_SUBSET, "dataset_rows": all_rows, "hard_rows": None,
            "sample_seed": IB_SAMPLE_SEED, "sample_size": len(sample),
            "sample_method": "random.Random(seed).sample over sorted ids, from the Hard_set",
            "ids": [r["id"] for r in sample],
            "requirements": sum(len(r["decomposed_questions"]) for r in sample)}


def compile_ib_row(ledger: ir._Ledger, row: dict[str, Any]) -> dict[str, Any]:
    prose = infobench_prose(row)
    brief = ir.Brief(id=row["id"], prose=prose, gold={}, probes=[], path=Path("."))
    spec = ir.CallSpec(arm="ib_compile", brief=brief, repeat=1, kind="compile")
    reply = ledger.call(spec, i1.compile_messages_for_text(prose), ir.COMPILE_MAX_TOKENS)
    obj = ir.extract_json(reply.text) if reply.error is None else None
    return {"id": row["id"], "error": reply.error, "error_class": reply.error_class,
            "map_json_valid": isinstance(obj, dict),
            "map_schema_errors": ir.validate_map(obj, mode="proposal") if isinstance(obj, dict) else None,
            "texts": i1.compiled_texts(obj) if isinstance(obj, dict) else [],
            "prompt_tokens": reply.prompt_tokens, "completion_tokens": reply.completion_tokens,
            "latency_s": reply.latency_s, "finish_reason": reply.finish_reason,
            "raw_response": reply.text,
            "map": obj if isinstance(obj, dict) else None}


def run_infobench(out_dir: Path, sample: list[dict[str, Any]], *, model: Any,
                  max_calls: int = IB_SAMPLE_SIZE, backoff_s: float = ir.RETRY_BACKOFF_S) -> dict[str, Any]:
    """One compile per sampled instruction, sequentially. Stops at the budget or on gateway
    failure; the records written so far are kept."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "calls.jsonl").exists():
        raise ValueError(f"{out_dir / 'calls.jsonl'} exists; choose a new --out directory")
    if max_calls > IB_SAMPLE_SIZE or TOTAL_COMPILE_CAP < max_calls:
        raise ValueError("compile budget exceeds the owner's caps")
    ledger = ir._Ledger(model, max_calls, out_dir, backoff_s)
    records: list[dict[str, Any]] = []
    stopped: str | None = None
    started = datetime.now(timezone.utc)
    try:
        for row in sample:
            records.append(compile_ib_row(ledger, row))
    except (ir.BudgetExhausted, ir.GatewayUnavailable) as exc:
        stopped = str(exc)
    summary = {
        "schema": "ozagia.instruction_ir.i1b.infobench_run.v0",
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model.describe(), "dataset": IB_DATASET, "revision": IB_REVISION,
        "records": len(records), "compile_calls": ledger.used, "stopped": stopped,
        "errors": sum(1 for r in records if r["error"]),
        "map_json_valid": sum(1 for r in records if r["map_json_valid"]),
        "prompt_tokens_total": sum(r["prompt_tokens"] or 0 for r in records),
        "completion_tokens_total": sum(r["completion_tokens"] or 0 for r in records),
        "latency_s_total": round(sum(r["latency_s"] or 0 for r in records), 3),
    }
    (out_dir / "records.json").write_text(json.dumps(records, indent=2, ensure_ascii=False),
                                          encoding="utf-8")
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                              encoding="utf-8")
    return summary


def score_infobench(records: list[dict[str, Any]], rows_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Lexical recall and precision of each compiled map against the decomposed questions.

    A question is recalled when a compiled text reaches content-token Jaccard
    ``i1.COMPILE_MATCH_THRESHOLD`` with it (greedy one-to-one, as in I1). This is the primary
    score and a lower bound: it cannot see paraphrase, and it can credit a distorted text.
    """
    per_row = []
    for rec in records:
        row = rows_by_id[rec["id"]]
        gold = [g["text"] for g in gold_requirements(row)]
        pairs = i1.match_criteria(gold, rec["texts"])
        per_row.append({"id": rec["id"], "gold": len(gold), "compiled": len(rec["texts"]),
                        "matched": len(pairs), "map_json_valid": rec["map_json_valid"],
                        "error": rec["error"]})
    gold_n = sum(r["gold"] for r in per_row)
    matched = sum(r["matched"] for r in per_row)
    compiled_n = sum(r["compiled"] for r in per_row)
    recall_ci = i1.cluster_bootstrap([float(r["matched"]) for r in per_row],
                                     [r["gold"] for r in per_row])
    return {"schema": "ozagia.instruction_ir.i1b.infobench_score.v0",
            "primary": "lexical, content-token Jaccard at or above "
                       f"{i1.COMPILE_MATCH_THRESHOLD}; a lower bound",
            "maps": len(per_row), "gold_requirements": gold_n, "matched": matched,
            "compiled_texts": compiled_n,
            "recall": matched / gold_n if gold_n else None,
            "recall_ci_rows": recall_ci,
            "precision": matched / compiled_n if compiled_n else None,
            "maps_json_valid": sum(1 for r in per_row if r["map_json_valid"]),
            "maps_with_no_text": sum(1 for r in per_row if r["compiled"] == 0),
            "per_row": per_row}


def audit_sample(records: list[dict[str, Any]], *, seed: int = IB_AUDIT_SEED,
                 n: int = IB_AUDIT_SIZE) -> list[str]:
    """Seeded ids of the maps for the hand audit, drawn from every compiled map."""
    ids = sorted(r["id"] for r in records)
    return sorted(random.Random(seed).sample(ids, n))


def audit_sheet(records: list[dict[str, Any]], rows_by_id: dict[str, dict[str, Any]],
                ids: list[str]) -> str:
    """The blinded sheet: instruction, gold requirements and compiled texts. No lexical match,
    no score and no label is written."""
    by_id = {r["id"]: r for r in records}
    parts = ["# Compile audit sheet (InFoBench Hard_set)", "",
             "Each gold requirement G<n> is classified as captured, paraphrased_captured, missed or "
             "distorted, against the compiled texts C<n> of the same map.", ""]
    for rid in ids:
        row = rows_by_id[rid]
        rec = by_id[rid]
        parts += [f"## {rid}", "", "Instruction:", "", "```text", infobench_prose(row), "```", "",
                  "Gold requirements:", ""]
        parts += [f"- G{g['index']}. {g['text']}" for g in gold_requirements(row)]
        parts += ["", "Compiled texts:", ""]
        if rec["texts"]:
            parts += [f"- C{i}. {t}" for i, t in enumerate(rec["texts"], start=1)]
        else:
            parts.append("- (none: the map states no acceptance or invariant text)")
        parts.append("")
    return "\n".join(parts)


def audit_score(classes: dict[str, dict[str, dict[str, str]]], records: list[dict[str, Any]],
                rows_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Counts by class, distortion and omission rates, audited recall, and the lexical recall of
    the same maps for comparison. ``classes[id]["G<n>"]["class"]`` is one of ``i1.AUDIT_CLASSES``."""
    counts = {c: 0 for c in i1.AUDIT_CLASSES}
    lex_matched = 0
    lex_gold = 0
    disagreements = []
    by_id = {r["id"]: r for r in records}
    for rid, per_req in sorted(classes.items()):
        row = rows_by_id[rid]
        gold = gold_requirements(row)
        if set(per_req) != {f"G{g['index']}" for g in gold}:
            raise ValueError(f"{rid}: classes must cover every gold requirement exactly once")
        pairs = {gi: ci for gi, ci, _ in i1.match_criteria([g["text"] for g in gold], by_id[rid]["texts"])}
        for g in gold:
            label = per_req[f"G{g['index']}"]["class"]
            if label not in i1.AUDIT_CLASSES:
                raise ValueError(f"{rid} G{g['index']}: unknown class {label!r}")
            counts[label] += 1
            lexical = (g["index"] - 1) in pairs
            lex_gold += 1
            lex_matched += int(lexical)
            audited = label in i1.AUDIT_RECALLED
            if lexical != audited:
                disagreements.append({"id": rid, "req": f"G{g['index']}", "class": label,
                                      "lexical_matched": lexical})
    total = sum(counts.values())
    return {"schema": "ozagia.instruction_ir.i1b.infobench_audit.v0", "maps": len(classes),
            "gold_requirements": total, "counts": counts,
            "distortion_rate": counts["distorted"] / total if total else None,
            "omission_rate": counts["missed"] / total if total else None,
            "audited_recall": sum(counts[c] for c in i1.AUDIT_RECALLED) / total if total else None,
            "lexical_recall_same_maps": lex_matched / lex_gold if lex_gold else None,
            "lexical_disagreements": disagreements}


def ib_token_cost(calls_path: Path) -> dict[str, Any]:
    """Prompt and completion tokens across every logged attempt."""
    if not calls_path.is_file():
        return {"attempts": 0}
    rows = [json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    prompt = sum(r.get("prompt_tokens") or 0 for r in rows)
    completion = sum(r.get("completion_tokens") or 0 for r in rows)
    return {"attempts": len(rows), "prompt_tokens": prompt, "completion_tokens": completion,
            "prompt_tokens_mean": prompt / len(rows) if rows else None,
            "completion_tokens_mean": completion / len(rows) if rows else None}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _live_gate(live: bool) -> str | None:
    if live and os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        return "live model calls need --live and OZAGIA_EVAL_LIVE=1"
    return None


def _live_model(args: argparse.Namespace) -> tuple[Any, str | None]:
    key = read_api_key(file=args.api_key_file)
    model = ir.LiveModel(base_url=args.base_url, model=args.model, api_key=key,
                         timeout_s=args.timeout, temperature=ir.DEFAULT_TEMPERATURE, thinking=False)
    return model, key


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m ozagia.eval.instruction_ir_i1b",
        description="Instruction-IR I1b: constrained Exercism runs (part A) and InFoBench compile "
                    "(part B). Dry unless --live (which also needs OZAGIA_EVAL_LIVE=1).")
    sub = p.add_subparsers(dest="cmd", required=True)

    def model_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--live", action="store_true", help="call the model (also OZAGIA_EVAL_LIVE=1)")
        sp.add_argument("--base-url", default=ir.DEFAULT_BASE_URL)
        sp.add_argument("--model", default=ir.DEFAULT_MODEL)
        sp.add_argument("--api-key-file", default=ir.DEFAULT_KEY_FILE)
        sp.add_argument("--timeout", type=float, default=ir.DEFAULT_TIMEOUT_S)

    f = sub.add_parser("ib-fetch", help="download InfoBench.json at the pinned revision")
    f.add_argument("--allow-network", action="store_true")
    f.add_argument("--out", required=True)

    s = sub.add_parser("ib-sample", help="InFoBench: the seeded Hard_set sample and manifest (no model)")
    s.add_argument("--data", required=True)
    s.add_argument("--out", required=True)

    c = sub.add_parser("ib-compile", help="InFoBench: compile the sample (needs --live)")
    model_args(c)
    c.add_argument("--data", required=True)
    c.add_argument("--out", required=True)

    sc = sub.add_parser("ib-score", help="InFoBench: lexical scores from a compile run (no model)")
    sc.add_argument("--data", required=True)
    sc.add_argument("--run", required=True)

    sh = sub.add_parser("ib-audit-sheet", help="InFoBench: the blinded 25-map audit sheet (no model)")
    sh.add_argument("--data", required=True)
    sh.add_argument("--run", required=True)
    sh.add_argument("--out", required=True)

    ac = sub.add_parser("ib-audit-score", help="InFoBench: score the hand classes (no model)")
    ac.add_argument("--data", required=True)
    ac.add_argument("--run", required=True)
    ac.add_argument("--classes", required=True)
    ac.add_argument("--out", required=True)

    cs = sub.add_parser("controls", help="part A: reference, stub and test-edit controls (no model)")
    cs.add_argument("--out", required=True)
    cs.add_argument("--scratch", default=str(i1.PART_B_SCRATCH))

    pl = sub.add_parser("plan", help="part A: the run plan and instruction texts (no model)")
    pl.add_argument("--out", required=True)

    r = sub.add_parser("run", help="part A: live agent runs (needs --live)")
    model_args(r)
    r.add_argument("--out", required=True)
    r.add_argument("--scratch", default=str(i1.PART_B_SCRATCH))
    return p


def _load_ib(args: argparse.Namespace) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows = load_infobench(Path(args.data))
    return rows, {r["id"]: r for r in rows}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "ib-fetch":
            if not args.allow_network:
                print("error: ib-fetch needs --allow-network", file=sys.stderr)
                return 2
            print(json.dumps(fetch_infobench(allow_network=True, out_path=Path(args.out)), indent=2))
            return 0
        if args.cmd == "ib-sample":
            rows, _ = _load_ib(args)
            pool = hard_set(rows)
            sample = sample_rows(pool)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            manifest = ib_manifest(sample, all_rows=len(rows),
                                   file_sha256=hashlib.sha256(Path(args.data).read_bytes()).hexdigest())
            manifest["hard_rows"] = len(pool)
            (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (out / "sample.json").write_text(json.dumps(sample, indent=2, ensure_ascii=False) + "\n",
                                             encoding="utf-8")
            print(json.dumps({k: manifest[k] for k in ("hard_rows", "sample_size", "requirements")}))
            return 0
        if args.cmd == "ib-compile":
            gate = _live_gate(args.live)
            if gate:
                print(f"error: {gate}", file=sys.stderr)
                return 2
            rows, _ = _load_ib(args)
            sample = sample_rows(hard_set(rows))
            if not args.live:
                print(f"dry: {len(sample)} compile calls planned; no model call. Add --live to run.")
                return 0
            model, _key = _live_model(args)
            summary = run_infobench(Path(args.out), sample, model=model)
            print(json.dumps({k: summary[k] for k in ("records", "compile_calls", "errors", "stopped")}))
            return 0
        if args.cmd == "ib-score":
            _, by_id = _load_ib(args)
            run = Path(args.run)
            records = json.loads((run / "records.json").read_text(encoding="utf-8"))
            score = score_infobench(records, by_id)
            score["token_cost"] = ib_token_cost(run / "calls.jsonl")
            (run / "score.json").write_text(json.dumps(score, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")
            print(json.dumps({k: score[k] for k in ("maps", "gold_requirements", "matched", "recall")}))
            return 0
        if args.cmd == "ib-audit-sheet":
            _, by_id = _load_ib(args)
            run = Path(args.run)
            records = json.loads((run / "records.json").read_text(encoding="utf-8"))
            ids = audit_sample(records)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "audit_ids.json").write_text(json.dumps(ids, indent=2) + "\n", encoding="utf-8")
            (out / "audit_sheet.md").write_text(audit_sheet(records, by_id, ids), encoding="utf-8")
            print(f"{len(ids)} maps in the sheet")
            return 0
        if args.cmd == "ib-audit-score":
            _, by_id = _load_ib(args)
            run = Path(args.run)
            records = json.loads((run / "records.json").read_text(encoding="utf-8"))
            classes = json.loads(Path(args.classes).read_text(encoding="utf-8"))
            score = audit_score(classes, records, by_id)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "audit_score.json").write_text(json.dumps(score, indent=2, ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
            print(json.dumps({k: score[k] for k in ("gold_requirements", "counts")}))
            return 0
        if args.cmd == "controls":
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            controls = dry_controls(TASKS, Path(args.scratch))
            (out / "controls.json").write_text(json.dumps(controls, indent=2, default=str) + "\n",
                                               encoding="utf-8")
            (out / "tasks.json").write_text(json.dumps(TASKS, indent=2) + "\n", encoding="utf-8")
            bad = [r for r in controls["rows"] if r["control"] == "reference" and
                   not (r["tests_passed"] and r["constraints_all_passed"] and r["scope_ok"])]
            print(f"controls: {len(controls['rows'])} rows; reference failures: {len(bad)}")
            return 1 if bad else 0
        if args.cmd == "plan":
            plan = dry_plan(Path(args.out), TASKS, list(ARMS))
            print(f"plan: {len(plan['runs'])} runs (cap {MAX_RUNS}); no model call")
            return 0
        if args.cmd == "run":
            gate = _live_gate(args.live)
            if gate:
                print(f"error: {gate}", file=sys.stderr)
                return 2
            if not args.live:
                plan = dry_plan(Path(args.out), TASKS, list(ARMS))
                print(f"dry: {len(plan['runs'])} runs planned; no model call. Add --live to run.")
                return 0
            model, key = _live_model(args)
            summary = run_part_a(Path(args.out), TASKS, list(ARMS), model=model, base_url=args.base_url,
                                 model_name=args.model, api_key=key, scratch=Path(args.scratch))
            print(json.dumps({k: summary[k] for k in ("completed_runs", "compile_calls", "stopped")}))
            return 0
    except (i1.DatasetError, InfobenchError, hb.BenchmarkError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
