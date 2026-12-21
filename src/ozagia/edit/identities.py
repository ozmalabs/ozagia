"""Observe external moves without equating unrelated files of equal content."""

import os
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import governed
from ozagia.config import state_dir
from ozagia.integrations.ozma._delta.representation_ids import plan


def fingerprint(root, file):
    path = Path(root) / file
    stat = path.lstat()
    digest = governed.observe(root, file)

    def key(s):
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink

    if not digest or key(path.lstat()) != key(stat) or stat.st_nlink != 1:
        raise ValueError("ambiguous or changing location")
    return [stat.st_dev, stat.st_ino, digest]


def remember(root, file):
    stamp = fingerprint(root, file)
    with closing(sqlite3.connect(governed.database(root))) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS edit_fingerprints(path TEXT PRIMARY KEY,stamp TEXT)")
        db.execute(
            "INSERT OR REPLACE INTO edit_fingerprints VALUES(?,?)", (file, json.dumps(stamp))
        )


def forget(root, file):
    with closing(sqlite3.connect(governed.database(root))) as db, db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='edit_fingerprints'").fetchone():
            db.execute("DELETE FROM edit_fingerprints WHERE path=?", (file,))


@governed.exclusive
def attach(root, file, identity=None):
    file = governed.relative(file)
    fingerprint(root, file)
    locations = governed.log(root).locations
    if identity:
        locations.attach(file, identity)
    else:
        locations.bind(file)
    remember(root, file)
    return governed.history(governed.database(root), file)


@governed.exclusive
def scan(root, *, retire_missing=False):
    root = Path(root).resolve()
    events = governed.log(root)
    with closing(sqlite3.connect(events.ledger.path)) as db:
        active, _, _ = events.locations._state(db)
        db.execute("CREATE TABLE IF NOT EXISTS edit_fingerprints(path TEXT PRIMARY KEY,stamp TEXT)")
        previous = {
            p: json.loads(s)
            for p, s in db.execute("SELECT path,stamp FROM edit_fingerprints")
            if p in active
        }
    wanted = {tuple(x[:2]) for x in previous.values()}
    current = {}
    uncertain = set()

    def fail(exc):
        raise exc

    for base, dirs, files in os.walk(root, onerror=fail):
        dirs[:] = [
            d for d in dirs if d not in (".git", ".ozagia") and Path(base) / d != state_dir(root)
        ]
        for name in files:
            path = Path(base) / name
            rel = path.relative_to(root).as_posix()
            try:
                stat = path.lstat()
            except OSError:
                uncertain.update(previous)
                continue
            if rel not in previous and (stat.st_dev, stat.st_ino) not in wanted:
                continue
            if stat.st_nlink != 1 or path.is_symlink():
                uncertain.update(
                    p
                    for p, s in previous.items()
                    if s[:2] == [stat.st_dev, stat.st_ino] or p == rel
                )
                continue
            try:
                current[rel] = fingerprint(root, rel)
            except (ValueError, OSError):
                uncertain.update(
                    p
                    for p, s in previous.items()
                    if s[:2] == [stat.st_dev, stat.st_ino] or p == rel
                )
    result = plan(previous, current)
    result["applied"] = {}
    result["retired"] = []
    for old, new in result["moves"].items():
        if (
            old in uncertain
            or (root / old).exists()
            or Path(old).suffix.lower() != Path(new).suffix.lower()
            or governed.history(events.ledger.path, old)["pending"]
        ):
            uncertain.add(old)
            continue
        try:
            if fingerprint(root, new) != previous[old]:
                raise ValueError("changed during scan")
            events.locations.move(old, new, active[old])
        except (ValueError, OSError):
            uncertain.add(old)
            continue
        remember(root, new)
        forget(root, old)
        result["applied"][old] = new
    for old in result["missing"]:
        if (
            retire_missing
            and old not in uncertain
            and not os.path.lexists(root / old)
            and not governed.history(events.ledger.path, old)["pending"]
        ):
            events.locations.retire(old, active[old])
            forget(root, old)
            result["retired"].append(old)
    result["ambiguous"] = sorted(uncertain.union(result["ambiguous"]))
    return result
