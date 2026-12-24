"""ozagia.check — run tests and report results as graph keys.

`run_tests` runs pytest on a target repository in its own process group, reads
the junit XML report and returns one record per test case, keyed by the stable
node keys of `ozagia.core.keys`. Each failure's traceback is mapped to the
repository symbols it passed through, so a failure can be attached to the
graph nodes that took part in it.

    python -m ozagia.check tests/test_x.py --root <repo> --json
    python -m ozagia.check test:tests/test_x.py::TestA.test_b --root <repo>

The run never writes into the target beyond what pytest itself does:
`-p no:cacheprovider` disables `.pytest_cache`, `PYTHONDONTWRITEBYTECODE=1`
disables `__pycache__`, and the junit XML goes to a temporary directory
outside the repository.

junit mapping (pytest is forced to `junit_family=xunit1`, which writes the
`file` and `line` attributes):

  * pytest's `classname` is the test file's dotted path (".py" dropped, "/"
    replaced by ".") followed by any enclosing classes; `name` is the function
    name with its parameter id, `test_x[a-b]`.
  * With a `file` attribute that names a file under the root, the classes are
    what `classname` has after the file's dotted path. Otherwise the longest dotted prefix of `classname`
    that names an existing `<prefix>.py` under the root is the file; if none
    exists, trailing parts that start with an upper-case letter are taken as
    classes and the rest as the file (`resolved` is False).
  * The qualname is the classes and the function name joined by "." (the
    convention of the graph's Test nodes); a parameter id goes to `param`, so
    every parametrisation of one function shares one key.
  * An `error` element whose message starts with "collection failure" is a
    collection error. It goes to `collection_errors`, not to `tests` or
    `counts`. "collection skipped" (a module-level skip) is a skipped test
    keyed by the file.
  * A test with a teardown error after it ran can appear as two test cases;
    both are kept, as pytest reports them.

Frames: lines of the form `path:line:` (pytest's long and short styles) and
`File "path", line N` (`--tb=native`) in the failure text. A frame whose file
is inside the root, exists, and is not under a directory in
`GENERIC_SKIP_DIRS` (`.venv`, `node_modules`, ...) is kept; the others are
dropped and counted in `frames_dropped`. A kept frame in a Python file maps to
the innermost enclosing def or class by line span (decorators included). The
key is `test:` when that def is a test by the graph's rule (a `test_*` function
at module level or inside a `Test*` class), else `sym:`; a module-level line or
a non-Python file maps to `file:`.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from ozagia.config import GENERIC_SKIP_DIRS
from ozagia.core.keys import file_key, parse_key, symbol_key, test_key

KILL_GRACE_S = 5
OUTPUT_TAIL_LINES = 40
MESSAGE_MAX_CHARS = 300

# pytest exit codes (pytest.ExitCode) and the status names reported for them.
EXIT_STATUS = {
    0: "passed",
    1: "failed",
    2: "interrupted",
    3: "internal_error",
    4: "usage_error",
    5: "no_tests_collected",
}

_FRAME_RE = re.compile(r"^(?P<path>[^\s:>][^:\n]*?):(?P<line>\d+):(?:[ \t]|$)",
                       re.M)
_NATIVE_FRAME_RE = re.compile(r'^\s*File "(?P<path>[^"\n]+)", line (?P<line>\d+)',
                              re.M)

_DEF_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_SPAN_CACHE: dict[tuple[str, int, int], list[tuple[int, int, str, bool]]] = {}
_SPAN_CACHE_MAX = 512


# --------------------------------------------------------------------------- #
# Python symbol spans
# --------------------------------------------------------------------------- #

def _parse_spans(path: Path) -> list[tuple[int, int, str, bool]]:
    """(start, end, qualname, is_test) for every def/class in a Python file.

    `start` is the first decorator line when there are decorators. Qualnames
    follow the graph's rule: the dotted chain of enclosing defs and classes,
    including defs nested in non-definition statements (`if`, `try`, ...).
    """
    try:
        return _source_spans(path.read_bytes())
    except OSError:
        return []


def _source_spans(source: str | bytes) -> list[tuple[int, int, str, bool]]:
    """`_parse_spans` for a source text; [] when it does not parse."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    return _tree_spans(tree)


def _tree_spans(tree: ast.Module) -> list[tuple[int, int, str, bool]]:
    out: list[tuple[int, int, str, bool]] = []
    # (node, qualname prefix, inside a Test* class chain)
    stack: list[tuple[ast.AST, str, bool]] = [
        (n, "", False) for n in reversed(tree.body)]
    while stack:
        node, prefix, in_test_class = stack.pop()
        if isinstance(node, _DEF_NODES):
            qual = f"{prefix}.{node.name}" if prefix else node.name
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            end = int(getattr(node, "end_lineno", None) or node.lineno)
            is_test = (not isinstance(node, ast.ClassDef)
                       and node.name.startswith("test_")
                       and (prefix == "" or in_test_class))
            out.append((start, end, qual, is_test))
            child_test = in_test_class or (
                isinstance(node, ast.ClassDef) and node.name.startswith("Test"))
            stack.extend((c, qual, child_test) for c in reversed(node.body))
        else:
            stack.extend((c, prefix, in_test_class)
                         for c in reversed(list(ast.iter_child_nodes(node))))
    return out


