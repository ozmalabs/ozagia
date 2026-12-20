"""Explicit persistence for the single graph-owned Rust source pair."""

from __future__ import annotations

import difflib
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path

from ozagia.edit import txn
from . import model

_GRAPH = "program.json"
_SOURCE = "src/lib.rs"


def _read(root: Path):
    root = Path(root).absolute()
    graph = root / _GRAPH
    source = root / _SOURCE
    for path in (root, graph, source.parent, source):
        if path.is_symlink():
            raise ValueError(f"symlink not allowed: {path.relative_to(root)}")
    gs = txn.read_source(
        root, _GRAPH, suffixes=(".json",), max_bytes=64 * 1024 * 1024, error_cls=ValueError
    )
    ss = txn.read_source(
        root, _SOURCE, suffixes=(".rs",), max_bytes=64 * 1024 * 1024, error_cls=ValueError
    )
    if gs.rel != _GRAPH or ss.rel != _SOURCE:
        raise ValueError("wrong storage path")
    try:
        doc = json.loads(gs.text)
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid program graph JSON") from exc
    if not isinstance(doc, dict) or doc.get("authority") != "graph":
        raise ValueError("program graph authority must be graph")
    tree = model.current(doc)
    if tree.get("path") != _SOURCE:
        raise ValueError("graph source path must be src/lib.rs")
    return root, gs, ss, doc, tree


def _bytes(tree: dict) -> bytes:
    from .syntax import project

    return project(tree)


def _status(root: Path):
    root, gs, ss, doc, tree = _read(root)
    canonical = _bytes(tree)
    return {
        "head": doc["head"],
        "drift": canonical != ss.raw,
        "source_sha256": ss.sha256,
        "graph_sha256": gs.sha256,
        "canonical_sha256": txn.sha256_bytes(canonical),
    }


def load(root: Path) -> dict:
    return _read(root)[3]


def status(root: Path) -> dict:
    return _status(root)


@contextmanager
def _lock(root: Path):
    # Lock the stable parent, since txn replaces the files' inodes.
    try:
        import fcntl
    except ImportError as exc:
        raise ValueError("graph apply requires POSIX flock") from exc
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _commit(
    root: Path,
    expected: str,
    candidate: dict,
    *,
    apply: bool,
    reconcile_hash: str | None = None,
    locked: bool = False,
) -> dict:
    root, gs, ss, old, old_tree = _read(root)
    if not expected or old["head"] != expected:
        raise ValueError("stale graph revision")
    if not isinstance(candidate, dict) or candidate.get("authority") != "graph":
        raise ValueError("candidate graph authority must be graph")
    tree = model.current(candidate)
    if tree.get("path") != _SOURCE:
        raise ValueError("candidate source path must be src/lib.rs")
    # Candidate is a direct descendant, never a detached/imported alternate history.
    if candidate["head"] != expected:
        rec = candidate["history"][candidate["head"]]
        if rec.get("parent") != expected:
            raise ValueError("new history must descend from current head")
        if any(k not in old["history"] and k != candidate["head"] for k in candidate["history"]):
            raise ValueError("unrelated history")
    canonical = _bytes(tree)
    drift = _bytes(old_tree) != ss.raw
    if drift and reconcile_hash is None:
        raise ValueError("source drift; reconcile explicitly")
    if reconcile_hash is not None and ss.sha256 != reconcile_hash:
        raise ValueError("stale source")
    text = canonical.decode("utf-8-sig")
    if txn.encode_text(ss, text) != canonical or "\r" in text.replace("\r\n", ""):
        raise ValueError("unsupported BOM or line-ending change")
    preview = "".join(
        difflib.unified_diff(
            ss.text.splitlines(keepends=True),
            text.splitlines(keepends=True),
            fromfile=_SOURCE,
            tofile=_SOURCE,
        )
    )
    result = {
        "head": candidate["head"],
        "drift": drift,
        "source_sha256": ss.sha256,
        "diff": preview,
        "backups": [],
    }
    if not apply or (not drift and candidate["head"] == expected):
        return result
    with nullcontext() if locked else _lock(root):
        # Re-read while holding cooperative writer lock and recheck expected state.
        root, gs, ss, current, _ = _read(root)
        if current["head"] != expected:
            raise ValueError("stale graph revision")
        if ss.sha256 != result["source_sha256"]:
            raise ValueError("stale source")
        graph_text = json.dumps(candidate, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        if len(txn.encode_text(gs, graph_text)) > 64 * 1024 * 1024:
            raise ValueError("history exceeds graph storage limit")
        # Graph first; a failure writing source intentionally remains visible as drift.
        if reconcile_hash is None:
            backup = txn.write_source(root, gs, graph_text, error_cls=ValueError)
            result["backups"].append(str(backup))
        if ss.raw != canonical:
            backup = txn.write_source(root, ss, text, error_cls=ValueError)
            result["backups"].append(str(backup))
        result["source_sha256"] = txn.sha256_bytes(canonical)
        result["drift"] = False
    return result


def commit(root: Path, expected: str, candidate: dict, *, apply: bool = False) -> dict:
    return _commit(root, expected, candidate, apply=apply)


def reconcile(root: Path, expected: str, source_sha256: str, *, apply: bool = False) -> dict:
    if not source_sha256:
        raise ValueError("source hash required")
    return _commit(root, expected, load(root), apply=apply, reconcile_hash=source_sha256)
