"""Local cross-process proposal board. Source bytes and commands stay private."""

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import time

from ozagia.config import state_path

from .planning import conflicts


@contextmanager
def _board(root: Path):
    path = state_path(root, "program-graph", "proposals.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("linked proposal database")
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS proposals (project TEXT, session TEXT PRIMARY KEY, pid INTEGER, payload TEXT)"
        )
        project = str(root.resolve())
        for session, pid in db.execute(
            "SELECT session, pid FROM proposals WHERE project=?", (project,)
        ).fetchall():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                db.execute("DELETE FROM proposals WHERE session=?", (session,))
            except PermissionError:
                pass
        yield db, project


def announce(root, session, proposal):
    with _board(root) as (db, project):
        if proposal is None:
            db.execute("DELETE FROM proposals WHERE session=?", (session,))
        else:
            prior = db.execute(
                "SELECT payload FROM proposals WHERE session=?", (session,)
            ).fetchone()
            if prior:
                old = json.loads(prior[0])
                if any(not set(proposal[k]) <= set(old[k]) for k in ("reads", "writes")):
                    db.execute("DELETE FROM proposals WHERE session=?", (session,))
            db.execute(
                "INSERT INTO proposals VALUES (?,?,?,?) ON CONFLICT(session) DO UPDATE SET payload=excluded.payload",
                (project, session, os.getpid(), json.dumps(proposal)),
            )
        return _view(db, project)


def _view(db, project):
    proposals = []
    clashes = []
    for key, payload in db.execute(
        "SELECT session,payload FROM proposals WHERE project=? ORDER BY rowid", (project,)
    ):
        proposal = {**json.loads(payload), "session": key}
        for other in proposals:
            overlap = conflicts(other, proposal)
            if overlap:
                clashes.append({"owner": other["session"], "waiting": key, "nodes": overlap})
        proposals.append(proposal)
    return {"proposals": proposals, "clashes": clashes}


def view(root):
    """Return a point-in-time view, in declaration order, for a local UI or agent."""
    with _board(root) as (db, project):
        return _view(db, project)


def watch(root, interval=0.1):
    """Yield initial state and changes until the consumer closes the stream."""
    from .storage import _lock, status

    previous = None
    while True:
        with _lock(root):
            board = view(root)
            state = status(root)
        board.update(head=state["head"], drift=state["drift"])
        if board != previous:
            previous = board
            yield board
        time.sleep(interval)