def _spans_for(path: Path) -> list[tuple[int, int, str, bool]]:
    try:
        st = path.stat()
    except OSError:
        return []
    cache_key = (str(path), st.st_mtime_ns, st.st_size)
    spans = _SPAN_CACHE.get(cache_key)
    if spans is None:
        if len(_SPAN_CACHE) >= _SPAN_CACHE_MAX:
            _SPAN_CACHE.clear()
        spans = _parse_spans(path)
        _SPAN_CACHE[cache_key] = spans
    return spans


def _text_spans(source: str, tree: ast.Module | None = None
                ) -> list[tuple[int, int, str, bool]]:
    cache_key = ("\0source", len(source), hash(source))
    spans = _SPAN_CACHE.get(cache_key)
    if spans is None:
        if len(_SPAN_CACHE) >= _SPAN_CACHE_MAX:
            _SPAN_CACHE.clear()
        spans = _tree_spans(tree) if tree is not None else _source_spans(source)
        _SPAN_CACHE[cache_key] = spans
    return spans


def symbol_at(root: str | Path, rel: str, line: int, *,
              end_line: int | None = None, source: str | None = None,
              tree: ast.Module | None = None) -> str:
    """The key of the innermost def/class of `rel` that contains `line`
    (and `end_line`, when given: the lines `line..end_line`).

    `file:<rel>` for a module-level line or a non-Python file. `source` is the
    file's text to use instead of the file on disk (an edit not yet written);
    `tree` is its parsed module, when the caller has it already.
    """
    path = Path(root) / rel
    if path.suffix.lower() != ".py":
        return file_key(rel)
    last = line if end_line is None else max(line, int(end_line))
    spans = (_text_spans(source, tree) if source is not None
             else _spans_for(path))
    best: tuple[int, int, str, bool] | None = None
    for span in spans:
        start, end, _, _ = span
        if start <= line and last <= end and (
                best is None or (start, -end) > (best[0], -best[1])):
            best = span
    if best is None:
        return file_key(rel)
    return test_key(rel, best[2]) if best[3] else symbol_key(rel, best[2])


# --------------------------------------------------------------------------- #
# Traceback frames
# --------------------------------------------------------------------------- #

def _repo_rel(root: Path, raw_path: str) -> str | None:
    """The repo-relative POSIX path of a traceback path, or None if outside."""
    p = Path(raw_path)
    full = p if p.is_absolute() else root / p
    try:
        full = full.resolve()
        rel = full.relative_to(root)
    except (ValueError, OSError, RuntimeError):
        return None
    if any(part in GENERIC_SKIP_DIRS for part in rel.parts):
        return None
    if not full.is_file():
        return None
    return rel.as_posix()


def parse_frames(root: str | Path, text: str) -> tuple[list[dict[str, Any]], int]:
    """Repository frames in a traceback text, outermost first, and the count
    of frames dropped because they are outside the repository."""
    root = Path(root).resolve()
    found: list[tuple[int, str, int]] = []
    for rx in (_FRAME_RE, _NATIVE_FRAME_RE):
        for m in rx.finditer(text or ""):
            found.append((m.start(), m.group("path"), int(m.group("line"))))
    found.sort()
    frames: list[dict[str, Any]] = []
    dropped = 0
    for _, raw_path, line in found:
        rel = _repo_rel(root, raw_path.strip())
        if rel is None:
            dropped += 1
            continue
        frames.append({"file": rel, "line": line,
                       "key": symbol_at(root, rel, line)})
    return frames, dropped


# --------------------------------------------------------------------------- #
# junit XML
# --------------------------------------------------------------------------- #

def _short_message(elem: ET.Element) -> str:
    msg = elem.get("message") or ""
    if not msg.strip():
        msg = elem.text or ""
    for line in msg.splitlines():
        if line.strip():
            return line.strip()[:MESSAGE_MAX_CHARS]
    return ""


def _split_param(name: str) -> tuple[str, str | None]:
    idx = name.find("[")
    if idx > 0 and name.endswith("]"):
        return name[:idx], name[idx + 1:-1]
    return name, None


def _dotted(rel: str) -> str:
    return re.sub(r"\.py$", "", rel).replace("/", ".")


def _resolve_classname(root: Path, classname: str) -> tuple[str, list[str], bool]:
    """(file, classes, resolved) for a dotted junit classname without a file."""
    parts = [p for p in classname.split(".") if p]
    for i in range(len(parts), 0, -1):
        cand = "/".join(parts[:i]) + ".py"
        if (root / cand).is_file():
            return cand, parts[i:], True
    cut = len(parts)
    while cut > 1 and parts[cut - 1][:1].isupper():
        cut -= 1
    return "/".join(parts[:cut]) + ".py", parts[cut:], False


