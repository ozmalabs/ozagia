"""Exact SDK node edits through the ordinary preview/apply boundary."""

import difflib
import json
from pathlib import Path

from ozagia.core.bounded_read import read_bytes
from ozagia.edit import txn
from ozagia.edit.code_edit import CodeEditError, FORBIDDEN_SCRIPT_KEYS
from ozagia.program_graph import model, storage, syntax
from ozagia.program_graph._sdk import SCHEMA, current, project


def owned(root, file):
    root = Path(root).resolve()
    path = root / "program.json"
    if not path.is_file():
        return False
    try:
        doc = json.loads(read_bytes(root, path, 64 * 1024**2))
        if (
            isinstance(doc, dict)
            and doc.get("schema") == SCHEMA
            and doc.get("authority") == "graph"
        ):
            return root / current(doc)["path"] == (root / file).resolve()
    except (ValueError, OSError, TypeError) as exc:
        raise CodeEditError("cannot verify graph authority") from exc
    return False


def apply_native(root, script, *, write):
    if not script.get("graph_head") or set(script).intersection(FORBIDDEN_SCRIPT_KEYS):
        raise CodeEditError("native graph edits require graph_head and addressed token ops")
    src = txn.read_source(
        root,
        script["file"],
        suffixes=syntax.suffixes(),
        max_bytes=64 * 1024**2,
        error_cls=CodeEditError,
    )
    txn.check_base(src, script.get("base_sha256"), CodeEditError)
    try:
        authoritative = owned(root, src.rel)
        doc = storage.load(root) if authoritative else model.ingest(src.rel, src.raw)
        if current(doc)["path"] != src.rel or project(current(doc)) != src.raw:
            raise ValueError("source drift; reconcile explicitly")
        updated = model.edit(doc, script["graph_head"], script["ops"])
        data = project(current(updated))
        text = data.decode("utf-8-sig")
        if txn.encode_text(src, text) != data:
            raise ValueError("unexpected encoding change")
        if authoritative:
            result = storage.commit(root, script["graph_head"], updated, apply=write)
            backups = result["backups"]
            head = updated["head"]
        else:
            head = model.ingest(src.rel, data)["head"]
            backups = [txn.write_source(root, src, text, error_cls=CodeEditError)] if write else []
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise CodeEditError(str(exc)) from exc
    digest = txn.sha256_bytes(data)
    return {
        "ok": True,
        "file": src.rel,
        "format": "code-graph",
        "applied": write,
        "base_sha256": src.sha256,
        "new_sha256": digest,
        "graph_head": head,
        "before": {"lines": len(src.text.splitlines()), "sha256": src.sha256},
        "after": {"lines": len(text.splitlines()), "sha256": digest},
        "ops": script["ops"],
        "changes": script["ops"],
        "diff_view": "".join(
            difflib.unified_diff(src.text.splitlines(True), text.splitlines(True))
        ),
        "backup": backups[-1] if backups else None,
        "backups": backups,
        "graph_stale": write,
    }
