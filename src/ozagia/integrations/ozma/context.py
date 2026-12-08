"""Read-only task context for a caller that already owns a DevMemory snapshot.

No target project or adapter is imported, no snapshot is built and no model is called.
The caller remains responsible for timeouts and any network transport.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ozagia.core.bounded_read import read_bytes
from ozagia.core.memory import DevMemory
from ozagia.core import memory as memory_module
from ozagia.config import ConfigError, load_project_config

_UNSAFE_PATH = re.compile(r"^[/~]|[:\\\x00-\x1f\x7f-\x9f]|(?:^|/)(?:\.{1,2}|[.]git)(?:/|\Z)|//|/\Z",
                          re.IGNORECASE | re.ASCII)
_NONSPACE = re.compile(r"[^\x09-\x0d\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]")
_SECRET_PATH = re.compile(r"(^|[./_-])(?:env|credentials?|secrets?|passwords?|id_rsa|id_ed25519)(?=$|[./_-])",
                          re.IGNORECASE)
_SECRET_TEXT = re.compile(
    r"-----BEGIN [^\r\n]*PRIVATE KEY-----|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[baprs]-)[A-Za-z0-9_-]{12,}|"
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|"
    r"\bbearer\s+[A-Za-z0-9._~+/-]{8,}|\w+://[^\s/:]+:[^\s/@]+@|"
    r"\b(?:[\w-]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|private[_-]?key))"
    r"\s*['\"]?\s*[:=]", re.IGNORECASE)
_SOURCE_SUFFIXES = frozenset({".py", ".pyi", ".rs", ".go", ".c", ".h", ".cpp", ".hpp", ".java",
                              ".kt", ".js", ".jsx", ".ts", ".tsx", ".rb", ".lua", ".swift", ".md", ".rst"})


def validate_context_approvals(approvals: Sequence[str]) -> dict[str, str]:
    """Parse operator-reviewed ``path=sha256`` approvals (up to 100 files)."""
    if len(approvals) > 100:
        raise ValueError("at most 100 repository context approvals are supported")
    checked = {}
    for approval in approvals:
        path, separator, digest = approval.rpartition("=")
        if (not separator or not _eligible_path(path) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)
                or path in checked):
            raise ValueError("invalid or duplicate repository context path=sha256 approval")
        checked[path] = digest.lower()
    return checked


def _eligible_path(path: str) -> bool:
    return bool(path and not re.search(r"[\ud800-\udfff]", path)
                and not _UNSAFE_PATH.search(path) and not _SECRET_PATH.search(path)
                and not any(part.startswith(".") for part in path.split("/"))
                and Path(path).suffix.lower() in _SOURCE_SUFFIXES)


def _approved_items(memory: DevMemory, root: Path, task: str, approvals: Mapping[str, str],
                    limit: int) -> list[dict[str, Any]]:
    indexed = {node.get("attrs", {}).get("path"): nid for nid, node in memory.nodes.items()
               if node.get("type") == "File" and isinstance(node.get("attrs", {}).get("path"), str)}
    paths = [path for path in approvals if path in indexed and _eligible_path(path)]
    if not paths:
        return []
    # Use Git's actual exclude rules, including global excludes and tracked
    # files matched by an ignore rule. Errors or a changed policy fail closed.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    query = b"\0".join(os.fsencode(path) for path in paths) + b"\0"

    def ignored() -> set[bytes] | None:
        try:
            check = subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", "-z", "--stdin"],
                                   input=query, capture_output=True, timeout=3, env=env, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        return set(check.stdout.split(b"\0")) if check.returncode in (0, 1) else None

    excluded = ignored()
    if excluded is None:
        return []
    matches = []
    terms = set(re.findall(r"\w+", task.lower()))
    for path in sorted(paths):
        if os.fsencode(path) in excluded:
            continue
        try:
            raw = read_bytes(root, root / path, 128 * 1024)
            text = raw.decode("utf-8")
        except (OSError, ValueError):
            continue
        if (hashlib.sha256(raw).hexdigest() != approvals[path] or "\0" in text
                or _SECRET_TEXT.search(text)):
            continue
        lines = text.splitlines()
        if not lines:
            continue
        scores = [len(terms.intersection(re.findall(r"\w+", line.lower()))) for line in lines]
        best = max(range(len(lines)), key=scores.__getitem__)
        score = scores[best] + len(terms.intersection(re.findall(r"\w+", path.lower())))
        if not score:
            continue
        start, end = max(0, best - 2), min(len(lines), best + 25)
        matches.append((-score, path, {"node": {"id": indexed[path], "type": "File", "label": path},
                                      "why": "matched task in operator-approved source",
                                      "attrs": {}, "related": {}, "snippet": {
                                          "path": path, "lines": f"{start + 1}-{end}",
                                          "text": "\n".join(lines[start:end]),
                                      }}))
    if ignored() != excluded:
        return []
    return [item for _, _, item in sorted(matches)[:limit]]


def sdk_task_context(memory: DevMemory, task: str, *, approved_paths: Mapping[str, str],
                     budget_tokens: int = 1500, max_items: int = 8, allow_stale: bool = False) -> dict[str, Any]:
    """SDK binding: disclose only independently verified, approved source excerpts."""
    result = _task_context(memory, task, budget_tokens, max_items, allow_stale, approved_paths)
    snapshot = result["snapshot"]
    # Never export raw Git/config errors (which can include arbitrary text or
    # paths) or any private graph metadata on the native binding.
    public = {"freshness": snapshot["freshness"], "verification_errors": (
        ["repository observation could not be fully verified"] if snapshot.get("verification_errors") else [])}
    if result["ok"]:
        public.update({key: snapshot.get(key) for key in (
            "root", "snapshot_root", "head", "snapshot_head", "current_tree_digest")})
    result["snapshot"] = public
    return result


def task_context(memory: DevMemory, task: str, *, budget_tokens: int = 1500,
                 max_items: int = 8, allow_stale: bool = False) -> dict[str, Any]:
    """Return versioned context with an approximate snippet budget and freshness.

    The budget limits snippet characters to four per estimated token; it does
    not include JSON, metadata or other fields, and is not a tokenizer limit.
    Freshness is a best-effort point-in-time check, not a filesystem lock.

    Adapter watch patterns are not recorded in snapshots, so repositories with
    configured adapters may require ``allow_stale=True`` even after indexing.
    That opt-in only applies to snapshots belonging to the selected checkout.
    Context source and config reads require no-follow directory handles; files
    outside the checkout (including external config overrides) are not read.
    """
    return _task_context(memory, task, budget_tokens, max_items, allow_stale, None)


def _task_context(memory, task, budget_tokens, max_items, allow_stale, approved_paths):
    native = approved_paths is not None
    if not isinstance(task, str) or not (_NONSPACE.search(task) if native else task.strip()):
        raise ValueError("task must be a non-empty string")
    if native and len(task) > 4096:
        raise ValueError("task must be at most 4096 characters")
    try:
        task.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("task must be valid UTF-8 text") from None
    if isinstance(budget_tokens, bool) or not isinstance(budget_tokens, int) or not 1 <= budget_tokens <= 32000:
        raise ValueError("budget_tokens must be an integer between 1 and 32000")
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 100:
        raise ValueError("max_items must be an integer between 1 and 100")
    if not isinstance(allow_stale, bool):
        raise ValueError("allow_stale must be a boolean")

    # Take independent observations at both sides of context assembly, without
    # loading adapters or affecting the caller's shared staleness memo.
    root = Path(memory.raw_repo_root).absolute()
    snapshot = memory.staleness(force=True, allow_project_adapters=False, scoped_root=root)
    freshness = {"fresh": "current", "stale": "stale", "unknown": "unknown"}[
        snapshot["freshness"]]
    # Memory's digest uses module-level configuration chosen at import time.
    # Do not certify another checkout with different digest scope as current.
    try:
        config = load_project_config(root, scoped_reads=True)
        if (tuple(config.source_dirs) != tuple(memory_module.SOURCE_DIRS)
                or tuple(config.test_dirs) != tuple(memory_module.TEST_DIRS)
                or set(config.memory_skip_dirs) != set(memory_module.SKIP_PARTS)):
            snapshot = dict(snapshot)
            snapshot["verification_errors"] = [*snapshot.get("verification_errors", []),
                "repository index configuration differs from the loaded memory configuration"]
            if freshness == "current":
                freshness = "unknown"
                snapshot["freshness"] = "unknown"
    except (ConfigError, OSError) as exc:
        snapshot = dict(snapshot)
        snapshot["verification_errors"] = [*snapshot.get("verification_errors", []),
                                             f"cannot load repository configuration: {exc}"]
        if freshness == "current":
            freshness = "unknown"
            snapshot["freshness"] = "unknown"
    result: dict[str, Any] = {
        "version": 1, "ok": False, "task": task,
        "freshness": freshness, "snapshot": snapshot,
        "freshness_note": "Point-in-time git tree check; changes can occur after the check.",
        "budget": {"snippet_char_limit": budget_tokens * 4,
                   "estimated_tokens_requested": budget_tokens,
                   "scope": "snippet text only; excludes response metadata"},
        "items": [],
    }
    if (snapshot.get("root_mismatch") or not snapshot.get("snapshot_root")
            or (native and (snapshot.get("root") != str(root) or snapshot["snapshot_root"] != str(root)))
            or snapshot.get("root", str(root)) != str(root)):
        return _withhold_unowned_snapshot(result, snapshot)
    if freshness != "current" and not allow_stale:
        result["error"] = "snapshot is stale or freshness cannot be verified"
        return result

    if native:
        pack = {"items": _approved_items(memory, root, task, approved_paths, max_items)}
    else:
        pack = memory.context(task, max_items=max_items, max_chars=budget_tokens * 4,
                              budget_tokens=budget_tokens, allow_project_adapters=False,
                              scoped_root=root)
    after = memory.staleness(force=True, allow_project_adapters=False, scoped_root=root)
    changed_root = any(snapshot.get(key) != after.get(key)
                       for key in ("root", "snapshot_root"))
    if changed_root or after.get("root_mismatch") or not after.get("snapshot_root"):
        return _withhold_unowned_snapshot(result, after)
    changed_head = any(snapshot.get(key) != after.get(key)
                       for key in ("head", "snapshot_head"))
    changed_tree = snapshot.get("tree_changed") != after.get("tree_changed")
    digest_tracked = ("current_tree_digest" in snapshot
                      or "current_tree_digest" in after)
    before_digest = snapshot.get("current_tree_digest")
    after_digest = after.get("current_tree_digest")
    changed_digest = digest_tracked and before_digest != after_digest
    missing_digest = (digest_tracked and freshness == "current"
                      and (before_digest is None or after_digest is None))
    lost_freshness = freshness == "current" and after.get("freshness") != "fresh"
    if changed_head or changed_tree or changed_digest or missing_digest or lost_freshness:
        after = dict(after)
        errors = list(after.get("verification_errors", []))
        errors.append("repository changed or could not be verified during context assembly")
        after["verification_errors"] = errors
        after["freshness"] = "unknown"
        result.update(ok=False, freshness="unknown", snapshot=after,
                      error="repository changed during context assembly")
        return result
    remaining = budget_tokens * 4
    items = []
    for item in pack.get("items", []):
        snippet = dict(item.get("snippet") or {})
        # Failure summaries and adapter records can carry a display path that
        # is not a repository citation. Keep their text, not that locator.
        path = snippet.get("path") or ""
        if not isinstance(path, str) or _UNSAFE_PATH.search(path):
            path = ""
        snippet["path"] = path
        text = str(snippet.get("text") or "")
        snippet["text"] = text[:remaining]
        snippet["truncated_by_provider"] = len(text) > remaining
        snippet["estimated_tokens"] = (len(snippet["text"]) + 3) // 4
        remaining -= len(snippet["text"])
        items.append({**item, "snippet": snippet})
        if remaining <= 0:
            break
    result.update(ok=True, items=items)
    result["budget"]["snippet_chars"] = budget_tokens * 4 - remaining
    return result


def _withhold_unowned_snapshot(result: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    error = "snapshot does not belong to the selected repository"
    result.update(freshness="unknown", error=error, snapshot={
        "freshness": "unknown",
        "root_mismatch": bool(snapshot.get("root_mismatch")),
        "verification_errors": [error],
    })
    return result