def _locate_case(root: Path, classname: str, name: str,
                 file_attr: str | None) -> dict[str, Any]:
    """file, classes, function name and param of one junit test case."""
    base, param = _split_param(name)
    resolved = True
    rel: str | None = None
    if file_attr:
        p = PurePosixPath(file_attr.replace(os.sep, "/"))
        if p.is_absolute():
            try:
                rel = Path(str(p)).resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                rel = None
        else:
            rel = p.as_posix()
        if rel is not None and not (root / rel).is_file():
            # pytest's rootdir is not the root; the classname may still resolve.
            rel = None
    if rel is not None:
        mod = _dotted(rel)
        if classname == mod or classname.startswith(mod + "."):
            rest = classname[len(mod):].lstrip(".")
            classes = rest.split(".") if rest else []
        else:
            _, classes, _ = _resolve_classname(root, classname)
    else:
        rel, classes, resolved = _resolve_classname(root, classname)
    return {"file": rel, "classes": classes, "base": base, "param": param,
            "resolved": resolved}


def parse_junit(root: str | Path, xml_text: str) -> dict[str, Any]:
    """Test records and collection errors from a pytest junit XML report."""
    root = Path(root).resolve()
    tests: list[dict[str, Any]] = []
    collection_errors: list[dict[str, Any]] = []
    try:
        doc = ET.fromstring(xml_text)
    except ET.ParseError as e:
        return {"tests": tests, "collection_errors": collection_errors,
                "error": f"junit XML does not parse: {e}"}
    for case in doc.iter("testcase"):
        classname = case.get("classname") or ""
        name = case.get("name") or ""
        failure = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        try:
            seconds = float(case.get("time") or 0.0)
        except ValueError:
            seconds = 0.0
        detail = failure if failure is not None else error

        if error is not None and (error.get("message") or "").startswith(
                "collection failure"):
            # classname is "" and name is the file's dotted path.
            loc = _locate_case(root, f"{classname}.{name}".strip("."), "",
                               case.get("file"))
            frames, dropped = parse_frames(root, error.text or "")
            collection_errors.append({
                "key": file_key(loc["file"]),
                "nodeid": loc["file"],
                "file": loc["file"],
                "message": _first_error_line(error.text or "")
                or _short_message(error),
                "frames": frames,
                "frames_dropped": dropped,
            })
            continue
        if (skipped is not None and not classname
                and (skipped.get("message") or "").startswith(
                    "collection skipped")):
            loc = _locate_case(root, name, "", case.get("file"))
            tests.append({
                "key": file_key(loc["file"]), "nodeid": loc["file"],
                "file": loc["file"], "qualname": "", "param": None,
                "outcome": "skipped", "seconds": seconds,
                "message": _short_message(skipped), "frames": [],
                "frames_dropped": 0, "resolved": loc["resolved"],
            })
            continue

        loc = _locate_case(root, classname, name, case.get("file"))
        qualname = ".".join([*loc["classes"], loc["base"]])
        if failure is not None:
            outcome = "failed"
        elif error is not None:
            outcome = "error"
        elif skipped is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        message = ""
        frames: list[dict[str, Any]] = []
        dropped = 0
        if detail is not None:
            message = _short_message(detail)
            frames, dropped = parse_frames(root, detail.text or "")
        elif skipped is not None:
            message = _short_message(skipped)
        rec: dict[str, Any] = {
            "key": test_key(loc["file"], qualname),
            "nodeid": "::".join([loc["file"], *loc["classes"], name]),
            "file": loc["file"],
            "qualname": qualname,
            "param": loc["param"],
            "outcome": outcome,
            "seconds": seconds,
            "message": message,
            "frames": frames,
            "frames_dropped": dropped,
            "resolved": loc["resolved"],
        }
        line = case.get("line")
        if line and line.isdigit():
            rec["line"] = int(line) + 1  # junit `line` is 0-based
        tests.append(rec)
    return {"tests": tests, "collection_errors": collection_errors}


def _first_error_line(text: str) -> str:
    """The first `E   ...` line of a pytest long representation."""
    for line in text.splitlines():
        if line.startswith("E ") and line[1:].strip():
            return line[1:].strip()[:MESSAGE_MAX_CHARS]
    return ""


# --------------------------------------------------------------------------- #
# Running pytest
# --------------------------------------------------------------------------- #

def default_python(root: str | Path) -> str:
    venv = Path(root) / ".venv" / "bin" / "python"
    return str(venv) if venv.exists() else sys.executable


