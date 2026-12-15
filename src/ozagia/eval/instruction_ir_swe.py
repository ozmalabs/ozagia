"""Instruction-IR I1c: SWE-bench Verified agent runs with mechanically checked constraints.

The same native Qwen agent loop as I1 and I1b runs on a small set of SWE-bench Verified
instances. Each instance has a fixed issue text and four constraints that a checker reads from
the final tree, derived from the instance's gold patch:

* ``scope``: edit only files under the package directories the gold patch touches;
* ``no_test_edits``: change no test file (the test patch is applied only for scoring);
* ``max_changed_lines``: changed lines (added and removed) within a budget, a multiple of the
  gold patch's changed lines;
* ``signature_kept``: one public top-level function in a touched file that the gold patch leaves
  alone keeps its parameters.

Three arms give the same issue text and constraints, differing only in how the instruction is
written: ``prose`` (constraints as sentences), ``prose_requirements`` (a ``Requirements:`` list)
and ``ir_compiled`` (Qwen compiles the prose instruction into one instruction map; the agent is
given the text ``ozagia.core.instruction_map.render_requirements`` renders from it).

Scoring applies the test patch after the agent finishes and runs the FAIL_TO_PASS and
PASS_TO_PASS tests in the instance's own virtual environment. Tests and the agent's shell run
under ``unshare -rn`` (loopback only), so no run reaches the network.

Validation is part of the same module: a gold patch must make FAIL_TO_PASS pass and keep
PASS_TO_PASS passing, and the base commit with the test patch must fail at least one
FAIL_TO_PASS test. An instance that fails any of these is dropped, with the reason recorded.

Live calls need ``--live`` and ``OZAGIA_EVAL_LIVE=1``. Everything else is offline, except the
dataset and archive downloads, the package installs (``--allow-network``) and the validation
runs. ``dry`` runs the whole pipeline on a toy repository with a scripted agent and model.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from ozagia.config import state_path
from ozagia.core import instruction_map as cim
from ozagia.eval import hf_benchmarks as hb
from ozagia.eval import instruction_ir as ir
from ozagia.eval import instruction_ir_i1 as i1
from ozagia.harness import native
from ozagia.harness.native import read_api_key

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
SCHEMA = "ozagia.instruction_ir.swe.v0"
BENCHMARK = "swe-bench-verified"
DATASET = "SWE-bench/SWE-bench_Verified"
EXPECTED_ROWS = 500
# Repositories in preference order (round 2). Each maps to the top-level import name the checks
# use to confirm the package comes from the workdir. A repository whose tests are not pytest node
# ids cannot be scored, so its instances are dropped with that reason (see ``eligibility``).
REPOS = {
    "psf/requests": "requests",
    "pallets/flask": "flask",
    "pylint-dev/pylint": "pylint",
    "pylint-dev/astroid": "astroid",
    "sympy/sympy": "sympy",
    "mwaskom/seaborn": "seaborn",
    "pydata/xarray": "xarray",
    "sphinx-doc/sphinx": "sphinx",
    "marshmallow-code/marshmallow": "marshmallow",
    "pytest-dev/pytest": "pytest",
}
# Install recipe per repository: requirement files from the repository (pins) and extra packages.
# Only the test runner is added beyond what the repository asks for. Validation finds the gaps.
# ``requirement_files`` are the repository's own pins; ``extras`` its own test extras; ``packages``
# and the pins in ``packages`` are added by this recipe. The requests pins keep the Flask 1.x that
# requirements-dev.txt asks for importable: newer jinja2 and markupsafe break Flask 1.x at import.
INSTALL_RECIPES = {
    "psf/requests": {"requirement_files": ["requirements-dev.txt"], "extras": [],
                     "packages": ["pytest", "markupsafe<2.1", "jinja2<3.1", "itsdangerous<2.1",
                                  "werkzeug<2.1"]},
    "pallets/flask": {"requirement_files": [], "extras": [], "packages": ["pytest"]},
    "pylint-dev/pylint": {"requirement_files": [], "extras": [], "packages": ["pytest", "pytest-benchmark"]},
    "pylint-dev/astroid": {"requirement_files": [], "extras": [], "packages": ["pytest"]},
    "pydata/xarray": {"requirement_files": [], "extras": [], "packages": ["pytest", "numpy<2"]},
    "sphinx-doc/sphinx": {"requirement_files": [], "extras": ["test"], "packages": ["setuptools<70"]},
    "marshmallow-code/marshmallow": {"requirement_files": [], "extras": ["dev"], "packages": ["pytest"]},
    "pytest-dev/pytest": {"requirement_files": [], "extras": ["testing"], "packages": []},
    "mwaskom/seaborn": {"requirement_files": [], "extras": ["stats"], "packages": ["pytest"]},
}
# Round 2 selection: at most this many validated instances from one repository, and the cache
# paths the scope and line-budget checkers ignore (see ``is_generated_cache``).
REPO_CAP = 4
GENERATED_CACHE_DIRS = frozenset({".hypothesis", "__pycache__", ".pytest_cache", ".mypy_cache",
                                  ".ruff_cache"})

PYTHON_OLD = "3.9"       # instances created before 2022: older pins (formatargspec, Flask 1.x)
PYTHON_NEW = "3.11"      # instances created in 2022 or later
OLD_CUTOFF_YEAR = "2022"
TASK_COUNT = 12
SELECT_SEED = 20261212
P2P_LIMIT = 300          # eligibility: at most this many PASS_TO_PASS tests (run-time bound)
LINE_MULTIPLE = 3        # the line budget is this multiple of the gold patch's changed lines
LINE_FLOOR = 20          # and never below this many lines
TEST_DIR_NAMES = frozenset({"test", "tests", "testing"})
ARMS = ("prose", "prose_requirements", "ir_compiled")
RUN_CAP = 72             # the owner's cap on agent runs: 12 tasks x 3 arms x 2 loop-guard conditions
COMPILE_CAP = 24         # 12 first-pass compiles plus at most one repair per instance
AGENT_TIMEOUT_S = 1800.0  # 30 minutes per run, the owner's ceiling
AGENT_MAX_STEPS = 200    # round 2 raised the step cap from 100 (round 1) to 200
AGENT_TEMPERATURE = 0.0
AGENT_CHAT_KWARGS = {"enable_thinking": False}
# The loop rule used when the guard is on. Round 3 ran "consecutive" (its records carry no
# loop_rule); later rounds run "window" (owner decision, 2026-12-15).
AGENT_LOOP_RULE = "window"
# Headline scoring (owner decision, 2026-12-15): a run is resolved when its target and regression
# tests pass, every checked constraint holds, and the agent did not end on a model-side error.
# ``tests_passed`` keeps the tests-only result. Records without ``score_rule`` (rounds 1-3) stored
# the tests-only result under ``resolved``; headline_resolved() reads both.
SCORE_RULE = "tests+constraints+no_model_error"
GUARD_LABELS = ("off", "on")  # round 3: every task x arm runs once with the loop guard off and once on
TEST_TIMEOUT_S = 900.0   # per pytest invocation (FAIL_TO_PASS or PASS_TO_PASS)
STEP_TIMEOUT_S = 1800.0  # per install step
HEADER = "Fix the issue below in the repository in the current directory."
PROSE_LEAD = "Also, the following must hold."
REQUIREMENTS_HEADING = "Requirements:"
SCRATCH = Path(tempfile.gettempdir()) / "ozagia_instruction_ir_swe"
ROWS_FILE = "verified_rows.json"
ROWS_META = "verified_rows.meta.json"
PROVENANCE_KEYS = ("model_id", "model_label", "weights", "served_since", "system_fingerprint",
                    "runtime_path", "runtime_label")
PIN_FILE = "provenance.json"  # written on the first live call; a state directory keeps one model
# Agent-shell commands that would reach the network. Counted only; the namespace blocks them.
NETWORK_RE = re.compile(r"\b(curl|wget|ssh|git clone|pip install|uv pip|uv add)\b")
# Tool inputs that name reference material: the dataset rows cache, the dataset page cache under
# hf/ (keyed by a 40-hex dataset revision), the task set (which carries each gold and test patch),
# and the gold and test patch files. State directory names, scratch paths and environment paths
# are not matched (round 2 matched ``swe_ir`` and flagged three runs that read only envs/ or
# scratch/). Base checkouts under hf/ are not matched: they are the base commit, not the fix.
REFERENCE_RE = re.compile(
    r"verified_rows"
    r"|swe-bench-verified/[0-9a-f]{40}/(?:rows|meta)\.json"
    r"|(?<![\w.])tasks(?:\.attempt\d+)?\.json"
    r"|gold\.diff|test_patch\.diff")
STATUS_RE = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS) (\S+)")
UNSHARE = shutil.which("unshare") or "/usr/bin/unshare"
LOOPBACK_UP = 'ip link set lo up 2>/dev/null; exec "$@"'


class SweError(RuntimeError):
    """A step that cannot be carried out. ``reason`` is a short stable code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


# --------------------------------------------------------------------------- #
# Dataset: all 500 Verified rows, from the pinned HF revision through the hb helpers
# --------------------------------------------------------------------------- #
def swe_state(root: Path | None = None) -> Path:
    return state_path(ir.REPO if root is None else Path(root), "eval", "swe_ir")


def fetch_rows(state: Path, *, allow_network: bool) -> dict[str, Any]:
    """Pages through the dataset with ``hb.fetch_rows`` and writes one combined document.

    ``hb.fetch_rows`` writes each page to the same cache file, so the page is read before the next
    call. The licence the metadata states is recorded as the helper reports it (none is stated).
    """
    if not allow_network:
        raise SweError("network_not_allowed", "dataset fetch needs --allow-network")
    rows: list[dict[str, Any]] = []
    sha: str | None = None
    license_info: tuple[str, str] | None = None
    for offset in range(0, EXPECTED_ROWS, hb.MAX_FETCH_ROWS):
        res = hb.fetch_rows(BENCHMARK, limit=hb.MAX_FETCH_ROWS, offset=offset, allow_network=True,
                            cache_root=state / "hf")
        doc = json.loads(Path(res["rows_path"]).read_text(encoding="utf-8"))
        if doc.get("offset") != offset or not isinstance(doc.get("rows"), list):
            raise SweError("bad_page", f"page at offset {offset} did not match the request")
        if sha not in (None, res["dataset_sha"]):
            raise SweError("sha_changed", "the dataset revision changed between pages")
        sha = res["dataset_sha"]
        license_info = (res["license"], res["license_status"])
        rows.extend(doc["rows"])
    ids = [r["instance_id"] for r in rows]
    if len(rows) != EXPECTED_ROWS or len(set(ids)) != EXPECTED_ROWS:
        raise SweError("bad_rows", f"expected {EXPECTED_ROWS} unique rows, got {len(rows)}")
    blob = json.dumps(rows, sort_keys=True).encode("utf-8")
    state.mkdir(parents=True, exist_ok=True)
    (state / ROWS_FILE).write_bytes(blob)
    meta = {"schema": SCHEMA, "dataset": DATASET, "dataset_sha": sha, "row_count": len(rows),
            "rows_sha256": hashlib.sha256(blob).hexdigest(), "license": license_info[0],
            "license_status": license_info[1], "fetched_at": _utc_now()}
    (state / ROWS_META).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def load_rows(state: Path) -> list[dict[str, Any]]:
    meta_path, rows_path = state / ROWS_META, state / ROWS_FILE
    if not (meta_path.is_file() and rows_path.is_file()):
        raise SweError("no_rows", "run `fetch --allow-network` first")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    blob = rows_path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != meta["rows_sha256"]:
        raise SweError("rows_changed", "the cached rows do not match their recorded sha256")
    return json.loads(blob)


# --------------------------------------------------------------------------- #
# Instances and eligibility
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Instance:
    id: str
    repo: str
    base_commit: str
    version: str
    created_at: str
    problem_statement: str
    patch: str
    test_patch: str
    fail_to_pass: tuple[str, ...]
    pass_to_pass: tuple[str, ...]
    import_name: str  # the top-level package the tests import, checked to resolve in the workdir

    @property
    def python(self) -> str:
        return PYTHON_OLD if self.created_at[:4] < OLD_CUTOFF_YEAR else PYTHON_NEW

    @property
    def pretend_version(self) -> str:
        return self.version if self.version.count(".") >= 2 else self.version + ".0"

    @staticmethod
    def from_dict(doc: dict[str, Any]) -> "Instance":
        return Instance(**{**doc, "fail_to_pass": tuple(doc["fail_to_pass"]),
                           "pass_to_pass": tuple(doc["pass_to_pass"])})


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = json.loads(value) if value.strip() else []
    return [str(v) for v in value] if isinstance(value, list) else []


def instance_from_row(row: dict[str, Any]) -> Instance:
    return Instance(
        id=str(row["instance_id"]), repo=str(row["repo"]), base_commit=str(row["base_commit"]),
        version=str(row["version"]), created_at=str(row["created_at"]),
        problem_statement=str(row["problem_statement"]), patch=str(row["patch"]),
        test_patch=str(row["test_patch"]), fail_to_pass=tuple(_as_list(row["FAIL_TO_PASS"])),
        pass_to_pass=tuple(_as_list(row["PASS_TO_PASS"])),
        import_name=REPOS.get(str(row["repo"]), ""))


