"""Pin review inputs, prepare durable local execution, and observe the actual target."""

import hashlib
import json
import sqlite3
from functools import wraps
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path

from ozagia.config import state_path
from ozagia.core.bounded_read import read_bytes
from ozagia.edit import txn
from ozagia.edit.code_edit import CodeEditError
from ozagia.integrations.ozma._delta.delta_edits import EditLog, history

workflow_node = ContextVar("workflow_node", default=(None, None))
project_work = ContextVar("project_work", default=None)


@contextmanager
def project_attempt(intent, work, attempt):
    token = project_work.set(
        {
            "intent": intent,
            "work": work,
            "attempt": attempt["attempt_id"],
            "baseline": attempt.get("baseline_ref"),
        }
    )
    try:
        yield
    finally:
        project_work.reset(token)


def analytics(root, point):
    from ozagia.integrations.ozma._delta.delta_index import Index
    from ozagia.integrations.ozma._delta.delta_edits import SCOPE

    db = database(root)
    index_path = db.with_name("edit-analytics.sqlite3")
    if not db.is_file() or index_path.is_symlink():
        raise CodeEditError("missing ledger or linked analytics index")
    index = Index(index_path, [SCOPE])
    index.refresh(log(root).ledger)
    return index.counts(point)


def database(root):
    path = state_path(root, "edits", "ozmadelta.sqlite3")
    if path.is_symlink() or path.parent.is_symlink():
        raise CodeEditError("linked edit ledger")
    return path


def relative(file):
    if (
        not isinstance(file, str)
        or not file
        or file.strip() != file
        or Path(file).is_absolute()
        or ".." in Path(file).parts
        or txn.in_git_dir(file)
    ):
        raise CodeEditError("expected repository-relative file")
    return Path(file).as_posix()


def observe(root, file):
    root = Path(root).resolve()
    try:
        return txn.sha256_bytes(read_bytes(root, root / file, 64 * 1024**2))
    except (OSError, ValueError):
        return None


def snapshot(root, file, digest):
    from .representations import inspect, resolve
    from ozagia.program_graph.syntax import suffixes

    if resolve(file) is None and Path(file).suffix.lower() not in suffixes():
        return None
    info = inspect(root, file)
    if info["base_sha256"] != digest:
        raise CodeEditError("resource changed during graph capture")
    return {
        k: info[k] for k in ("schema", "version", "revision", "graph", "provenance", "base_sha256")
    }


def log(root):
    path = database(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    # This is an automated local policy decision, not an independent human review.
    def authorize(actor, action, scope, key):
        return actor in ("local-editor", "local-pins-v1") and (
            action != "review" or actor == "local-pins-v1"
        )

    def admit(actor, key, kind, old, value):
        if kind == "desired-effect" and old is not None:
            return value["before"] == observe(root, relative(value["path"])) and bool(
                value["review"]
            )
        return kind in ("policy", "desired-effect")

    return EditLog(path, authorize=authorize, admit=admit)


def exclusive(fn):
    @wraps(fn)
    def locked(root, *args, **kwargs):
        from ozagia.integrations.ozma._delta.infra_lock import scope_lock

        path = database(root)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with scope_lock(path, "edit-execution"):
            return fn(root, *args, **kwargs)

    return locked


@exclusive
def reconcile(root, file, point):
    file = relative(file)
    # Explicit operator action after quiescing writers. Never replay a write.
    result = log(root).finish(point, file, observe(root, file), status="reconciled")
    return {**result, "ok": result["verified"]}


@exclusive
def relocate(root, file, identity, new):
    file = relative(file)
    prior = history(database(root), file, resource_id=identity)
    if prior["pending"] or (Path(root) / file).exists():
        raise CodeEditError(
            "resolve pending writes and complete the external move or deletion first"
        )
    locations = log(root).locations
    if new:
        new = relative(new)
        if observe(root, new) is None:
            raise CodeEditError("missing or unsafe destination")
        locations.move(file, new, identity)
    else:
        locations.retire(file, identity)
    return {"resource_id": identity, "location": new}


def dispatch(root, script, write, apply):
    if write:
        return exclusive(_dispatch)(root, script, write, apply)
    return _dispatch(root, script, write, apply)


def _dispatch(root, script, write, apply):
    if not isinstance(script, dict):
        raise CodeEditError("edit script must be an object")
    file = relative(script.get("file"))
    script = {**script, "file": file}
    base = observe(root, file)
    if script.get("base_sha256") and base != script["base_sha256"]:
        raise CodeEditError("stale base: re-read and preview again")
    preview = apply(root, script, write=False)
    if not base or preview["base_sha256"] != base:
        raise CodeEditError("stale base or unsafe target")
    rid = history(database(root), file).get("active_id")
    candidate = preview["new_sha256"]
    from .representations import capabilities, resolve
    from ozagia.program_graph.syntax import suffixes

    catalog = (
        capabilities(file) if resolve(file) or Path(file).suffix.lower() in suffixes() else None
    )
    fields = {k: v for k, v in script.items() if k not in ("base_sha256", "review", "apply")}
    payload = [
        str(Path(root).resolve()),
        fields,
        base,
        candidate,
        rid,
        preview.get("graph_head"),
        preview.get("format"),
        catalog,
        project_work.get(),
    ]
    pin = hashlib.sha256(
        json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()
    if not write:
        preview.update(review=pin, resource_id=rid)
        return preview
    if script.get("base_sha256") != base or script.get("review") != pin:
        raise CodeEditError("stale or missing review: supply base_sha256 and review from preview")
    events = log(root)
    prepared = events.prepare(
        "local-editor",
        "local-pins-v1",
        {
            "path": file,
            "before": base,
            "after": candidate,
            "operations": script["ops"],
            "resource_id": rid,
            "review": pin,
            "format": preview.get("format", "source"),
            "provider": catalog.get("provider") if catalog else None,
            "contract_version": catalog.get("version") if catalog else None,
            "capability_digest": hashlib.sha256(
                json.dumps(catalog, sort_keys=True).encode()
            ).hexdigest(),
            "change_set": workflow_node.get()[0],
            "node": workflow_node.get()[1],
            "project": project_work.get(),
            "graph_head": preview.get("graph_head"),
            "base_graph_head": script.get("graph_head"),
        },
        graph=snapshot(root, file, base),
    )
    point = prepared["execution"]
    token = txn.reviewed.set((file, base, candidate, preview.get("graph_head")))
    try:
        result = apply(root, script, write=True)
    except Exception:
        events.finish(point, file, observe(root, file), status="interrupted")
        raise
    finally:
        txn.reviewed.reset(token)
    try:
        digest = observe(root, file)
        graph = snapshot(root, file, digest) if digest == candidate else None
        result.update(
            events.finish(
                point, file, digest, status="returned", backup=result.get("backup"), graph=graph
            )
        )
        result["ok"] = bool(result["applied"] and result["verified"])
    except (sqlite3.Error, ValueError, OSError) as exc:
        result.update(ok=False, execution=point, delta_error=str(exc))
    return result