def _kill_group(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


# The most pytest output lines `run_tests(tail_lines=0)` keeps.
MAX_OUTPUT_LINES = 50000


def _output_lines(output: str, tail_lines: int) -> str:
    rows = output.splitlines()
    if tail_lines > 0:
        return "\n".join(rows[-tail_lines:])
    if len(rows) <= MAX_OUTPUT_LINES:
        return "\n".join(rows)
    half = MAX_OUTPUT_LINES // 2
    return "\n".join([*rows[:half],
                      f"... ({len(rows) - 2 * half} lines not kept) ...",
                      *rows[-half:]])


def run_tests(root: str | Path, selectors: list[str], *,
              python: str | None = None, timeout_s: float = 300,
              env: dict | None = None, inherit: bool = True,
              extra_args: Iterable[str] = (),
              tail_lines: int = OUTPUT_TAIL_LINES) -> dict[str, Any]:
    """Run pytest on `selectors` in `root` and return the results as keys.

    `output_tail` is the last `tail_lines` lines of pytest's output; with
    `tail_lines=0` it is the whole output up to `MAX_OUTPUT_LINES` (beyond
    that its first and last halves, with a marker line between them).

    The environment is this process's, updated with `env`; with
    `inherit=False` it is `env` alone (an empty one without it). Either way
    `PYTHONDONTWRITEBYTECODE=1` and `PWD=<root>` are set.

    `ok` is True only when pytest exits 0. Exit code 5 (no tests collected)
    has `status` "no_tests_collected" and `ok` False. On timeout the process
    group gets SIGTERM, then SIGKILL after `KILL_GRACE_S` seconds.
    """
    root = Path(root).resolve()
    python = python or default_python(root)
    tmpdir = Path(tempfile.mkdtemp(prefix="ozagia_check_"))
    xml_path = tmpdir / "junit.xml"
    cmd = [python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
           f"--junitxml={xml_path}", "-o", "junit_family=xunit1",
           *list(extra_args), *list(selectors)]
    run_env = dict(os.environ) if inherit else {}
    if env:
        run_env.update({str(k): str(v) for k, v in env.items()})
    run_env["PYTHONDONTWRITEBYTECODE"] = "1"
    run_env["PWD"] = str(root)

    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(root), env=run_env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True)
        try:
            out, _ = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_group(proc.pid, signal.SIGTERM)
            try:
                out, _ = proc.communicate(timeout=KILL_GRACE_S)
            except subprocess.TimeoutExpired:
                _kill_group(proc.pid, signal.SIGKILL)
                try:
                    out, _ = proc.communicate(timeout=KILL_GRACE_S)
                except subprocess.TimeoutExpired:
                    # A process that left the group still holds the pipe.
                    proc.kill()
                    out = b""
            # Members that ignored SIGTERM while pytest exited.
            _kill_group(proc.pid, signal.SIGKILL)
        exit_code = proc.returncode
        seconds = round(time.monotonic() - t0, 3)
        output = (out or b"").decode("utf-8", errors="replace")
        xml_text = xml_path.read_text(encoding="utf-8") if xml_path.exists() else ""
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    parsed = (parse_junit(root, xml_text) if xml_text
              else {"tests": [], "collection_errors": []})
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    for t in parsed["tests"]:
        counts[t["outcome"]] += 1
    if timed_out:
        status = "timed_out"
    else:
        status = EXIT_STATUS.get(exit_code, f"exit_{exit_code}")
    result: dict[str, Any] = {
        "ok": exit_code == 0 and not timed_out,
        "status": status,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "seconds": seconds,
        "counts": counts,
        "tests": parsed["tests"],
        "collection_errors": parsed["collection_errors"],
        "output_tail": _output_lines(output, int(tail_lines)),
        "command": cmd,
    }
    if status == "no_tests_collected":
        result["error"] = "no tests collected (pytest exit code 5)"
    elif timed_out:
        result["error"] = f"timed out after {timeout_s} s; process group killed"
    elif not xml_text:
        result["error"] = "pytest wrote no junit report"
    elif parsed.get("error"):
        result["error"] = parsed["error"]
    return result


# --------------------------------------------------------------------------- #
# Keys -> selectors
# --------------------------------------------------------------------------- #

def _is_test_file(rel: str) -> bool:
    name = PurePosixPath(rel).name
    return name.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test.py"))


def resolve_selectors(root: str | Path, keys: list[str]) -> dict[str, Any]:
    """pytest selectors for graph keys, and the keys that have none.

    `test:<rel>::A.b` -> `<rel>::A::b`; `file:<rel>` of a test file -> `<rel>`.
    Every other key is returned in `ignored` with a reason.
    """
    root = Path(root).resolve()
    selectors: list[str] = []
    ignored: list[dict[str, str]] = []
    for key in keys:
        try:
            kind, *parts = parse_key(str(key))
        except ValueError:
            ignored.append({"key": str(key), "reason": "not a node key"})
            continue
        if kind == "test" and len(parts) == 2 and parts[0] and parts[1]:
            rel, qual = parts
            sel = "::".join([rel, *qual.split(".")])
        elif kind == "file" and len(parts) == 1 and parts[0]:
            rel = parts[0]
            if not _is_test_file(rel):
                ignored.append({"key": key, "reason": "not a test file"})
                continue
            sel = rel
        else:
            ignored.append({"key": key,
                            "reason": f"{kind}: keys have no test selector"})
            continue
        if not (root / rel).is_file():
            ignored.append({"key": key, "reason": f"no such file: {rel}"})
            continue
        if sel not in selectors:
            selectors.append(sel)
    return {"selectors": selectors, "ignored": ignored}