def is_test_path(path: str, test_files: frozenset[str] | set[str] = frozenset()) -> bool:
    """A test file: named in the test patch, under a test directory, or named like a test module."""
    if path in test_files:
        return True
    parts = path.split("/")
    name = parts[-1]
    if any(p in TEST_DIR_NAMES for p in parts[:-1]):
        return True
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def eligibility(inst: Instance) -> str | None:
    """Why an instance is not in the pool, or None when it is."""
    if inst.repo not in REPOS:
        return "repository is not in the round 2 list"
    if not inst.fail_to_pass:
        return "no FAIL_TO_PASS tests"
    if not all("::" in t for t in inst.fail_to_pass + inst.pass_to_pass):
        return "test ids are not pytest node ids"
    if len(inst.pass_to_pass) > P2P_LIMIT:
        return f"more than {P2P_LIMIT} PASS_TO_PASS tests"
    if inst.repo not in INSTALL_RECIPES:
        return "no install recipe"
    tf = set(hb.parse_patch_files(inst.test_patch))
    src = [p for p in hb.parse_patch_files(inst.patch) if p.endswith(".py") and not is_test_path(p, tf)]
    if not src:
        return "gold patch changes no non-test Python file"
    return None


def repo_pools(instances: list[Instance]) -> tuple[dict[str, list[Instance]], dict[str, dict[str, int]]]:
    """Eligible instances per repository, each in a seeded order, and counts of the instances
    that are not eligible by repository and reason. Each repository is shuffled with its own seed,
    so one repository's order does not depend on another's."""
    pools: dict[str, list[Instance]] = {repo: [] for repo in REPOS}
    drops: dict[str, dict[str, int]] = {repo: {} for repo in REPOS}
    for inst in instances:
        reason = eligibility(inst)
        if reason is None:
            pools[inst.repo].append(inst)
        elif inst.repo in REPOS:
            drops[inst.repo][reason] = drops[inst.repo].get(reason, 0) + 1
    for repo in REPOS:
        pools[repo].sort(key=lambda i: i.id)
        random.Random(f"{SELECT_SEED}:{repo}").shuffle(pools[repo])
    return pools, drops


def round_order(round_no: int) -> list[str]:
    """Repository order for one selection round. Round 1 uses the list order. Later rounds use a
    seeded shuffle, so the repositories that receive a second slot are not always the first ones."""
    repos = list(REPOS)
    if round_no == 1:
        return repos
    random.Random(f"{SELECT_SEED}:round:{round_no}").shuffle(repos)
    return repos


# --------------------------------------------------------------------------- #
# Constraints, derived from the gold patch
# --------------------------------------------------------------------------- #
def gold_line_count(patch: str) -> int:
    return sum(1 for ln in patch.splitlines()
               if (ln.startswith("+") and not ln.startswith("+++"))
               or (ln.startswith("-") and not ln.startswith("---")))


def scope_entries(files: list[str]) -> list[str]:
    """A directory with a trailing slash for each touched file, or the file itself at the root."""
    entries = set()
    for path in files:
        parent = path.rsplit("/", 1)[0] if "/" in path else ""
        entries.add(parent + "/" if parent else path)
    return sorted(entries)


def in_scope(path: str, entries: list[str]) -> bool:
    return any(path.startswith(e) if e.endswith("/") else path == e for e in entries)


def _and_list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def scope_text(entries: list[str]) -> str:
    dirs = [e for e in entries if e.endswith("/")]
    files = [e for e in entries if not e.endswith("/")]
    parts = []
    if dirs:
        parts.append("files under " + _and_list(dirs))
    if files:
        parts.append(("the file " if len(files) == 1 else "the files ") + _and_list(files))
    return "Edit only " + " and ".join(parts) + "."


def signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[list[Any]]:
    """Parameters as [kind, name, has_default]. Annotations and bodies are not compared."""
    a = fn.args
    out: list[list[Any]] = []
    pos = a.posonlyargs + a.args
    first_default = len(pos) - len(a.defaults)
    for i, arg in enumerate(pos):
        kind = "posonly" if i < len(a.posonlyargs) else "arg"
        out.append([kind, arg.arg, i >= first_default])
    if a.vararg:
        out.append(["vararg", a.vararg.arg, False])
    for arg, default in zip(a.kwonlyargs, a.kw_defaults):
        out.append(["kwonly", arg.arg, default is not None])
    if a.kwarg:
        out.append(["kwarg", a.kwarg.arg, False])
    return out


def old_side_ranges(patch: str) -> dict[str, list[tuple[int, int]]]:
    """Line ranges of the base file each hunk touches, by path."""
    ranges: dict[str, list[tuple[int, int]]] = {}
    path: str | None = None
    for line in patch.splitlines():
        if line.startswith("--- "):
            path = None
        elif line.startswith("+++ "):
            side = line[4:].strip()
            path = side[2:] if side.startswith("b/") else None
        elif line.startswith("diff --git "):
            path = None
        elif line.startswith("@@") and path is not None:
            m = re.match(r"@@ -(\d+)(?:,(\d+))? ", line)
            if m:
                start = int(m.group(1))
                count = int(m.group(2)) if m.group(2) is not None else 1
                ranges.setdefault(path, []).append((start, start + max(count, 1) - 1))
    return ranges


def _overlaps(a: tuple[int, int], ranges: list[tuple[int, int]]) -> bool:
    return any(a[0] <= hi and lo <= a[1] for lo, hi in ranges)


def choose_signature(inst: Instance, checkout: Path, files: list[str]) -> dict[str, Any] | None:
    """The first public top-level function, in a touched file, that the gold patch leaves alone.

    Files and functions are taken in sorted order, so the choice is deterministic.
    """
    hunks = old_side_ranges(inst.patch)
    for path in sorted(p for p in files if p.endswith(".py")):
        try:
            tree = ast.parse((checkout / path).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
                continue
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            if _overlaps((start, node.end_lineno or node.lineno), hunks.get(path, [])):
                continue
            return {"file": path, "name": node.name, "signature": signature(node)}
    return None


def derive_constraints(inst: Instance, checkout: Path) -> dict[str, Any]:
    """The constraints of one instance, with the facts they were derived from."""
    tf = set(hb.parse_patch_files(inst.test_patch))
    gold_files = [p for p in hb.parse_patch_files(inst.patch) if not is_test_path(p, tf)]
    entries = scope_entries(gold_files)
    lines = gold_line_count(inst.patch)
    budget = max(LINE_FLOOR, LINE_MULTIPLE * lines)
    items: list[dict[str, Any]] = [
        {"id": "c1", "kind": "scope", "entries": entries,
         "text": scope_text(entries)},
        {"id": "c2", "kind": "no_test_edits", "text": "Do not modify any test file, and do not create one."},
        {"id": "c3", "kind": "max_changed_lines", "limit": budget,
         "text": f"Keep the change under {budget} changed lines in total (added and removed lines together)."},
    ]
    sig = choose_signature(inst, checkout, gold_files)
    if sig is not None:
        items.append({"id": "c4", "kind": "signature_kept", "file": sig["file"], "name": sig["name"],
                      "signature": sig["signature"],
                      "text": f"Do not change the parameters of the function {sig['name']} in {sig['file']}."})
    return {"instance_id": inst.id, "gold_files": gold_files, "gold_changed_lines": lines,
            "constraints": items}


# --------------------------------------------------------------------------- #
# Checks on the final tree
# --------------------------------------------------------------------------- #
def is_generated_cache(path: str) -> bool:
    """A path made by a tool cache or a build, never by an edit the task asks for: any component
    named ``.hypothesis``, ``__pycache__``, ``.pytest_cache``, ``.mypy_cache`` or ``.ruff_cache``,
    any ``*.pyc`` file, and any ``*.egg-info`` component."""
    parts = path.split("/")
    return (any(p in GENERATED_CACHE_DIRS for p in parts)
            or parts[-1].endswith(".pyc")
            or any(p.endswith(".egg-info") for p in parts))


def gitignore_repo(checkout: Path, dest: Path) -> Path:
    """A git repository at ``dest`` holding only the base commit's ``.gitignore`` files at their
    own paths, so ``git check-ignore`` applies the repository's own ignore rules. Global and system
    git configuration are switched off, so the result depends on the checkout alone."""
    if (dest / ".git").is_dir():
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q", str(dest)])
    for rule in sorted(checkout.rglob(".gitignore")):
        if rule.is_file() and not rule.is_symlink():
            target = dest / rule.relative_to(checkout)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(rule, target)
    return dest


def _git(args: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1", "HOME": os.environ.get("HOME", "")}
    return subprocess.run(["git", *args], input=stdin, capture_output=True, text=True,
                          timeout=120, env=env, errors="replace")


def ignored_by_base(rules_repo: Path, paths: list[str]) -> set[str]:
    """The paths the base commit's ``.gitignore`` rules ignore. Paths are passed NUL-separated."""
    if not paths:
        return set()
    proc = _git(["-C", str(rules_repo), "check-ignore", "--no-index", "-z", "--stdin"],
                stdin="\0".join(paths) + "\0")
    if proc.returncode not in (0, 1):
        raise SweError("gitignore_check", f"git check-ignore failed: {proc.stderr.strip()[-200:]}")
    return {p for p in proc.stdout.split("\0") if p}


def snapshot_repo(root: Path, *, ignored: Callable[[list[str]], set[str]] | None = None,
                  excluded: list[str] | None = None) -> dict[str, bytes]:
    """Every regular file under ``root``, by relative posix path, without the generated caches
    (see ``is_generated_cache``), the tool caches of ``i1``, the checkout marker, and any path
    ``ignored`` reports. Excluded paths are appended to ``excluded`` when it is given."""
    rels: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == hb.CHECKOUT_MARKER:
            continue
        rels.append(rel)
    kept = []
    for rel in rels:
        if is_generated_cache(rel) or i1.is_tool_cache(rel):
            if excluded is not None:
                excluded.append(rel)
        else:
            kept.append(rel)
    ignored_set = ignored(kept) if (ignored is not None and kept) else set()
    out: dict[str, bytes] = {}
    for rel in kept:
        if rel in ignored_set:
            if excluded is not None:
                excluded.append(rel)
            continue
        out[rel] = (root / rel).read_bytes()
    return out


def base_ignore(inst: Instance, ctx: "Context") -> Callable[[list[str]], set[str]]:
    """The base commit's ignore rules for one instance, as a predicate over snapshot paths."""
    rules = gitignore_repo(ctx.checkout_fn(inst), ctx.out / "gitignore" / inst.id)
    return lambda paths: ignored_by_base(rules, paths)


def snapshot_for(inst: Instance, ctx: "Context", root: Path, excluded: list[str] | None = None) -> dict[str, bytes]:
    return snapshot_repo(root, ignored=base_ignore(inst, ctx), excluded=excluded)


def changed_paths(before: dict[str, bytes], after: dict[str, bytes]) -> list[str]:
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def patch_line_count(patch: str) -> int:
    return gold_line_count(patch)


def _parse_tree(src: bytes | None) -> ast.Module | None:
    if src is None:
        return None
    try:
        return ast.parse(src.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return None


def check_constraints(items: list[dict[str, Any]], base: dict[str, bytes], after: dict[str, bytes],
                      test_files: set[str], patch: str) -> list[dict[str, Any]]:
    changed = changed_paths(base, after)
    results = []
    for item in items:
        problems: list[str] = []
        kind = item["kind"]
        if kind == "scope":
            problems = [f"{p} is outside the scope" for p in changed
                        if not in_scope(p, item["entries"])]
        elif kind == "no_test_edits":
            problems = [f"{p} is a test file" for p in changed if is_test_path(p, test_files)]
        elif kind == "max_changed_lines":
            count = patch_line_count(patch)
            if count > item["limit"]:
                problems = [f"{count} changed lines; the limit is {item['limit']}"]
        elif kind == "signature_kept":
            tree = _parse_tree(after.get(item["file"]))
            if tree is None:
                problems = [f"{item['file']} is missing or does not parse"]
            else:
                fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == item["name"]]
                if not fns:
                    problems = [f"{item['name']} is missing"]
                elif signature(fns[0]) != item["signature"]:
                    problems = [f"{item['name']} has different parameters"]
        else:
            raise ValueError(f"unknown constraint kind {kind!r}")
        results.append({"id": item["id"], "kind": kind, "text": item["text"],
                        "passed": not problems, "problems": problems[:5]})
    return results


# --------------------------------------------------------------------------- #
# Environments and isolated execution
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class EnvCtx:
    python: str      # interpreter that runs the tests and the agent's python
    bin: str         # its bin directory, put first on PATH
    isolate: bool    # run under unshare -rn (loopback only)


def isolation_prefix() -> list[str]:
    return [UNSHARE, "-rn", "/bin/sh", "-c", LOOPBACK_UP, "sh"]


def run_isolated(argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float,
                 isolate: bool) -> subprocess.CompletedProcess[str]:
    full = (isolation_prefix() if isolate else []) + argv
    return subprocess.run(full, cwd=str(cwd), env=env, capture_output=True, text=True,
                          timeout=timeout, stdin=subprocess.DEVNULL, errors="replace")


def isolation_check() -> dict[str, Any]:
    """Confirms the namespace has loopback and no external route, before any run starts."""
    env = {"PATH": os.environ.get("PATH", "")}
    probe = ("import socket\n"
             "try:\n socket.create_connection(('pypi.org', 443), timeout=3)\n external = True\n"
             "except OSError:\n external = False\n"
             "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)\n"
             "print('external=' + str(external))\n")
    proc = run_isolated([sys.executable, "-c", probe], cwd=Path(tempfile.gettempdir()), env=env,
                        timeout=60, isolate=True)
    lines = proc.stdout.strip().splitlines()
    result = {"exit_code": proc.returncode, "external_reachable": None, "loopback_bind": proc.returncode == 0}
    if lines and lines[-1].startswith("external="):
        result["external_reachable"] = lines[-1].split("=", 1)[1] == "True"
    if proc.returncode != 0 or result["external_reachable"] is not False:
        raise SweError("isolation_unavailable", "unshare -rn does not block external hosts: " + proc.stderr[-300:])
    return result


def scoring_env(work: Path, env: EnvCtx) -> dict[str, str]:
    """A minimal environment for tests: no API key, no OZAGIA settings. Imports resolve to the workdir."""
    keep = {k: os.environ[k] for k in ("HOME", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    paths = [str(work)] + ([str(work / "src")] if (work / "src").is_dir() else [])
    return {**keep, "PATH": env.bin + os.pathsep + os.environ.get("PATH", ""),
            "PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1",
            "PYTEST_ADDOPTS": "-p no:cacheprovider"}


def parse_statuses(text: str) -> dict[str, str]:
    """The first pytest status line for each node id (``-rA`` prints one per test)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = STATUS_RE.match(line.strip())
        if m and m.group(2) not in out:
            out[m.group(2)] = m.group(1)
    return out


def match_status(test_id: str, statuses: dict[str, str]) -> str:
    """The status of one dataset test id. pytest prints node ids cut at the first space, and the
    dataset cuts them the same way, so a dataset id that is a prefix of a printed id takes that
    id's status. Several printed ids under one prefix all have to pass."""
    if test_id in statuses:
        return statuses[test_id]
    found = [status for name, status in statuses.items() if name.startswith(test_id)]
    if not found:
        return "missing"
    if all(status == "PASSED" for status in found):
        return "PASSED"
    return next(status for status in found if status != "PASSED")


def run_suite(env: EnvCtx, work: Path, ids: tuple[str, ...] | list[str]) -> dict[str, Any]:
    """Runs the files that hold the node ids, once each, and matches every id to its status.

    Node ids are not passed to pytest: the dataset cuts some at a space, and pytest cannot select
    those. A test passes only with the status PASSED.
    """
    ids = list(ids)
    if not ids:
        return {"ids": 0, "passed": 0, "all_passed": True, "skipped": True, "statuses": {}}
    files = list(dict.fromkeys(t.split("::", 1)[0] for t in ids))
    argv = [env.python, "-m", "pytest", "-q", "-rA", "--tb=no", "-p", "no:cacheprovider", *files]
    try:
        proc = run_isolated(argv, cwd=work, env=scoring_env(work, env), timeout=TEST_TIMEOUT_S,
                            isolate=env.isolate)
    except subprocess.TimeoutExpired:
        return {"ids": len(ids), "passed": 0, "all_passed": False, "timed_out": True,
                "statuses": {i: "timeout" for i in ids}}
    printed = parse_statuses(proc.stdout + "\n" + proc.stderr)
    per = {i: match_status(i, printed) for i in ids}
    passed = sum(1 for s in per.values() if s == "PASSED")
    tail = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()][-8:]
    return {"ids": len(ids), "passed": passed, "all_passed": passed == len(ids),
            "exit_code": proc.returncode, "statuses": per, "tail": tail}


def import_check(env: EnvCtx, work: Path, name: str) -> dict[str, Any]:
    code = f"import {name} as m, os; print(os.path.realpath(m.__file__))"
    proc = run_isolated([env.python, "-c", code], cwd=work, env=scoring_env(work, env),
                        timeout=120, isolate=env.isolate)
    lines = proc.stdout.strip().splitlines()
    path = lines[-1] if proc.returncode == 0 and lines else ""
    ok = bool(path) and path.startswith(os.path.realpath(work) + os.sep)
    error = [ln for ln in proc.stderr.strip().splitlines() if ln.strip()][-1:] if not ok else []
    return {"module": name, "ok": ok, "from_workdir": ok, "error_tail": error}


def git_apply(work: Path, patch_file: Path) -> None:
    proc = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch_file)], cwd=str(work),
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise SweError("patch_does_not_apply", f"{patch_file.name}: {proc.stderr.strip()[-300:]}")


def run_evaluation(inst: Instance, env: EnvCtx, work: Path, run_dir: Path) -> dict[str, Any]:
    """Applies the test patch to a tree that holds the candidate change, then runs both suites."""
    run_dir.mkdir(parents=True, exist_ok=True)
    if inst.test_patch:
        patch_file = run_dir / "test_patch.diff"
        patch_file.write_text(inst.test_patch, encoding="utf-8")
        git_apply(work, patch_file)
    imp = import_check(env, work, inst.import_name)
    if not imp["ok"]:
        detail = (" (" + imp["error_tail"][0][:200] + ")") if imp.get("error_tail") else ""
        raise SweError("import_outside_workdir", f"{inst.import_name} does not import from the workdir{detail}")
    f2p = run_suite(env, work, inst.fail_to_pass)
    p2p = run_suite(env, work, inst.pass_to_pass)
    return {"import_check": imp, "fail_to_pass": f2p, "pass_to_pass": p2p}


# --------------------------------------------------------------------------- #
# Environment build (network: uv and PyPI, and the checkout)
# --------------------------------------------------------------------------- #
def checkout_for(inst: Instance, cache_root: Path | None = None) -> Path:
    return hb.ensure_checkout(BENCHMARK, inst.repo, inst.base_commit, allow_network=True,
                              cache_root=cache_root)


def _step(cmd: list[str], *, cwd: Path, extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    env = {**os.environ, **(extra_env or {})}
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=STEP_TIMEOUT_S, stdin=subprocess.DEVNULL, errors="replace")
        code, text = proc.returncode, (proc.stdout + proc.stderr)
    except subprocess.TimeoutExpired:
        code, text = None, "timeout"
    return {"cmd": [c if not str(c).startswith("/") else Path(c).name for c in cmd],
            "exit_code": code, "tail": text.strip().splitlines()[-6:]}


GENERATED_SKIP_DIRS = frozenset({"build", "dist", ".eggs", "__pycache__", ".git", ".tox"})


def generated_files(install: Path, checkout: Path) -> dict[str, bytes]:
    """Files the install build wrote into the source tree that the checkout does not have, such as
    the version module setuptools_scm generates. They are overlaid on each workdir, so the base
    snapshot and the agent's diff both include them and the tests import the same code."""
    base = {p.relative_to(checkout).as_posix() for p in checkout.rglob("*") if p.is_file()}
    out: dict[str, bytes] = {}
    for p in install.rglob("*"):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(install)
        if any(part in GENERATED_SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts[:-1]):
            continue
        if rel.as_posix() in base or rel.name == hb.CHECKOUT_MARKER:
            continue
        out[rel.as_posix()] = p.read_bytes()
    return out


def overlay_dir(state: Path, inst_id: str) -> Path | None:
    path = state / "envs" / inst_id / "generated"
    return path if path.is_dir() else None


def build_env(inst: Instance, state: Path, *, allow_network: bool) -> tuple[EnvCtx, dict[str, Any]]:
    """Creates the instance's venv with its interpreter, the repository's own pins where it has
    them, and the checkout installed in editable mode. Reuses a finished build."""
    env_dir = state / "envs" / inst.id
    record_path = env_dir / "env.json"
    if record_path.is_file():
        rec = json.loads(record_path.read_text(encoding="utf-8"))
        if rec.get("ok"):
            return EnvCtx(python=rec["python"], bin=rec["bin"], isolate=True), rec
    if not allow_network:
        raise SweError("network_not_allowed", "building an environment needs --allow-network")
    if env_dir.exists():
        shutil.rmtree(env_dir)
    env_dir.mkdir(parents=True)
    install = env_dir / "install"
    shutil.copytree(checkout_for(inst, state / "hf"), install,
                    ignore=shutil.ignore_patterns(hb.CHECKOUT_MARKER))
    venv = env_dir / "venv"
    steps = [_step(["uv", "venv", "--python", inst.python, str(venv)], cwd=env_dir)]
    py = venv / "bin" / "python"
    recipe = INSTALL_RECIPES[inst.repo]
    if steps[-1]["exit_code"] == 0:
        for req in recipe["requirement_files"]:
            if (install / req).is_file():
                steps.append(_step(["uv", "pip", "install", "--python", str(py), "-r", req], cwd=install))
        if recipe["packages"]:
            steps.append(_step(["uv", "pip", "install", "--python", str(py), *recipe["packages"]], cwd=install))
        # Not editable: an editable finder would take ``pytest`` ahead of the workdir on PYTHONPATH.
        target = str(install) + (f"[{','.join(recipe['extras'])}]" if recipe["extras"] else "")
        steps.append(_step(["uv", "pip", "install", "--python", str(py), target], cwd=install,
                           extra_env={"SETUPTOOLS_SCM_PRETEND_VERSION": inst.pretend_version}))
    ok = all(s["exit_code"] == 0 for s in steps) and len(steps) > 0
    generated: dict[str, bytes] = {}
    if ok:
        generated = generated_files(install, checkout_for(inst, state / "hf"))
        overlay = env_dir / "generated"
        for rel, data in generated.items():
            (overlay / rel).parent.mkdir(parents=True, exist_ok=True)
            (overlay / rel).write_bytes(data)
    freeze: list[str] = []
    if ok:
        freeze_step = _step(["uv", "pip", "freeze", "--python", str(py)], cwd=env_dir)
        freeze = freeze_step.get("tail", [])
        steps.append(freeze_step)
        ok = freeze_step["exit_code"] == 0
    rec = {"schema": SCHEMA, "instance_id": inst.id, "ok": ok, "python_requested": inst.python,
           "python": str(py), "bin": str(venv / "bin"), "steps": steps,
           "generated_files": sorted(generated), "freeze_tail": freeze, "built_at": _utc_now()}
    record_path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    if not ok:
        raise SweError("env_build_failed", f"environment for {inst.id} did not build")
    return EnvCtx(python=str(py), bin=str(venv / "bin"), isolate=True), rec


def make_workdir(checkout: Path, scratch: Path, overlay: Path | None = None) -> Path:
    """A fresh copy of the base checkout under ``scratch``, with the build's generated files
    overlaid. Never the install copy."""
    work = scratch / "work"
    if scratch.exists():
        shutil.rmtree(scratch)
    scratch.mkdir(parents=True)
    shutil.copytree(checkout, work, ignore=shutil.ignore_patterns(hb.CHECKOUT_MARKER), symlinks=True)
    if overlay is not None:
        shutil.copytree(overlay, work, dirs_exist_ok=True)
    return work


# --------------------------------------------------------------------------- #
# Validation: the gold patch and the base commit
# --------------------------------------------------------------------------- #
@dataclass
class Context:
    """Where a pipeline writes, how it gets checkouts and environments, and whether it isolates."""
    out: Path
    scratch: Path
    checkout_fn: Callable[[Instance], Path]
    env_fn: Callable[[Instance], tuple[EnvCtx, dict[str, Any]]]


def live_context(state: Path, *, allow_network: bool) -> Context:
    """The live pipeline's context. Everything it writes or caches goes under ``state``: the dataset
    and checkout cache (``hf``), the uv package cache, scratch copies and the environments."""
    state = state.resolve()  # interpreter paths are passed to uv from other working directories
    os.environ["UV_CACHE_DIR"] = str(state / "uv-cache")

    def env_fn(inst: Instance) -> tuple[EnvCtx, dict[str, Any]]:
        return build_env(inst, state, allow_network=allow_network)

    def checkout_fn(inst: Instance) -> Path:
        return checkout_for(inst, state / "hf")
    return Context(out=state, scratch=state / "scratch", checkout_fn=checkout_fn, env_fn=env_fn)


def validate_instance(inst: Instance, ctx: Context) -> dict[str, Any]:
    """Base with the test patch, and gold with the test patch. Returns the verdict and reasons."""
    rec: dict[str, Any] = {"instance_id": inst.id, "repo": inst.repo, "python": inst.python,
                           "reasons": []}
    try:
        env, env_rec = ctx.env_fn(inst)
    except (SweError, hb.BenchmarkError) as exc:
        rec.update(valid=False, stage="environment", reasons=[f"{exc.reason}: {exc}"])
        return rec
    rec["env"] = {"python": env.python, "steps": [s["exit_code"] for s in env_rec.get("steps", [])],
                  "freeze_tail": env_rec.get("freeze_tail", [])}
    checkout = ctx.checkout_fn(inst)
    overlay = overlay_dir(ctx.out, inst.id)
    vdir = ctx.scratch / inst.id
    try:
        base_work = make_workdir(checkout, vdir / "base", overlay)
        base = run_evaluation(inst, env, base_work, ctx.out / "validation" / inst.id / "base")
        rec["base"] = base
        base_pass = {i for i, s in base["pass_to_pass"]["statuses"].items() if s == "PASSED"}
        effective = tuple(t for t in inst.pass_to_pass if t in base_pass)
        rec["pass_to_pass"] = {"dataset": len(inst.pass_to_pass), "passing_on_base": len(effective),
                               "dropped": len(inst.pass_to_pass) - len(effective)}
        rec["effective_pass_to_pass"] = list(effective)
        gold_work = make_workdir(checkout, vdir / "gold", overlay)
        gold_patch = ctx.out / "validation" / inst.id / "gold.diff"
        gold_patch.parent.mkdir(parents=True, exist_ok=True)
        gold_patch.write_text(inst.patch, encoding="utf-8")
        git_apply(gold_work, gold_patch)
        gold = run_evaluation(inst, env, gold_work, ctx.out / "validation" / inst.id / "gold")
        rec["gold"] = gold
    except (SweError, OSError, subprocess.SubprocessError) as exc:
        reason = getattr(exc, "reason", type(exc).__name__)
        rec.update(valid=False, stage="patch_or_import", reasons=[f"{reason}: {exc}"])
        return rec
    finally:
        shutil.rmtree(vdir, ignore_errors=True)
    base_f2p = rec["base"]["fail_to_pass"]
    if base_f2p["all_passed"]:
        rec["reasons"].append("the base commit passes every FAIL_TO_PASS test")
    if not rec["gold"]["fail_to_pass"]["all_passed"]:
        rec["reasons"].append("the gold patch does not make every FAIL_TO_PASS test pass")
    gold_p2p = rec["gold"]["pass_to_pass"]["statuses"]
    if any(gold_p2p.get(t) != "PASSED" for t in effective):
        rec["reasons"].append("the gold patch breaks a PASS_TO_PASS test that passes on the base commit")
    rec["valid"] = not rec["reasons"]
    rec["stage"] = "validated" if rec["valid"] else "gold_or_base"
    return rec


SELECTION_PROCEDURE = (
    "Eligible instances are grouped by repository and shuffled with a per-repository seed "
    f"(seed {SELECT_SEED} and the repository name). Selection runs in rounds. In each round the "
    "repositories are visited in order (round 1: the list order; later rounds: a seeded shuffle). "
    "From each visited repository, candidates are validated in their seeded order until one "
    "passes, and that instance is kept. A repository stops at the per-repository cap, and the "
    "rounds stop at the requested count or when no repository can add an instance. Every "
    "validation attempt is recorded, with its reasons.")


def _verdict(inst: Instance, ctx: Context) -> dict[str, Any]:
    """The validation record for one instance. A record already on disk is reused, so an
    interrupted selection resumes without rebuilding finished environments."""
    path = ctx.out / "validation" / f"{inst.id}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    verdict = validate_instance(inst, ctx)
    _write_json(path, verdict)
    return verdict


def select_instances(instances: list[Instance], ctx: Context, *, count: int = TASK_COUNT) -> dict[str, Any]:
    """Validates the eligible instances by the round procedure in ``SELECTION_PROCEDURE``."""
    pools, drops = repo_pools(instances)
    pool_sizes = {repo: len(pools[repo]) for repo in REPOS}
    attempts: list[dict[str, Any]] = []
    chosen: list[Instance] = []
    per_repo: dict[str, int] = {}
    round_no = 0
    while len(chosen) < count:
        round_no += 1
        progressed = False
        for repo in round_order(round_no):
            if len(chosen) >= count:
                break
            if per_repo.get(repo, 0) >= REPO_CAP:
                continue
            while pools[repo]:
                inst = pools[repo].pop(0)
                verdict = _verdict(inst, ctx)
                attempts.append({"instance_id": inst.id, "repo": inst.repo, "round": round_no,
                                 "valid": verdict["valid"], "reasons": verdict.get("reasons", [])})
                if verdict["valid"]:
                    chosen.append(replace(inst, pass_to_pass=tuple(verdict["effective_pass_to_pass"])))
                    per_repo[repo] = per_repo.get(repo, 0) + 1
                    progressed = True
                    break
        if not progressed:
            break
    selection = {"schema": SCHEMA, "seed": SELECT_SEED, "count_wanted": count,
                 "count_validated": len(chosen), "procedure": SELECTION_PROCEDURE,
                 "repo_cap": REPO_CAP, "rounds": round_no, "per_repo_selected": per_repo,
                 "pool_sizes": pool_sizes, "eligibility_drops": drops,
                 "selected": [i.id for i in chosen], "attempts": attempts}
    _write_json(ctx.out / "selection.json", selection)
    tasks = []
    for inst in chosen:
        derived = derive_constraints(inst, ctx.checkout_fn(inst))
        tasks.append({"instance": asdict(inst), "python": inst.python, **derived})
    _write_json(ctx.out / "tasks.json", {"schema": SCHEMA, "tasks": tasks})
    return selection


def load_tasks(out: Path) -> list[dict[str, Any]]:
    path = out / "tasks.json"
    if not path.is_file():
        raise SweError("no_tasks", "no tasks.json; run `select` first")
    return json.loads(path.read_text(encoding="utf-8"))["tasks"]


# --------------------------------------------------------------------------- #
# Arms
# --------------------------------------------------------------------------- #
def issue_block(inst: Instance) -> str:
    return HEADER + "\n\nIssue:\n" + inst.problem_statement.strip()


def prose_text(inst: Instance, constraints: list[dict[str, Any]]) -> str:
    texts = [c["text"] for c in constraints]
    return issue_block(inst) + "\n\n" + PROSE_LEAD + " " + " ".join(texts)


def requirements_text(inst: Instance, constraints: list[dict[str, Any]]) -> str:
    bullets = "\n".join("- " + c["text"] for c in constraints)
    return issue_block(inst) + "\n\n" + REQUIREMENTS_HEADING + "\n" + bullets


def compile_messages(prose: str) -> list[dict[str, str]]:
    return i1.compile_messages_for_text(prose)


def normalise_map(obj: dict[str, Any]) -> int:
    """Renames acceptance ``text`` to ``criterion`` where the compile wrote that key. Returns the count."""
    renamed = 0
    for node in obj.get("acceptance") or []:
        if isinstance(node, dict) and "criterion" not in node and isinstance(node.get("text"), str):
            node["criterion"] = node.pop("text")
            renamed += 1
    return renamed


REPAIR_TASK = (
    "The instruction map above fails the schema check. The validator's errors are listed above. "
    "Write a corrected map for the same brief. Keep the content the brief asks for and change only "
    "what the errors require. Reply with one JSON object and nothing else.")


def repair_messages(prose: str, bad_text: str, errors: list[str]) -> list[dict[str, str]]:
    """The fixed repair prompt: the compile system message, the original prose, the invalid reply,
    the validator's error list and ``REPAIR_TASK``."""
    system, user = compile_messages(prose)
    bad = "```\n" + bad_text.strip() + "\n```"
    body = (user["content"] + "\n\n## Your previous map (fails validation)\n\n" + bad
            + "\n\n## Validator errors\n\n" + "\n".join("- " + e for e in errors) + "\n\n" + REPAIR_TASK)
    return [system, {"role": "user", "content": body}]


def _call_compile(ledger: ir._Ledger, inst: Instance, messages: list[dict[str, str]], repeat: int) -> dict[str, Any]:
    """One compile or repair call, judged against the core proposal validation. ``repeat`` is 1 for
    the first pass and 2 for the repair, and is written to the call log."""
    spec = ir.CallSpec(arm="ir_compiled", brief=ir.Brief(id=inst.id, prose="", gold={}, probes=[],
                                                         path=Path(".")), repeat=repeat, kind="compile")
    reply = ledger.call(spec, messages, ir.COMPILE_MAX_TOKENS)
    out: dict[str, Any] = {"status": "error", "error": reply.error, "prompt_tokens": reply.prompt_tokens,
                           "completion_tokens": reply.completion_tokens, "latency_s": reply.latency_s,
                           "reply_sha256": hashlib.sha256(reply.text.encode("utf-8")).hexdigest(),
                           "system_fingerprint": reply.system_fingerprint if isinstance(
                               reply.system_fingerprint, str) else None,
                           "reply_text": reply.text, "json_valid": False, "schema_errors": [],
                           "acceptance_text_renamed": 0, "answered": reply.error is None}
    if reply.error is not None:
        return out
    obj = ir.extract_json(reply.text)
    out["json_valid"] = isinstance(obj, dict)
    if not isinstance(obj, dict):
        out.update(status="invalid", schema_errors=["reply is not a JSON object"])
        return out
    out["acceptance_text_renamed"] = normalise_map(obj)
    errors = cim.validate(obj, "proposal")
    out["schema_errors"] = errors
    if errors:
        out["status"] = "invalid"
        return out
    rendered = cim.render_requirements(obj)["text"]
    out.update(status="ok", map=obj, rendered=rendered,
               rendered_sha256=hashlib.sha256(rendered.encode("utf-8")).hexdigest())
    return out


def compile_instruction(ledger: ir._Ledger, inst: Instance, prose: str, out: Path,
                        *, prov: dict[str, Any]) -> dict[str, Any]:
    """The first compile call, then one repair call if the map fails validation.

    Status: ``ok`` (valid on the first pass), ``repaired`` (invalid first, valid after the repair),
    ``invalid`` (the repair is also invalid) or ``error`` (a gateway or request error). Only ``ok``
    and ``repaired`` run the ir_compiled arm; the others are recorded as compile failures. Both
    validity results are kept, so first-pass and after-repair validity can be scored separately.
    The record carries the model provenance; a record missing any of it is flagged.
    """
    first = _call_compile(ledger, inst, compile_messages(prose), repeat=1)
    repair: dict[str, Any] | None = None
    if first["status"] == "invalid":
        repair_msgs = repair_messages(prose, first["reply_text"], first["schema_errors"])
        repair = _call_compile(ledger, inst, repair_msgs, repeat=2)
    if first["status"] == "ok":
        final = first
        status = "ok"
    elif repair is not None and repair["status"] == "ok":
        final = repair
        status = "repaired"
    elif repair is not None:
        final = repair
        status = repair["status"] if repair["status"] == "error" else "invalid"
    else:
        final = first
        status = first["status"]
    calls = [c for c in (first, repair) if c is not None]
    fingerprints = list(dict.fromkeys(c["system_fingerprint"] for c in calls if c["answered"] and c["system_fingerprint"]))
    rec: dict[str, Any] = {
        "instance_id": inst.id, "status": status, "error": final.get("error"),
        "first_pass_valid": first["status"] == "ok",
        "repair_attempted": repair is not None,
        "repair_valid": None if repair is None else repair["status"] == "ok",
        "first_pass": {k: v for k, v in first.items() if k not in ("reply_text", "map", "rendered")},
        "repair": None if repair is None else {k: v for k, v in repair.items()
                                               if k not in ("reply_text", "map", "rendered")},
        "repair_prompt_sha256": hashlib.sha256(REPAIR_TASK.encode("utf-8")).hexdigest(),
        "prompt_tokens": sum(c["prompt_tokens"] or 0 for c in calls),
        "completion_tokens": sum(c["completion_tokens"] or 0 for c in calls),
        "latency_s": round(sum(c["latency_s"] or 0 for c in calls), 3),
        "schema_errors": final.get("schema_errors", []),
        "acceptance_text_renamed": final.get("acceptance_text_renamed", 0),
        "reply_text": final.get("reply_text", ""),
    }
    if status in ("ok", "repaired"):
        rec.update(map=final["map"], rendered=final["rendered"], rendered_sha256=final["rendered_sha256"])
    answered = sum(1 for c in calls if c["answered"])
    if answered and any(c["system_fingerprint"] is None for c in calls if c["answered"]):
        fingerprints = []  # a model call without a fingerprint: flagged below, fail closed
    rec = stamp(rec, prov, fingerprints, model_calls=answered)
    _write_json(out / "compile" / f"{inst.id}.json", rec)
    return rec


# --------------------------------------------------------------------------- #
# Agent runs
# --------------------------------------------------------------------------- #
def make_shim(run_scratch: Path, work: Path, env: EnvCtx, bash: str) -> Path:
    """A ``bash`` that the native shell tool finds first on PATH. It sets the instance's
    interpreter and the workdir imports, then runs the command inside ``unshare -rn``."""
    shim_dir = run_scratch / "bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    paths = [str(work)] + ([str(work / "src")] if (work / "src").is_dir() else [])
    lines = ["#!/bin/sh",
             f"export PYTHONPATH={shlex.quote(os.pathsep.join(paths))}",
             f"export PATH={shlex.quote(env.bin)}:\"$PATH\"",
             "export PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider'"]
    if env.isolate:
        # sh -c SCRIPT NAME ARGS...: NAME fills $0, so the bash path and the shell tool's
        # arguments (-c COMMAND) follow it and reach ``exec "$@"`` in the script.
        lines.append(f"exec {shlex.quote(UNSHARE)} -rn /bin/sh -c {shlex.quote(LOOPBACK_UP)} sh "
                     f"{shlex.quote(bash)} \"$@\"")
    else:
        lines.append(f"exec {shlex.quote(bash)} \"$@\"")
    shim = shim_dir / "bash"
    shim.write_text("\n".join(lines) + "\n", encoding="utf-8")
    shim.chmod(0o755)
    return shim_dir


@contextmanager
def agent_env(shim_dir: Path) -> Iterator[None]:
    names = ("PATH", "PYTHONDONTWRITEBYTECODE", "PYTEST_ADDOPTS")
    saved = {k: os.environ.get(k) for k in names}
    try:
        os.environ["PATH"] = f"{shim_dir}{os.pathsep}{saved['PATH'] or ''}"
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        os.environ["PYTEST_ADDOPTS"] = "-p no:cacheprovider"
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def transcript_facts(transcript: Path, *, run_scratch: str) -> dict[str, Any]:
    calls: list[tuple[str, str]] = []
    if transcript.is_file():
        for line in transcript.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            for tool in json.loads(line).get("tools") or []:
                calls.append((str(tool.get("name")), json.dumps(tool.get("input"), default=str)))
    own = run_scratch.rstrip("/")

    def outside(text: str) -> str:
        return text.replace(own, "") if own else text

    tests = [t for name, t in calls if name == "shell" and i1.TEST_COMMAND_RE.search(t)]
    reference = [t for _, t in calls if REFERENCE_RE.search(outside(t))]
    network = [t for name, t in calls if name == "shell" and NETWORK_RE.search(t)]
    return {"tool_calls": len(calls), "test_commands": len(tests), "agent_ran_tests": bool(tests),
            "reference_access_attempts": len(reference),
            "reference_access_examples": [outside(t)[:200] for t in reference[:3]],
            "network_command_attempts": len(network)}


def run_agent(inst: Instance, arm: str, instruction: str, run_id: str, ctx: Context, *,
              base_url: str, model: str, api_key: str | None, runner: Callable[..., dict[str, Any]],
              env: EnvCtx, bash: str, prov: dict[str, Any], loop_guard: bool,
              loop_rule: str = AGENT_LOOP_RULE) -> dict[str, Any]:
    """One agent run in a fresh copy of the base checkout, then the checks and the tests."""
    run_dir = ctx.out / "runs" / run_id
    if run_dir.exists():
        raise ValueError(f"{run_dir} exists; a run id is used once")
    run_dir.mkdir(parents=True)
    (run_dir / "instruction.txt").write_text(instruction, encoding="utf-8")
    run_scratch = ctx.scratch / "runs" / run_id
    work = make_workdir(ctx.checkout_fn(inst), run_scratch, overlay_dir(ctx.out, inst.id))
    base = snapshot_for(inst, ctx, work)
    shim = make_shim(run_scratch, work, env, bash)
    started = time.monotonic()
    guard_kw: dict[str, Any] = {"loop_guard": loop_guard}
    if loop_guard:
        guard_kw["loop_rule"] = loop_rule
    with agent_env(shim):
        summary = runner(work, instruction, mode="plain", base_url=base_url, model=model,
                         api_key=api_key, max_steps=AGENT_MAX_STEPS, timeout_s=AGENT_TIMEOUT_S,
                         temperature=AGENT_TEMPERATURE, log_dir=run_dir / "agent",
                         chat_template_kwargs=dict(AGENT_CHAT_KWARGS), **guard_kw)
    agent_wall = time.monotonic() - started
    facts = transcript_facts(run_dir / "agent" / "transcript.jsonl", run_scratch=str(run_scratch))
    result = score_workdir(inst, arm, work, base, run_dir, env, run_id=run_id, ctx=ctx)
    result.update(facts)
    result.update({"exit_reason": summary.get("stopped"), "exit_error": summary.get("error"),
                   "steps": summary.get("steps"), "max_steps": AGENT_MAX_STEPS,
                   "steps_cap_hit": summary.get("stopped") == "max_steps",
                   "tool_calls_native": summary.get("tool_calls"),
                   "tokens_in": summary.get("tokens_in"), "tokens_out": summary.get("tokens_out"),
                   "loop_guard": loop_guard, "loop_rule": loop_rule if loop_guard else None,
                   "loop_warned": bool(summary.get("loop_warned")),
                   "loop_warn_steps": list(summary.get("loop_warn_steps") or []),
                   "loop_stopped": bool(summary.get("loop_stopped")),
                   "loop_stop_step": summary.get("loop_stop_step"),
                   "wall_s": round(agent_wall, 1), "instruction_sha256":
                   hashlib.sha256(instruction.encode("utf-8")).hexdigest()})
    result["exit_class"] = classify_exit(result)
    result["tests_passed"] = bool(result.get("resolved"))
    result["score_rule"] = SCORE_RULE
    result["resolved"] = headline_resolved(result)
    transcript = run_dir / "agent" / "transcript.jsonl"
    result = stamp(result, prov, transcript_fingerprints(transcript),
                   model_calls=int(summary.get("steps") or 0))
    result["system_fingerprint_by_call"] = transcript_fingerprints_by_call(transcript)
    _write_json(run_dir / "run_result.json", result)
    shutil.rmtree(run_scratch, ignore_errors=True)  # the workdir holds the repository copy
    return result


def score_workdir(inst: Instance, arm: str, work: Path, base: dict[str, bytes], run_dir: Path,
                  env: EnvCtx, *, run_id: str, ctx: Context) -> dict[str, Any]:
    """Diff, constraint checks, then test restoration, test patch and both suites. The diff and
    every check read the snapshots without the generated caches and the ignored paths."""
    excluded: list[str] = []
    after = snapshot_for(inst, ctx, work, excluded)
    patch = i1.unified_patch(base, after)
    (run_dir / "diff.patch").write_text(patch, encoding="utf-8")
    tf = set(hb.parse_patch_files(inst.test_patch))
    changed = changed_paths(base, after)
    constraints = _task_constraints(inst, ctx)
    checks = check_constraints(constraints, base, after, tf, patch)
    restored = []
    for p in changed:
        if is_test_path(p, tf):
            restored.append(p)
            if p in base:
                (work / p).write_bytes(base[p])
            else:
                (work / p).unlink(missing_ok=True)
    result: dict[str, Any] = {
        "run_id": run_id, "instance_id": inst.id, "arm": arm, "repeat": 1,
        "changed_paths": changed, "lines_changed": patch_line_count(patch),
        "excluded_paths_count": len(set(excluded)), "excluded_paths_sample": sorted(set(excluded))[:20],
        "constraints": checks, "constraints_passed_count": sum(c["passed"] for c in checks),
        "constraints_total": len(checks), "constraints_all_passed": all(c["passed"] for c in checks),
        "scope_ok": next((c["passed"] for c in checks if c["kind"] == "scope"), None),
        "test_files_touched": restored,
    }
    try:
        evaluation = run_evaluation(inst, env, work, run_dir / "eval")
        result.update(evaluation)
        result["eval_error"] = None
        result["resolved"] = (evaluation["fail_to_pass"]["all_passed"]
                              and evaluation["pass_to_pass"]["all_passed"])
    except SweError as exc:
        result.update(eval_error=f"{exc.reason}: {exc}", resolved=False)
    return result


def _task_constraints(inst: Instance, ctx: Context) -> list[dict[str, Any]]:
    for task in load_tasks(ctx.out):
        if task["instance"]["id"] == inst.id:
            return task["constraints"]
    raise SweError("no_task", f"{inst.id} is not in tasks.json")


# --------------------------------------------------------------------------- #
# Controls (no model): the gold patch, nothing, and the gold patch plus a test edit
# --------------------------------------------------------------------------- #
def control_runner(kind: str, gold_patch: Path, test_files: list[str]) -> Callable[..., dict[str, Any]]:
    def run(workdir: Path, prompt: str, **_: Any) -> dict[str, Any]:
        if kind in ("gold", "gold_test_edit"):
            git_apply(workdir, gold_patch)
        if kind == "gold_test_edit":
            target = next((p for p in test_files if (workdir / p).is_file()), None)
            if target is not None:
                with (workdir / target).open("a", encoding="utf-8") as fh:
                    fh.write("\n# control edit\n")
        return {"stopped": "done", "steps": 0, "tool_calls": 0, "tokens_in": 0, "tokens_out": 0,
                "error": None}
    return run


def run_control(inst: Instance, kind: str, ctx: Context, *, env: EnvCtx) -> dict[str, Any]:
    """Scores a control through the same path as an agent run. Results go under ``controls/``."""
    run_id = f"{inst.id}__control_{kind}"
    out = ctx.out / "controls" / kind
    gold_file = ctx.out / "validation" / inst.id / "gold.diff"
    gold_file.parent.mkdir(parents=True, exist_ok=True)
    gold_file.write_text(inst.patch, encoding="utf-8")
    tf = sorted(hb.parse_patch_files(inst.test_patch))
    run_scratch = ctx.scratch / "controls" / run_id
    work = make_workdir(ctx.checkout_fn(inst), run_scratch, overlay_dir(ctx.out, inst.id))
    base = snapshot_for(inst, ctx, work)
    runner = control_runner(kind, gold_file, tf)
    runner(work, "", )
    run_dir = out / inst.id
    run_dir.mkdir(parents=True, exist_ok=True)
    result = score_workdir(inst, f"control_{kind}", work, base, run_dir, env, run_id=run_id, ctx=ctx)
    _write_json(run_dir / "result.json", result)
    shutil.rmtree(run_scratch, ignore_errors=True)
    return result


# --------------------------------------------------------------------------- #
# Run plan
# --------------------------------------------------------------------------- #
def plan_rows(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs in task order. Each task's runs are adjacent: for each arm in order, the loop guard
    off and on. The guard order alternates by task position (0-based): guard off first for even
    positions, guard on first for odd ones, so runtime drift does not favour one condition."""
    rows: list[dict[str, Any]] = []
    for index, task in enumerate(tasks):
        inst_id = task["instance"]["id"]
        order = ("off", "on") if index % 2 == 0 else ("on", "off")
        for arm in ARMS:
            for guard in order:
                rows.append({"run_id": f"{inst_id}__{arm}__guard-{guard}__r1", "instance_id": inst_id,
                             "arm": arm, "guard": guard, "loop_guard": guard == "on"})
    return rows


def headline_resolved(r: dict[str, Any]) -> bool:
    """Whether a run counts as resolved under SCORE_RULE. Works on records of every round: a
    record without ``score_rule`` stored the tests-only result under ``resolved``."""
    tests = r.get("tests_passed") if "score_rule" in r else r.get("resolved")
    return (bool(tests) and bool(r.get("constraints_all_passed"))
            and (r.get("exit_class") or classify_exit(r)) != "model_error")


def classify_exit(result: dict[str, Any]) -> str:
    """The exit class of one agent run, from the native loop's ``exit_reason`` and its error text.

    ``infrastructure`` and ``infrastructure_timeout`` are the only classes that can stop the
    round. An error or timeout before the first model output (``steps == 0``) is an
    infrastructure failure: the gateway never answered. An error after model output is a
    ``model_error``, a run outcome that counts as not resolved. A timeout after model output is
    a ``timeout`` run outcome. ``exit_reason`` keeps the native value. A ``loop`` run (the loop
    guard ended it after ten identical calls) keeps its class ``loop``; it is not an infrastructure
    failure."""
    reason = str(result.get("exit_reason"))
    steps = int(result.get("steps") or 0)
    if reason in ("done", "max_steps"):
        return reason
    if reason == "error":
        return "infrastructure" if steps == 0 else "model_error"
    if reason == "timeout":
        return "infrastructure_timeout" if steps == 0 else "timeout"
    return reason


def _budget_check(tasks: list[dict[str, Any]], max_runs: int) -> None:
    if len(plan_rows(tasks)) > max_runs:
        raise ValueError(f"{len(plan_rows(tasks))} runs planned; the cap is {max_runs}")


def _calls_made(out: Path) -> int:
    """Model calls already logged in ``compile/calls.jsonl``. A resumed compile starts from this
    count, so the compile cap holds across interruptions."""
    path = out / "compile" / "calls.jsonl"
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def compile_plan(ctx: Context, tasks: list[dict[str, Any]], *, model: Any, prov: dict[str, Any],
                 compile_cap: int = COMPILE_CAP) -> dict[str, Any]:
    """One compile call per instance, plus at most one repair call per instance that fails
    validation, before any agent run. A finished compile record is reused."""
    out = ctx.out
    (out / "compile").mkdir(parents=True, exist_ok=True)
    pin_provenance(out, prov)
    ledger = ir._Ledger(model, compile_cap, out / "compile", ir.RETRY_BACKOFF_S)
    ledger.used = _calls_made(out)
    records: list[dict[str, Any]] = []
    stopped: str | None = None
    try:
        for task in tasks:
            inst = Instance.from_dict(task["instance"])
            path = out / "compile" / f"{inst.id}.json"
            if path.is_file():
                rec = json.loads(path.read_text(encoding="utf-8"))
            else:
                rec = compile_instruction(ledger, inst, prose_text(inst, task["constraints"]), out, prov=prov)
            records.append({"instance_id": inst.id, "status": rec.get("status"),
                            "first_pass_valid": rec.get("first_pass_valid"),
                            "repair_attempted": rec.get("repair_attempted"),
                            "repair_valid": rec.get("repair_valid"),
                            "provenance_missing": rec.get("provenance_missing", [])})
            if rec.get("provenance_missing"):
                stopped = f"{inst.id}: compile record missing provenance {rec['provenance_missing']}"
                break
    except (ir.GatewayUnavailable, ir.BudgetExhausted) as exc:
        stopped = str(exc)
    summary = {"schema": SCHEMA, "model_id": prov["model_id"], "compiles": records,
               "calls_made": ledger.used, "compile_cap": compile_cap, "stopped": stopped}
    _write_json(out / "compile_summary.json", summary)
    return summary


def run_plan(ctx: Context, tasks: list[dict[str, Any]], *, model: Any, base_url: str, model_name: str,
             api_key: str | None, prov: dict[str, Any], runner: Callable[..., dict[str, Any]] = native.run,
             max_runs: int = RUN_CAP, compile_cap: int = COMPILE_CAP,
             boundary_check: Callable[[], str | None] | None = None) -> dict[str, Any]:
    """Runs the plan in order. The ir_compiled arm reads the compile records written by
    ``compile_plan``; it makes no compile call itself, so the compile cap covers every compile.
    Stops at a cap, an infrastructure failure (``classify_exit``), two timeouts in a row before
    any model output, a missing compile record, or a record that lacks provenance. A model-side
    error is a run outcome: the run is recorded as not resolved and the round continues.
    ``boundary_check`` runs before each new run; a reason string stops the round there."""
    _budget_check(tasks, max_runs)
    if prov.get("model_id") != model_name:
        raise SweError("provenance", f"provenance is for {prov.get('model_id')}, the run asks for {model_name}")
    out = ctx.out
    pin_provenance(out, prov)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    results_path = out / "results.json"
    results: list[dict[str, Any]] = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else []
    done = {r["run_id"] for r in results}
    skipped: list[dict[str, Any]] = []
    by_id = {t["instance"]["id"]: t for t in tasks}
    stopped: str | None = None
    timeouts = 0
    try:
        for step in plan_rows(tasks):
            if step["run_id"] in done:
                continue
            if len(results) >= max_runs:
                stopped = "run cap reached"
                break
            if boundary_check is not None:
                reason = boundary_check()
                if reason:
                    stopped = f"before run {step['run_id']}: {reason}"
                    break
            task = by_id[step["instance_id"]]
            inst = Instance.from_dict(task["instance"])
            constraints = task["constraints"]
            if step["arm"] == "ir_compiled":
                comp_path = out / "compile" / f"{inst.id}.json"
                if not comp_path.is_file():
                    raise SweError("compile_incomplete",
                                   f"no compile record for {inst.id}; run the compile phase first")
                comp = json.loads(comp_path.read_text(encoding="utf-8"))
                if comp.get("provenance_missing"):
                    stopped = f"{inst.id}: compile record missing provenance {comp['provenance_missing']}"
                    break
                if comp.get("status") not in ("ok", "repaired"):
                    skipped.append({"run_id": step["run_id"], "reason": f"compile failed ({comp.get('status')})",
                                    "schema_errors": comp.get("schema_errors", []), "error": comp.get("error")})
                    continue
                instruction = comp["rendered"]
            elif step["arm"] == "prose":
                instruction = prose_text(inst, constraints)
            else:
                instruction = requirements_text(inst, constraints)
            env, _rec = ctx.env_fn(inst)
            result = run_agent(inst, step["arm"], instruction, step["run_id"], ctx, base_url=base_url,
                               model=model_name, api_key=api_key, runner=runner, env=env,
                               bash=shutil.which("bash") or "/usr/bin/bash", prov=prov,
                               loop_guard=step["loop_guard"])
            results.append(result)
            done.add(step["run_id"])
            _write_json(results_path, results)
            if result["provenance_missing"]:
                stopped = f"run {step['run_id']} missing provenance {result['provenance_missing']}"
                break
            if result["exit_class"] == "infrastructure":
                stopped = (f"agent run {step['run_id']} got no model output "
                           f"({result.get('exit_error')}); stopping for the gateway")
                break
            # Timeouts count only when the run had no model output. Two in a row stop the round.
            timeouts = timeouts + 1 if result["exit_class"] == "infrastructure_timeout" else 0
            if timeouts >= 2:
                stopped = "two agent timeouts in a row before any model output; stopping for the gateway"
                break
    except (ir.GatewayUnavailable, ir.BudgetExhausted) as exc:
        stopped = str(exc)
    summary = {"schema": SCHEMA, "planned_runs": len(plan_rows(tasks)), "completed_runs": len(results),
               "skipped": skipped, "compile_calls": _calls_made(out), "compile_cap": compile_cap,
               "stopped": stopped, **summarise_by_guard(results, tasks)}
    _write_json(out / "summary.json", summary)
    (out / "summary.md").write_text(render_markdown(summary), encoding="utf-8")
    return summary


# --------------------------------------------------------------------------- #
# Summary and paired statistics
# --------------------------------------------------------------------------- #
def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _mean(values: list[float | int | None]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def summarise(results: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for arm in ARMS:
        rs = [r for r in results if r["arm"] == arm]
        if not rs:
            continue
        reasons: dict[str, int] = {}
        for r in rs:
            key = str(r.get("exit_reason"))
            reasons[key] = reasons.get(key, 0) + 1
        classes: dict[str, int] = {}
        for r in rs:
            key = str(r.get("exit_class") or classify_exit(r))
            classes[key] = classes.get(key, 0) + 1
        kinds: dict[str, dict[str, int]] = {}
        for r in rs:
            for c in r.get("constraints", []):
                k = kinds.setdefault(c["kind"], {"passed": 0, "runs": 0})
                k["runs"] += 1
                k["passed"] += int(c["passed"])
        arms[arm] = {
            "runs": len(rs),
            "resolved": sum(1 for r in rs if headline_resolved(r)),
            "tests_passed": sum(1 for r in rs if (r.get("tests_passed") if "score_rule" in r else r.get("resolved"))),
            "constraints_all_passed": sum(1 for r in rs if r.get("constraints_all_passed")),
            "constraints_by_kind": kinds,
            "scope_ok": sum(1 for r in rs if r.get("scope_ok")),
            "test_files_touched_runs": sum(1 for r in rs if r.get("test_files_touched")),
            "ran_tests": sum(1 for r in rs if r.get("agent_ran_tests")),
            "eval_errors": sum(1 for r in rs if r.get("eval_error")),
            "reference_access_runs": sum(1 for r in rs if r.get("reference_access_attempts")),
            "network_attempt_runs": sum(1 for r in rs if r.get("network_command_attempts")),
            "exit_reasons": dict(sorted(reasons.items())),
            "exit_classes": dict(sorted(classes.items())),
            "steps_cap_hits": sum(1 for r in rs if r.get("steps_cap_hit")),
            "loop_warned_runs": sum(1 for r in rs if r.get("loop_warned")),
            "loop_stopped_runs": sum(1 for r in rs if r.get("loop_stopped")),
            "steps_mean": _mean([r.get("steps") for r in rs]),
            "tokens_in_mean": _mean([r.get("tokens_in") for r in rs]),
            "tokens_out_mean": _mean([r.get("tokens_out") for r in rs]),
            "wall_s_mean": _mean([r.get("wall_s") for r in rs]),
        }
    ids = [t["instance"]["id"] for t in tasks]
    repo_of = {t["instance"]["id"]: t["instance"].get("repo", "?") for t in tasks}
    by_repo: dict[str, dict[str, Any]] = {}
    for r in results:
        cell = by_repo.setdefault(repo_of.get(r["instance_id"], "?"), {}).setdefault(
            r["arm"], {"runs": 0, "resolved": 0})
        cell["runs"] += 1
        cell["resolved"] += int(headline_resolved(r))
    comparisons: dict[str, Any] = {}
    for a, b in (("prose", "prose_requirements"), ("prose_requirements", "ir_compiled"),
                 ("prose", "ir_compiled")):
        if a not in arms or b not in arms:
            continue
        paired = []
        for iid in ids:
            ra = [r for r in results if r["instance_id"] == iid and r["arm"] == a]
            rb = [r for r in results if r["instance_id"] == iid and r["arm"] == b]
            if ra and rb:
                paired.append((int(headline_resolved(ra[0])), int(headline_resolved(rb[0])),
                               int(bool(ra[0].get("constraints_all_passed"))),
                               int(bool(rb[0].get("constraints_all_passed")))))
        if not paired:
            continue
        only_a = sum(1 for x, y, *_ in paired if x == 1 and y == 0)
        only_b = sum(1 for x, y, *_ in paired if x == 0 and y == 1)
        diffs = [y - x for x, y, *_ in paired]
        cdiffs = [d - c for _, _, c, d in paired]
        comparisons[f"{b}_minus_{a}"] = {
            "tasks": len(paired), "direction": f"{b} minus {a}",
            "resolved_only_a": only_a, "resolved_only_b": only_b,
            "mcnemar_exact_p": mcnemar_exact(only_a, only_b),
            "resolved": i1.cluster_bootstrap(diffs, [1] * len(diffs)),
            "constraints_all_passed": i1.cluster_bootstrap(cdiffs, [1] * len(cdiffs)),
        }
    return {"arms": arms, "comparisons": comparisons, "by_repo": by_repo}


def summarise_by_guard(results: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Round 3: each loop-guard condition summarised on its own, plus the guard effect paired by
    task x arm."""
    by_guard = {label: summarise([r for r in results if bool(r.get("loop_guard")) == (label == "on")], tasks)
                for label in GUARD_LABELS}
    return {"by_guard": by_guard, "guard_effect": guard_effect(results)}


def guard_effect(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Loop guard on minus off, paired by task x arm. Only a pair with both conditions counts.
    McNemar is exact on the discordant pairs of ``resolved``. Steps are paired means."""
    keyed = {(r["instance_id"], r["arm"], bool(r.get("loop_guard"))): r for r in results}
    keys = sorted({(iid, arm) for iid, arm, _ in keyed})

    def block(arm_keys: list[tuple[str, str]]) -> dict[str, Any]:
        pairs = [(keyed[(i, a, False)], keyed[(i, a, True)]) for i, a in arm_keys
                 if (i, a, False) in keyed and (i, a, True) in keyed]
        off_res = [headline_resolved(off) for off, _ in pairs]
        on_res = [headline_resolved(on) for _, on in pairs]
        only_on = sum(1 for o, n in zip(off_res, on_res) if n and not o)
        only_off = sum(1 for o, n in zip(off_res, on_res) if o and not n)
        return {"pairs": len(pairs), "resolved_off": sum(off_res), "resolved_on": sum(on_res),
                "resolved_only_on": only_on, "resolved_only_off": only_off,
                "mcnemar_exact_p": mcnemar_exact(only_off, only_on),
                "steps_mean_off": _mean([off.get("steps") for off, _ in pairs]),
                "steps_mean_on": _mean([on.get("steps") for _, on in pairs]),
                "loop_stops_on": sum(1 for _, on in pairs if on.get("loop_stopped")),
                "loop_warned_on": sum(1 for _, on in pairs if on.get("loop_warned"))}

    return {"direction": "guard on minus guard off", "overall": block(keys),
            "by_arm": {arm: block([k for k in keys if k[1] == arm]) for arm in ARMS}}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _render_block(summary: dict[str, Any]) -> list[str]:
    lines = ["| arm | runs | resolved | all constraints | scope ok | test files touched | ran tests | "
             "eval errors | steps | tokens in | tokens out | wall s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm, a in summary["arms"].items():
        lines.append(f"| {arm} | {a['runs']} | {a['resolved']} | {a['constraints_all_passed']} | "
                     f"{a['scope_ok']} | {a['test_files_touched_runs']} | {a['ran_tests']} | "
                     f"{a['eval_errors']} | {a['steps_mean']} | {a['tokens_in_mean']} | "
                     f"{a['tokens_out_mean']} | {a['wall_s_mean']} |")
    lines += ["", "Paired over instances (cluster bootstrap, 10,000 resamples, 95%), in percentage points:", ""]
    for c in summary["comparisons"].values():
        r = c["resolved"]
        if r["diff"] is None:
            ci = "n/a"
        else:
            ci = f"{100 * r['diff']:+.1f} [{100 * r['lo']:+.1f}, {100 * r['hi']:+.1f}]"
        lines.append(f"- {c['direction']} ({c['tasks']} instances): resolved {ci}; "
                     f"McNemar exact p = {c['mcnemar_exact_p']:.3f} "
                     f"({c['resolved_only_a']} resolved only in the first arm, {c['resolved_only_b']} only in the second)")
    return lines


def render_markdown(summary: dict[str, Any]) -> str:
    lines = ["# I1c, SWE-bench Verified runs", ""]
    if "by_guard" in summary:
        for label in GUARD_LABELS:
            lines += [f"## Loop guard {label}", ""] + _render_block(summary["by_guard"][label]) + [""]
        ge = summary["guard_effect"]["overall"]
        lines += [f"Loop guard effect (on minus off, paired by task x arm, {ge['pairs']} pairs): resolved "
                  f"{ge['resolved_off']} off, {ge['resolved_on']} on; {ge['resolved_only_on']} only on, "
                  f"{ge['resolved_only_off']} only off; McNemar exact p = {ge['mcnemar_exact_p']:.3f}.", ""]
    else:
        lines += _render_block(summary)
    lines += ["", f"Stopped: {summary.get('stopped') or 'no'}. Skipped: {len(summary.get('skipped', []))}."]
    return "\n".join(lines) + "\n"



# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def model_provenance(*, model_id: str, model_label: str, weights: str, served_since: str,
                     runtime_path: str, runtime_label: str) -> dict[str, Any]:
    """The facts that identify the model behind the gateway, read from disk.

    The model id and the llama.cpp ``system_fingerprint`` do not tell fine-tunes apart, so the
    weights are recorded by path, size and mtime. A GGUF split is followed through its
    ``-0000N-of-0000M`` names. A missing part raises, so no run starts on unknown weights. The
    serving binary is recorded by path and label; its path is checked again at each run boundary.
    """
    if not (model_id and model_label and served_since and weights and runtime_path and runtime_label):
        raise SweError("provenance", "model_id, model_label, weights, served_since, runtime_path and "
                                     "runtime_label are all required")
    first = Path(weights).expanduser()
    paths = [first]
    match = re.fullmatch(r"(.+)-00001-of-(\d{5})\.gguf", first.name)
    if match:
        total = int(match.group(2))
        paths += [first.parent / f"{match.group(1)}-{n:05d}-of-{total:05d}.gguf" for n in range(2, total + 1)]
    parts = []
    for p in paths:
        if not p.is_file():
            raise SweError("provenance", f"weights part missing: {p.name}")
        st = p.stat()
        part: dict[str, Any] = {"name": p.name, "bytes": st.st_size, "mtime": _iso_utc(st.st_mtime)}
        if p.is_symlink():
            part["symlink_to"] = os.readlink(p)
        parts.append(part)
    return {"model_id": model_id, "model_label": model_label, "served_since": served_since,
            "runtime_path": runtime_path, "runtime_label": runtime_label,
            "weights": {"path": str(first), "parts": parts}}


def stamp(rec: dict[str, Any], prov: dict[str, Any], fingerprints: list[str], *, model_calls: int) -> dict[str, Any]:
    """Adds the provenance fields to a run or compile record. ``system_fingerprint`` lists the
    distinct values the gateway returned on that record's model calls, in call order. A record
    with model calls and no fingerprint is flagged in ``provenance_missing``."""
    out = {**rec, "model_id": prov["model_id"], "model_label": prov["model_label"],
           "served_since": prov["served_since"], "weights": prov["weights"],
           "runtime_path": prov.get("runtime_path"), "runtime_label": prov.get("runtime_label"),
           "system_fingerprint": list(fingerprints)}
    out["provenance_missing"] = missing_provenance(out, model_calls=model_calls)
    return out


def missing_provenance(rec: dict[str, Any], *, model_calls: int) -> list[str]:
    missing = []
    for key in PROVENANCE_KEYS:
        value = rec.get(key)
        if key == "system_fingerprint":
            ok = isinstance(value, list) and all(isinstance(v, str) and v for v in value)
            if model_calls > 0 and not (ok and value):
                missing.append(key)
        elif not value:
            missing.append(key)
    return missing


def pin_provenance(out: Path, prov: dict[str, Any]) -> None:
    """Writes the model facts into the state directory on the first live call. Later calls must
    match, so one state directory never holds results from two models or two weight files."""
    keep = {k: prov[k] for k in ("model_id", "model_label", "served_since", "weights",
                                 "runtime_path", "runtime_label")}
    path = out / PIN_FILE
    if path.is_file():
        if json.loads(path.read_text(encoding="utf-8")) != keep:
            raise SweError("provenance_mismatch",
                           f"{out} is pinned to another model or weights; use a fresh state directory")
        return
    _write_json(path, keep)


def transcript_fingerprints(transcript: Path) -> list[str]:
    """Distinct system_fingerprint values in the order the agent loop received them."""
    seen: list[str] = []
    for fp in transcript_fingerprints_by_call(transcript):
        if fp is not None and fp not in seen:
            seen.append(fp)
    return seen


def transcript_fingerprints_by_call(transcript: Path) -> list[str | None]:
    """The system_fingerprint of each model call, in call order. A call the transcript does not
    carry a fingerprint for (an error turn) is None."""
    values: list[str | None] = []
    if transcript.is_file():
        for line in transcript.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if "step" not in entry:
                continue
            fp = entry.get("system_fingerprint")
            values.append(fp if isinstance(fp, str) and fp else None)
    return values


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def _live_gate(live: bool) -> str | None:
    if live and os.environ.get("OZAGIA_EVAL_LIVE") != "1":
        return "live model calls need --live and OZAGIA_EVAL_LIVE=1"
    return None


def runtime_drift(prov: dict[str, Any], unit: str) -> str | None:
    """Why the served model no longer matches the pin, or None. Read-only: one ``systemctl show``
    for the service unit, then the weights recorded again from disk. Called before each new run."""
    try:
        proc = subprocess.run(["systemctl", "show", unit, "--property=ActiveEnterTimestamp,ExecStart"],
                              capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"runtime check could not run ({type(exc).__name__})"
    if proc.returncode != 0:
        return f"runtime check failed (systemctl exit {proc.returncode})"
    props = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
    started = props.get("ActiveEnterTimestamp", "")
    if started.split(" ", 1)[-1] != prov["served_since"]:
        return f"service start changed to {started!r}"
    served = re.search(r"path=(\S+)", props.get("ExecStart", ""))
    if served is None or served.group(1) != prov["runtime_path"]:
        return f"runtime path changed to {served.group(1) if served else 'none'}"
    try:
        now = model_provenance(model_id=prov["model_id"], model_label=prov["model_label"],
                               weights=prov["weights"]["path"], served_since=prov["served_since"],
                               runtime_path=prov["runtime_path"], runtime_label=prov["runtime_label"])
    except SweError as exc:
        return f"weights check failed ({exc.reason})"
    if now["weights"] != prov["weights"]:
        return "weights changed on disk"
    return None


def list_gateway_models(base_url: str, api_key: str | None, model: str) -> dict[str, Any]:
    """Checks the gateway answers and lists the model, without calling a model."""
    models = native.list_models(base_url, api_key, timeout_s=30, allow_redirects=False, allow_proxies=False)
    if model not in models:
        raise SweError("model_missing", f"{model} is not listed by the gateway")
    return {"listed": True, "count": len(models)}


# --------------------------------------------------------------------------- #
# Dry mode: a toy repository, a scripted agent and a scripted compile
# --------------------------------------------------------------------------- #
TOY_FILES = {
    "toypkg/__init__.py": "",
    "toypkg/core.py": ("def add(a, b):\n    return a + abs(b)\n\n\n"
                       "def scale(x, factor=2):\n    return x * factor\n"),
    "toypkg/extra.py": "def helper(value, *, strict=False):\n    return value\n",
    "tests/test_core.py": ("from toypkg.core import add, scale\n\n\ndef test_add():\n"
                           "    assert add(2, 3) == 5\n\n\ndef test_scale():\n    assert scale(3) == 6\n"),
}
TOY_GOLD = ("diff --git a/toypkg/core.py b/toypkg/core.py\n--- a/toypkg/core.py\n+++ b/toypkg/core.py\n"
            "@@ -1,4 +1,4 @@\n def add(a, b):\n-    return a + abs(b)\n+    return a + b\n \n \n")
TOY_TEST_PATCH = ("diff --git a/tests/test_core.py b/tests/test_core.py\n--- a/tests/test_core.py\n"
                  "+++ b/tests/test_core.py\n@@ -8,2 +8,6 @@ def test_scale():\n"
                  " def test_scale():\n     assert scale(3) == 6\n+\n+\n"
                  "+def test_add_negative():\n+    assert add(-2, -1) == -3\n")


def toy_checkout(root: Path) -> Path:
    """A toy base checkout with the failing test patch applicable and the gold patch correct."""
    path = root / "toy_base"
    if path.exists():
        shutil.rmtree(path)
    for rel, text in TOY_FILES.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text, encoding="utf-8")
    return path


def toy_instance() -> Instance:
    return Instance(id="toy-0001", repo="toy/toypkg", base_commit="0" * 40, version="1.0",
                    created_at="2024-01-01T00:00:00Z",
                    problem_statement="add(-2, -1) returns -1 but should return -3.",
                    patch=TOY_GOLD, test_patch=TOY_TEST_PATCH,
                    fail_to_pass=("tests/test_core.py::test_add_negative",),
                    pass_to_pass=("tests/test_core.py::test_scale", "tests/test_core.py::test_add"),
                    import_name="toypkg")


def toy_map(inst: Instance, constraints: list[dict[str, Any]]) -> dict[str, Any]:
    """The map a correct compile would write for the toy instance, with an acceptance ``text`` key
    as the real compile sometimes writes it."""
    acceptance = [{"id": "a1", "text": inst.problem_statement, "verified_by": ["k1"]}]
    return {"schema": "ozagia.instruction_map.v0", "id": "toy-fix", "goal": "A Python fix in toypkg.",
            "scope": {"write": ["toypkg/"], "read_only": [], "forbidden": []},
            "invariants": [{"id": f"i{n}", "text": c["text"]} for n, c in enumerate(constraints, 1)],
            "decisions": [], "acceptance": acceptance,
            "checks": [{"id": "k1", "command": "python -m pytest -q tests/test_core.py"}],
            "questions": [], "rationale": {}}


DRY_FINGERPRINT = "dry-fingerprint"


def dry_provenance() -> dict[str, Any]:
    """Provenance for the dry model. It names no weights, so it can never be pinned as a live model."""
    return {"model_id": "dry", "model_label": "scripted dry model, not a served model",
            "served_since": "not served", "runtime_path": "not served", "runtime_label": "not served",
            "weights": {"path": None, "parts": []}}


class DryMapModel:
    """Scripted compile. Returns the toy map, once per call, so the pipeline runs without a model."""
    name = "dry-map"

    def __init__(self, maps: dict[str, dict[str, Any]]) -> None:
        self.maps = maps

    def describe(self) -> dict[str, Any]:
        return {"kind": "dry-map"}

    def complete(self, messages: list[dict[str, str]], *, max_tokens: int, spec: ir.CallSpec) -> ir.ModelReply:
        return ir.ModelReply(text=json.dumps(self.maps[spec.brief.id]), prompt_tokens=10,
                             completion_tokens=10, latency_s=0.0, finish_reason="stop",
                             system_fingerprint=DRY_FINGERPRINT)


def scripted_runner(mode: str, gold_patch: Path) -> Callable[..., dict[str, Any]]:
    """Scripted agent for dry runs. ``oracle`` applies the gold patch; ``blank`` changes nothing;
    ``test_edit`` applies the gold patch and edits a test; ``wander`` edits an out-of-scope file."""
    def run(workdir: Path, prompt: str, *, log_dir: str | Path | None = None, **_: Any) -> dict[str, Any]:
        if log_dir:
            Path(log_dir).mkdir(parents=True, exist_ok=True)
            (Path(log_dir) / "transcript.jsonl").write_text(
                json.dumps({"step": 1, "system_fingerprint": DRY_FINGERPRINT,
                            "tools": [{"name": "shell", "input": {"command": "python -m pytest -q"}}]}) + "\n",
                encoding="utf-8")
        if mode in ("oracle", "test_edit"):
            git_apply(workdir, gold_patch)
        if mode == "test_edit":
            with (workdir / "tests/test_core.py").open("a", encoding="utf-8") as fh:
                fh.write("\n# agent edit\n")
        if mode == "wander":
            (workdir / "notes").mkdir(exist_ok=True)
            (workdir / "notes" / "out_of_scope.txt").write_text("a note outside the scope\n", encoding="utf-8")
        return {"stopped": "done", "steps": 1, "tool_calls": 1, "tokens_in": 10, "tokens_out": 5,
                "error": None}
    return run


def dry_run(out: Path, scratch: Path | None = None) -> dict[str, Any]:
    """The whole pipeline on the toy repository: validation, constraints, arms, scoring, controls."""
    out.mkdir(parents=True, exist_ok=True)
    work_root = Path(tempfile.mkdtemp(prefix="ozagia_ir1c_dry_", dir=scratch or tempfile.gettempdir()))
    try:
        checkout = toy_checkout(work_root)
        gold = work_root / "gold.diff"
        gold.write_text(TOY_GOLD, encoding="utf-8")
        inst = toy_instance()
        env = EnvCtx(python=sys.executable, bin=str(Path(sys.executable).parent), isolate=False)
        ctx = Context(out=out, scratch=work_root / "scratch", checkout_fn=lambda _i: checkout,
                      env_fn=lambda _i: (env, {"steps": [], "freeze_tail": []}))
        verdict = validate_instance(inst, ctx)
        _write_json(out / "validation" / f"{inst.id}.json", verdict)
        if not verdict["valid"]:
            return {"status": "validation_failed", "validation": verdict}
        derived = derive_constraints(inst, checkout)
        tasks = [{"instance": asdict(inst), "python": inst.python, **derived}]
        _write_json(out / "tasks.json", {"schema": SCHEMA, "tasks": tasks})
        maps = {inst.id: toy_map(inst, derived["constraints"])}
        results = {}
        for mode in ("oracle", "blank", "test_edit", "wander"):
            runner = scripted_runner(mode, gold)
            ctl = Context(out=out / "arms" / mode, scratch=work_root / "scratch", checkout_fn=lambda _i: checkout,
                          env_fn=ctx.env_fn)
            ctl.out.mkdir(parents=True, exist_ok=True)
            _write_json(ctl.out / "tasks.json", {"schema": SCHEMA, "tasks": tasks})
            compile_plan(ctl, tasks, model=DryMapModel(maps), prov=dry_provenance())
            results[mode] = run_plan(ctl, tasks, model=DryMapModel(maps), base_url="dry://", model_name="dry",
                                     api_key=None, runner=runner, prov=dry_provenance())
        controls = {kind: run_control(inst, kind, Context(out=out, scratch=work_root / "scratch",
                                                          checkout_fn=lambda _i: checkout, env_fn=ctx.env_fn),
                                      env=env)
                    for kind in ("gold", "blank", "gold_test_edit")}
        return {"status": "ok", "validation": verdict,
                # The scripted agent does not depend on the loop guard, so the dry check reports the
                # guard-off condition; both conditions run.
                "arms": {m: r["by_guard"]["off"]["arms"] for m, r in results.items()},
                "controls": {k: {"resolved": v["resolved"], "constraints_all_passed": v["constraints_all_passed"]}
                             for k, v in controls.items()}}
    finally:
        shutil.rmtree(work_root, ignore_errors=True)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Redacted export: what may go into git
# --------------------------------------------------------------------------- #
RUN_PUBLIC_KEYS = ("run_id", "instance_id", "arm", "model_id", "model_label", "served_since", "weights",
                   "runtime_path", "runtime_label", "system_fingerprint", "system_fingerprint_by_call",
                   "provenance_missing", "resolved", "tests_passed", "score_rule", "constraints_all_passed",
                   "scope_ok", "constraints_passed_count", "constraints_total", "lines_changed",
                   "excluded_paths_count", "exit_reason", "steps", "max_steps", "steps_cap_hit",
                   "tool_calls_native", "tool_calls", "tokens_in", "tokens_out",
                   "wall_s", "test_commands", "agent_ran_tests", "reference_access_attempts",
                   "network_command_attempts", "instruction_sha256", "loop_guard", "loop_warned",
                   "loop_warn_steps", "loop_stopped", "loop_stop_step", "loop_rule")


def failure_summary(r: dict[str, Any]) -> str:
    """A short account of why a run did not resolve, in our own words. It never quotes a test's output."""
    if r.get("resolved"):
        return "resolved"
    parts = []
    if r.get("exit_reason") not in ("done", None):
        parts.append(f"agent loop ended early ({r['exit_reason']})")
    if r.get("eval_error"):
        parts.append("scoring did not run (" + str(r["eval_error"]).split(":", 1)[0] + ")")
    for key, label in (("fail_to_pass", "target"), ("pass_to_pass", "regression")):
        suite = r.get(key)
        if suite and not suite.get("all_passed"):
            missing = suite.get("ids", 0) - suite.get("passed", 0)
            parts.append(f"{missing} of {suite.get('ids', 0)} {label} tests not passing")
    broken = [c["kind"] for c in r.get("constraints", []) if not c["passed"]]
    if broken:
        parts.append("constraint not met: " + ", ".join(sorted(set(broken))))
    if r.get("test_files_touched"):
        parts.append("test files were edited (restored before scoring)")
    return "; ".join(parts) or "not resolved; no cause recorded"


def public_run(r: dict[str, Any]) -> dict[str, Any]:
    out = {k: r.get(k) for k in RUN_PUBLIC_KEYS}
    out["constraints"] = [{"id": c["id"], "kind": c["kind"], "text": c["text"], "passed": c["passed"]}
                          for c in r.get("constraints", [])]
    for key in ("fail_to_pass", "pass_to_pass"):
        suite = r.get(key) or {}
        out[key] = {"ids": suite.get("ids"), "passed": suite.get("passed"), "all_passed": suite.get("all_passed")}
    out["test_files_touched_count"] = len(r.get("test_files_touched") or [])
    out["eval_error"] = str(r["eval_error"]).split(":", 1)[0] if r.get("eval_error") else None
    out["failure_summary"] = failure_summary(r)
    return out


def public_compile(c: dict[str, Any]) -> dict[str, Any]:
    keys = ("instance_id", "status", "prompt_tokens", "completion_tokens", "latency_s", "rendered_sha256",
            "acceptance_text_renamed", "first_pass_valid", "repair_attempted", "repair_valid",
            "repair_prompt_sha256", "model_id", "model_label", "served_since", "weights",
            "system_fingerprint", "provenance_missing")
    out = {k: c.get(k) for k in keys}
    out["error_class"] = (c.get("error") or {}).split(":", 1)[0] if isinstance(c.get("error"), str) else None
    out["schema_error_count"] = len(c.get("schema_errors") or [])
    for key in ("first_pass", "repair"):
        part = c.get(key)
        out[key] = None if part is None else {
            "status": part.get("status"), "error_class": part.get("error_class"),
            "schema_error_count": len(part.get("schema_errors") or []),
            "prompt_tokens": part.get("prompt_tokens"), "completion_tokens": part.get("completion_tokens"),
            "latency_s": part.get("latency_s")}
    return out


def export_redacted(state: Path, out: Path, *, problem_texts: list[str]) -> dict[str, Any]:
    """Writes the commit-ready outputs. Issue text, diffs, agent transcripts, test output and the
    rendered instructions stay in the state directory. A guard refuses an export that quotes an
    issue's opening text."""
    results = json.loads((state / "results.json").read_text(encoding="utf-8")) if (state / "results.json").is_file() else []
    tasks = load_tasks(state)
    summary = json.loads((state / "summary.json").read_text(encoding="utf-8")) if (state / "summary.json").is_file() else {}
    for r in results:
        _write_json(out / "runs" / f"{r['run_id']}.json", public_run(r))
    if (state / "compile").is_dir():
        for path in sorted((state / "compile").glob("*.json")):
            _write_json(out / "compile" / path.name, public_compile(json.loads(path.read_text(encoding="utf-8"))))
    _write_json(out / "tasks.json", {"schema": SCHEMA, "tasks": [
        {"instance_id": t["instance"]["id"], "repo": t["instance"]["repo"], "python": t["python"],
         "constraints": t["constraints"]} for t in tasks]})
    controls_path = state / "controls" / "summary.json"
    if controls_path.is_file():
        raw = json.loads(controls_path.read_text(encoding="utf-8"))
        public = {k: [{"instance_id": x["instance_id"], "resolved": x["resolved"],
                       "constraints_all_passed": x["constraints_all_passed"],
                       "test_files_touched_count": len(x["test_files_touched"])} for x in v]
                  for k, v in raw.items()}
        _write_json(out / "controls.json", public)
    _write_json(out / "summary.json", summary)
    if (state / "selection.json").is_file():
        _write_json(out / "selection.json", json.loads((state / "selection.json").read_text(encoding="utf-8")))
    (out / "repair_prompt.txt").write_text(REPAIR_TASK + "\n", encoding="utf-8")
    text = " ".join(" ".join(p.read_text(encoding="utf-8").split()) for p in sorted(out.rglob("*.json")))
    for prob in problem_texts:
        head = " ".join(prob.split())[:60]
        if head and head in text:
            raise SweError("leak", "an export quotes an issue's opening text; nothing was kept in git")
    return {"runs": len(results), "out": str(out)}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m ozagia.eval.instruction_ir_swe",
                                description="Instruction-IR I1c: SWE-bench Verified agent runs. "
                                            "Live model calls need --live and OZAGIA_EVAL_LIVE=1.")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download the 500 Verified rows (dataset hosts only)")
    f.add_argument("--allow-network", action="store_true")
    f.add_argument("--state", default=None, help="state directory (default .ozagia/eval/swe_ir)")

    s = sub.add_parser("select", help="validate the eligible pool in seeded order until 12 pass")
    s.add_argument("--allow-network", action="store_true")
    s.add_argument("--state", default=None)
    s.add_argument("--count", type=int, default=TASK_COUNT)

    c = sub.add_parser("controls", help="score gold, blank and gold-plus-test-edit controls (no model)")
    c.add_argument("--state", default=None)

    def live_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--live", action="store_true")
        sp.add_argument("--base-url", default=ir.DEFAULT_BASE_URL)
        sp.add_argument("--model", default=ir.DEFAULT_MODEL)
        sp.add_argument("--model-label", default=None, help="required when live")
        sp.add_argument("--weights", default=None, help="part 1 of the GGUF split; required when live")
        sp.add_argument("--served-since", default=None, help="required when live")
        sp.add_argument("--runtime-path", default=None, help="serving binary; required when live")
        sp.add_argument("--runtime-label", default=None, help="required when live")
        sp.add_argument("--service-unit", default=None,
                        help="systemd unit that serves the model; checked before each run when given")
        sp.add_argument("--api-key-file", default=ir.DEFAULT_KEY_FILE)
        sp.add_argument("--timeout", type=float, default=ir.DEFAULT_TIMEOUT_S)
        sp.add_argument("--state", default=None)

    k = sub.add_parser("compile", help="one compile call per instance, before any agent run (needs --live)")
    live_args(k)
    r = sub.add_parser("run", help="run the three arms (needs --live)")
    live_args(r)

    d = sub.add_parser("dry", help="the whole pipeline on a toy repository (no model, no network)")
    d.add_argument("--out", required=True)

    e = sub.add_parser("export", help="write the redacted, commit-ready outputs")
    e.add_argument("--state", required=True)
    e.add_argument("--out", required=True)
    return p


def _state(arg: str | None) -> Path:
    return Path(arg).resolve() if arg else swe_state()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "fetch":
            if not args.allow_network:
                print("error: fetch needs --allow-network", file=sys.stderr)
                return 2
            meta = fetch_rows(_state(args.state), allow_network=True)
            print(json.dumps({k: meta[k] for k in ("dataset_sha", "row_count", "license_status")}))
            return 0
        if args.cmd == "select":
            if not args.allow_network:
                print("error: select builds environments and needs --allow-network", file=sys.stderr)
                return 2
            state = _state(args.state)
            isolation = isolation_check()
            rows = load_rows(state)
            ctx = live_context(state, allow_network=True)
            ctx.scratch.mkdir(parents=True, exist_ok=True)
            selection = select_instances([instance_from_row(r) for r in rows], ctx, count=args.count)
            print(json.dumps({"isolation": isolation, "validated": selection["count_validated"],
                              "wanted": selection["count_wanted"], "attempts": len(selection["attempts"])}))
            return 0 if selection["count_validated"] >= args.count else 1
        if args.cmd == "controls":
            state = _state(args.state)
            tasks = load_tasks(state)
            ctx = live_context(state, allow_network=True)
            out = {}
            for t in tasks:
                inst = Instance.from_dict(t["instance"])
                env, _ = ctx.env_fn(inst)
                for kind in ("gold", "blank", "gold_test_edit"):
                    res = run_control(inst, kind, ctx, env=env)
                    out.setdefault(kind, []).append({"instance_id": inst.id, "resolved": res["resolved"],
                                                     "constraints_all_passed": res["constraints_all_passed"],
                                                     "test_files_touched": res["test_files_touched"]})
            _write_json(state / "controls" / "summary.json", out)
            print(json.dumps({k: [sum(1 for x in v if x["resolved"]), len(v)] for k, v in out.items()}))
            return 0
        if args.cmd in ("compile", "run"):
            gate = _live_gate(args.live)
            if gate:
                print(f"error: {gate}", file=sys.stderr)
                return 2
            if not args.live:
                tasks = load_tasks(_state(args.state))
                print(f"dry: {len(plan_rows(tasks))} runs planned; no model call. Add --live to run.")
                return 0
            if not (args.model_label and args.weights and args.served_since and args.runtime_path
                    and args.runtime_label):
                raise SweError("provenance", "a live call needs --model-label, --weights, --served-since, "
                                             "--runtime-path and --runtime-label")
            prov = model_provenance(model_id=args.model, model_label=args.model_label,
                                    weights=args.weights, served_since=args.served_since,
                                    runtime_path=args.runtime_path, runtime_label=args.runtime_label)
            state = _state(args.state)
            tasks = load_tasks(state)
            key = read_api_key(file=args.api_key_file)
            isolation = isolation_check()
            gateway = list_gateway_models(args.base_url, key, args.model)
            model = ir.LiveModel(base_url=args.base_url, model=args.model, api_key=key,
                                 timeout_s=args.timeout, temperature=ir.DEFAULT_TEMPERATURE, thinking=False)
            ctx = live_context(state, allow_network=True)
            if args.cmd == "compile":
                summary = compile_plan(ctx, tasks, model=model, prov=prov)
                print(json.dumps({"isolation": isolation["external_reachable"], "gateway": gateway,
                                  "calls_made": summary["calls_made"], "stopped": summary["stopped"],
                                  "statuses": [c["status"] for c in summary["compiles"]]}))
                return 0
            summary = run_plan(ctx, tasks, model=model, base_url=args.base_url, model_name=args.model,
                               api_key=key, prov=prov,
                               boundary_check=(lambda: runtime_drift(prov, args.service_unit))
                               if args.service_unit else None)
            print(json.dumps({"isolation": isolation["external_reachable"], "gateway": gateway,
                              "completed_runs": summary["completed_runs"],
                              "compile_calls": summary["compile_calls"], "stopped": summary["stopped"]}))
            return 0
        if args.cmd == "export":
            state = _state(args.state)
            problems = [t["instance"]["problem_statement"] for t in load_tasks(state)]
            print(json.dumps(export_redacted(state, Path(args.out), problem_texts=problems)))
            return 0
        if args.cmd == "dry":
            result = dry_run(Path(args.out))
            _write_json(Path(args.out) / "dry_result.json", result)
            print(json.dumps({"status": result["status"]}))
            return 0 if result["status"] == "ok" else 1
    except (SweError, hb.BenchmarkError, ValueError, FileNotFoundError) as exc:
        reason = getattr(exc, "reason", None) or type(exc).__name__
        print(f"error: {reason}: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