def selectors_for_keys(root: str | Path, keys: list[str]) -> list[str]:
    """pytest node ids for `test:` keys and test-file `file:` keys.

    Other keys are ignored; `resolve_selectors` reports them.
    """
    return resolve_selectors(root, keys)["selectors"]


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _summary(result: dict[str, Any], ignored: list[dict[str, str]]) -> str:
    c = result["counts"]
    lines = [f"{result['status']}: exit {result['exit_code']}, "
             f"{result['seconds']} s, {c['passed']} passed, {c['failed']} failed, "
             f"{c['error']} error, {c['skipped']} skipped, "
             f"{len(result['collection_errors'])} collection errors"]
    if result.get("error"):
        lines.append(f"  {result['error']}")
    for item in ignored:
        lines.append(f"  ignored {item['key']}: {item['reason']}")
    for err in result["collection_errors"]:
        lines.append(f"  COLLECT {err['file']}: {err['message']}")
    for t in result["tests"]:
        if t["outcome"] in ("failed", "error"):
            lines.append(f"  {t['outcome'].upper()} {t['nodeid']}: {t['message']}")
            for fr in t["frames"]:
                lines.append(f"      {fr['file']}:{fr['line']}  {fr['key']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m ozagia.check",
        description="Run pytest and report results as graph keys.")
    ap.add_argument("selectors", nargs="*",
                    help="pytest selectors, or test:/file: keys")
    ap.add_argument("--root", default=".")
    ap.add_argument("--python", default=None)
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--json", action="store_true")
    ap.add_argument('--changed', action='store_true', help='plan and run local Python tests for workspace changes since HEAD')
    ap.add_argument('--integrated',action='store_true',help='run local Python checks for the clean HEAD change against its first parent')
    ap.add_argument('--integration-base',metavar='COMMIT',help='with --integrated or --ozagia, select the full change since a pinned ancestor of HEAD')
    ap.add_argument(
        "--sdk-roles",
        action="store_true",
        help="self-check committed Ozma SDK role files locally without watcher setup",
    )
    ap.add_argument(
        "--preview-reverse",
        action="store_true",
        help="with --sdk-roles, preview and test missing reverse coverage in scratch",
    )
    ap.add_argument('--events', action='store_true', help='with --sdk-roles, read local wake lines and select preview or verification from HEAD')
    ap.add_argument('--watch', action='store_true', help='with --sdk-roles, process local Git HEAD changes in the foreground')
    ap.add_argument('--standby', action='store_true', help='with --watch, wait for the current checkout listener to release ownership')
    ap.add_argument('--handoff-barrier', action='store_true',help='wait for a bounded local handoff signal after acquiring checkout ownership')
    ap.add_argument('--once', action='store_true', help='with --watch, release checkout ownership after one assessment')
    ap.add_argument('--heavy-lock',metavar='FILE',help='with --watch, take an existing shared lock during each SDK assessment')
    ap.add_argument('--rehearse',action='store_true',help='reconstruct and verify a committed SDK role change in private Git state')
    ap.add_argument('--media',metavar='CONTROLLER',help='with SDK events or watch, compare the controller checkout and run reviewed media tests')
    ap.add_argument('--ozmaos',metavar='CHECKOUT',help='with SDK events or watch, run reviewed offline OS lease tests')
    ap.add_argument('--ozagia',nargs=2,metavar=('CHECKOUT','REVISION'),help='with SDK events or watch, check a trusted clean Ozagia integration at an explicit commit')
    ap.add_argument('--ozagia-comparison',nargs=2,metavar=('REPORT','SHA256'),help='compare a separately pinned integrated JSON report against the Ozagia self-check')
    ap.add_argument('--overview-successor',metavar='COMMIT',help='compare a rehearsed overview repair to the pinned direct successor of --ozagia')
    ap.add_argument('--prepare-storage',action='store_true',help='with SDK events or watch, verify pending storage tests in another process and create a private candidate')
    ap.add_argument('--review-dir',help='with --prepare-storage, export a detached two-commit checkout under an existing private directory')
    ap.add_argument('--discover-ci',action='store_true',help='with SDK events or watch, read GitHub push metadata when HEAD matches origin/main')
    ap.add_argument('--workflow-event',metavar='FILE',help='with --watch --discover-ci, wake on a local SDK workflow_run completion notice')
    ap.add_argument('--hosted-ci',nargs=3,metavar=('STATE','PLAN','PIN'),help='with --discover-ci, compare separately reviewed SDK evidence and watcher records')
    ap.add_argument('--os-ci',nargs=4,metavar=('BRANCH','EVENT','RUN','ATTEMPT'),help='with --ozmaos, read the exact Rust Core job inventory')
    ap.add_argument('--local-review',action='store_true',help='with --review-dir, request advisory review from the local Glimmer gateway')
    ap.add_argument('--coordinator-checkout',help='with --local-review, stage a private review ref in a clean offline clone at the candidate base')
    ap.add_argument('--compare-tracking',action='store_true',help='compare a separately pinned SDK main integration without moving the worker checkout')
    ap.add_argument('--portfolio-tracking',action='store_true',help='read the portfolio SDK tracking ref and objects instead of the private clone tracking ref')
    ap.add_argument('--wait-publication',action='store_true',help='with --watch --once --hosted-ci, wait up to 30 minutes for missing portfolio evidence')
    ap.add_argument('--overview-bundle',metavar='DIR',help='export a rehearsed overview fix into a private directory')
    ap.add_argument('--verify-overview-bundle',action='store_true',help='verify the repaired integration range privately during SDK watch')
    ap.add_argument('--overview-route-manifest',help='supply reviewed offline B4 inputs for private overview verification')
    ap.add_argument('--overview-transfer',metavar='CONTROLS',help='exercise a private leased repair ref after overview verification')
    ap.add_argument('--lease-comparison', action='store_true', help='compare pinned G08 resource lease models offline')
    ap.add_argument('--g08', action='store_true', help='compare pinned G08 lease and dependency replacement semantics')
    ap.add_argument('--schema-readers',metavar='PACKAGES',help='run pinned C0 migration readers with the reviewed offline Python packages')
    ap.add_argument('--portfolio-readers',metavar='PORTFOLIO',help='rank supported offline SDK comparisons from the confirmed portfolio')
    args = ap.parse_args(argv)
    if args.portfolio_readers is not None and not (args.portfolio_readers and args.sdk_roles and (args.watch or args.events) and not args.g08 and not args.lease_comparison):
        ap.error('--portfolio-readers requires SDK events or watch and selects G08 from the queue')
    if args.schema_readers is not None and not (args.schema_readers and args.sdk_roles and (args.watch or args.events)):
        ap.error('--schema-readers requires --sdk-roles and --watch or --events')
    if (args.lease_comparison or args.g08) and not (args.sdk_roles and (args.watch or args.events)):
        ap.error('--lease-comparison and --g08 require --sdk-roles and --watch or --events')
    if args.overview_transfer is not None and not (args.verify_overview_bundle and args.overview_transfer):
        ap.error('--overview-transfer requires --verify-overview-bundle and a controls directory')
    if args.overview_route_manifest and not args.verify_overview_bundle:
        ap.error('--overview-route-manifest requires --verify-overview-bundle')
    if args.verify_overview_bundle and not (args.overview_bundle and args.watch and args.heavy_lock):
        ap.error('--verify-overview-bundle requires --watch, --overview-bundle and --heavy-lock')
    if args.overview_bundle is not None and not (args.ozagia and args.overview_bundle and (args.watch or args.events)):
        ap.error('--overview-bundle requires --ozagia with --watch or --events and a private directory')
    if args.overview_successor is not None and not (args.ozagia and re.fullmatch('[a-f0-9]{40}',args.overview_successor)):
        ap.error('--overview-successor requires --ozagia and a full commit ID')
    if args.wait_publication and not (args.once and args.watch and args.hosted_ci):
        ap.error('--wait-publication requires --watch --once --hosted-ci')
    if args.portfolio_tracking and not args.compare_tracking:
        ap.error('--portfolio-tracking requires --compare-tracking')
    if args.compare_tracking and not (args.watch and args.prepare_storage and args.hosted_ci):
        ap.error('--compare-tracking requires --watch --prepare-storage --hosted-ci')
    if args.heavy_lock and not args.watch:
        ap.error('--heavy-lock requires --watch')
    if args.workflow_event and not (args.watch and args.discover_ci):
        ap.error('--workflow-event requires --watch --discover-ci')
    if args.coordinator_checkout and not args.local_review:
        ap.error('--coordinator-checkout requires --local-review')
    if args.local_review and not args.review_dir:
        ap.error('--local-review requires --review-dir')
    if args.os_ci and not args.ozmaos:
        ap.error('--os-ci requires --ozmaos')
    if args.hosted_ci and not args.discover_ci:
        ap.error('--hosted-ci requires --discover-ci')
    if args.discover_ci and not (args.events or args.watch):
        ap.error('--discover-ci requires --events or --watch')
    if args.review_dir and not args.prepare_storage:
        ap.error('--review-dir requires --prepare-storage')
    if args.prepare_storage and not (args.events or args.watch):
        ap.error('--prepare-storage requires --events or --watch')
    if args.ozagia and not (args.events or args.watch):
        ap.error('--ozagia requires --events or --watch')
    if args.ozagia_comparison:
        if not args.ozagia:
            ap.error('--ozagia-comparison requires --ozagia')
        args.ozagia.extend(args.ozagia_comparison)
    if args.ozmaos is not None and not (args.events or args.watch):
        ap.error('--ozmaos requires --events or --watch')
    if args.media is not None and not (args.events or args.watch):
        ap.error('--media requires --events or --watch')
    if args.handoff_barrier and not (args.watch and args.once and args.heavy_lock):
        ap.error('--handoff-barrier requires --watch --once --heavy-lock')
    if args.standby and not args.watch:
        ap.error('--standby requires --watch')
    if args.once and not args.watch:
        ap.error('--once requires --watch')
    if args.rehearse and (not args.sdk_roles or args.watch or args.events or args.preview_reverse):
        ap.error('--rehearse requires --sdk-roles alone')
    if args.watch and (not args.sdk_roles or args.preview_reverse or args.events):
        ap.error('--watch requires --sdk-roles alone')
    if args.events and (not args.sdk_roles or args.preview_reverse):
        ap.error('--events requires --sdk-roles and selects the work itself')
    selection = None
    if args.integration_base is not None and not args.integrated:
        if not args.ozagia:
            ap.error('--integration-base requires --integrated or --ozagia')
        args.ozagia.append(args.integration_base)
    if args.integrated and args.changed:
        ap.error('--integrated and --changed select different changes')
    if args.changed or args.integrated:
        from ozagia.core import testing
        if args.sdk_roles or args.selectors:
            ap.error('change-based checks select their own test paths')
        root = Path(args.root).resolve()
        def held():
            return any(os.path.lexists(d / marker) for d in (root, root / '.ozagia')
                       for marker in ('STOP', 'PAUSE'))
        def clean_head():
            from ozagia.core.migration_delivery import original
            revision=original(root,'rev-parse','--verify','HEAD').decode().strip()
            if original(root,'status','--porcelain','--untracked-files=normal'):
                raise ValueError('integrated checks require a clean checkout')
            return revision
        try:
            if held():
                raise ValueError('STOP or PAUSE is set')
            comparison={}
            if args.integrated:
                from ozagia.core.migration_delivery import original
                revision=clean_head()
                parent=original(root,'rev-parse','--verify',revision+'^1').decode().strip()
                if args.integration_base is not None:
                    base=args.integration_base
                    if (len(base)!=40 or any(c not in '0123456789abcdef' for c in base)
                            or base==revision or original(root,'merge-base',base,revision).decode().strip()!=base):
                        raise ValueError('integration base must be a full ancestor commit distinct from HEAD')
                    parent=base
                comparison=dict(base=parent,head=revision)
            changed = testing.changed_files(root,**comparison)
            policy = testing.load_policy(root, paths=changed)
            if policy.sources.get('fallback') == 'default' and policy.mode == 'affected':
                policy = testing.with_overrides(policy, fallback='affected_with_warning')
            selection = testing.plan(root, policy=policy, changed=changed,**comparison)
            if selection['refused'] or not selection['changed_files']:
                raise ValueError('test plan refused or no workspace changes')
            selected = [p for p in selection['selected_files'] if p.endswith('.py')]
            unavailable = sorted(set(selection['selected_files']) - set(selected))
            if not selected or any('::' in p or
                                   not (root / p).is_file() or (root / p).resolve() != root / p
                                   or not (root / p).is_relative_to(root) for p in selected):
                raise ValueError('no runnable Python selection')
            args.selectors = ['./' + p for p in selected]
            args.timeout = min(selection['timeout_s'], args.timeout)
            if held() or (args.integrated and clean_head()!=revision):
                raise ValueError('paused or checkout changed')
        except (ValueError, OSError,subprocess.SubprocessError) as exc:
            print(f'Local check not started: {exc}', file=sys.stderr)
            return 2

    if args.preview_reverse and not args.sdk_roles:
        ap.error("--preview-reverse needs --sdk-roles")
    if args.sdk_roles:
        if args.selectors or args.python or args.timeout != 300:
            ap.error("--sdk-roles uses the fixed SDK suite and sandbox")
        from ozagia.integrations.ozma.local_sdk_workers import solo
        from ozagia.core.code_review import CodeReviewError

        try:
            if args.rehearse:
                from ozagia.integrations.ozma.sdk_integration import rehearse
                print(json.dumps(rehearse(args.root),sort_keys=True))
                return 0
            if args.watch or args.events:
                from ozagia.integrations.ozma.sdk_events import listen,watch
                from ozagia.integrations.ozma.sdk_local_review import reviewer
                local_key=os.environ.pop('OZAGIA_LOCAL_REVIEW_KEY',None)
                options=dict(media=args.media,ozmaos=args.ozmaos,ozagia=args.ozagia,
                             prepare=args.prepare_storage,review_dir=args.review_dir,
                             discover=args.discover_ci,hosted=args.hosted_ci,os_ci=args.os_ci,
                             reviewer=reviewer(local_key) if args.local_review else None,
                             coordinator=args.coordinator_checkout)
                if args.overview_successor:
                    options['repair_revision']=args.overview_successor
                if args.overview_bundle:
                    options['bundle_dir']=args.overview_bundle
                if args.lease_comparison:
                    options['lease_comparison']=True
                if args.g08:
                    options['g08']=True
                if args.schema_readers:
                    options['schema_packages']=args.schema_readers
                if args.portfolio_readers:
                    options['portfolio_readers']=args.portfolio_readers
                if args.watch:
                    if args.verify_overview_bundle:
                        options['verify_bundle']=True
                        options['overview_route']=args.overview_route_manifest
                        options['transfer_controls']=args.overview_transfer
                    if args.wait_publication:
                        options['wait_publication']=True
                    if args.compare_tracking:
                        options['compare_tracking']=True
                    if args.portfolio_tracking:
                        options['portfolio_tracking']=True
                    if args.once:
                        options['once']=True
                    if args.heavy_lock:
                        options['heavy_lock']=args.heavy_lock
                    if args.workflow_event:
                        options['workflow_event']=args.workflow_event
                    if args.handoff_barrier:
                        options['handoff_barrier']=True
                    return watch(args.root,standby=args.standby,**options)
                return listen(args.root,sys.stdin,**options)
            report = solo(args.root, preview=args.preview_reverse)
        except (ValueError, OSError, subprocess.SubprocessError, CodeReviewError) as exc:
            print(f"SDK self-check incomplete: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(
                f"SDK self-check at {report['revision']}: {report['status']}; "
                f"{len(report['files'])} committed files matched, {len(report.get('passed', []))} tests passed. "
                + report.get("reason", "")
            )
            if report.get('consumer'):
                print('Local mock consumer: writer release, takeover and stale writer exclusion passed.')
            if report.get("preview"):
                print(report["preview"], end="")
        return 0 if report["status"] == "passed" else 2

    plain = [s for s in args.selectors
             if not s.startswith(("test:", "file:", "sym:", "doc:", "text:"))]
    keyed = [s for s in args.selectors if s not in plain]
    resolved = resolve_selectors(args.root, keyed)
    selectors = plain + resolved["selectors"]
    if keyed and not selectors:
        print("no selectors: every key was ignored", file=sys.stderr)
        for item in resolved["ignored"]:
            print(f"  {item['key']}: {item['reason']}", file=sys.stderr)
        return 4
    test_env = None
    if args.integrated and (root / 'src/ozagia/__init__.py').is_file():
        # A separate clean worktree may share the invoking editable install.
        source = root / 'src'
        expected = source / 'ozagia/__init__.py'
        test_env = {'PYTHONPATH': str(source)}
        try:
            loaded = subprocess.check_output(
                [args.python or default_python(root), '-B', '-c',
                 'import ozagia; print(ozagia.__file__)'],
                cwd=root, env=dict(os.environ, **test_env), timeout=15, text=True,
            ).strip()
            if Path(loaded).resolve(strict=True) != expected or held() or clean_head() != revision:
                raise ValueError('checkout import or revision changed')
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            print(f'Local check not started: {exc}', file=sys.stderr)
            return 2
        comparison['ozagia_source'] = str(expected.relative_to(root))
    result = run_tests(args.root, selectors, python=args.python,
                       timeout_s=args.timeout, env=test_env)
    result["ignored_keys"] = resolved["ignored"]
    result['verification'] = 'self-check'
    result['independent_review'] = False
    if selection is not None:
        if args.integrated:
            result['integration']=comparison
            try:
                if held() or clean_head() != revision:
                    raise ValueError('paused or checkout changed')
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                result.update(ok=False,status='incomplete',reason=str(exc),exit_code=2)
        result['selection'] = selection
        result['unsupported_files'] = unavailable
        reported = {test['file'] for test in result['tests'] if test.get('file')}
        result['reported_files'] = sorted(set(selected) & reported)
        result['unreported_files'] = sorted(set(selected) - reported)
        if result['unreported_files']:
            selection['warnings'].append('No test results reported for: ' + ', '.join(result['unreported_files']))
        if unavailable and result['ok']:
            result.update(ok=False, status='incomplete')
        if not args.json:
            print(f"Self-check: {len(result['reported_files'])}/{len(args.selectors)} selected files reported tests; "
                  f"mode {selection['mode']}; fallback {selection['fallback_used']}; "
                  f"{len(unavailable)} unsupported files")
            for warning in selection['warnings']:
                print(warning, file=sys.stderr)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(_summary(result, resolved["ignored"]))
    if result["timed_out"]:
        return 124
    if selection is not None and unavailable and result['exit_code'] == 0:
        return 2
    return int(result["exit_code"] or 0)


if __name__ == "__main__":
    raise SystemExit(main())
