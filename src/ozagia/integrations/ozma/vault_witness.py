"""Separate retention for role vault access metadata. No key material or signatures."""

from contextlib import closing
import json
import os
import re
from pathlib import Path
import sqlite3

from .local_authority import digest, label, require


def validate(scope, rows, *, pending=False):
    require(label(scope) and type(rows) is list)
    previous = 0
    requests = set()
    for i, row in enumerate(rows):
        require(
            set(row)
            == {"scope", "seq", "request", "phase", "actor", "role", "action", "target", "at_ns"}
            and row["scope"] == scope
            and type(row["seq"]) is int
            and row["seq"] > previous
            and type(row["at_ns"]) is int
            and row["at_ns"] > 0
            and re.fullmatch("[a-f0-9]{32}", row["request"])
            and re.fullmatch("[a-f0-9]{64}", row["target"])
            and label(row["actor"])
            and row["role"] in ("operator", "writer", "designation", "review")
            and row["action"] in ("sign", "enroll", "assume", "renew", "release")
        )
        previous = row["seq"]
        if i % 2 == 0:
            require(row["phase"] == "requested" and row["request"] not in requests)
            requests.add(row["request"])
        else:
            require(
                row["phase"] in ("completed", "denied")
                and all(
                    row[k] == rows[i - 1][k]
                    for k in ("request", "actor", "role", "action", "target")
                )
            )
    require(pending or len(rows) % 2 == 0)
    return digest([scope, rows])


class Witness:
    """One pre-provisioned store per vault scope. Never initialize on reconnect."""

    def __init__(self, directory, scope, *, create=False):
        directory = Path(directory)
        require(
            label(scope)
            and directory.resolve(strict=True) == directory
            and directory.is_dir()
            and directory.stat().st_uid == os.geteuid()
            and not directory.stat().st_mode & 0o077
        )
        self.scope = scope
        self.path = directory / "witness.sqlite"
        if create:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with self._db() as db, db:
                db.execute("CREATE TABLE events(position INTEGER PRIMARY KEY, body TEXT NOT NULL)")
                db.execute("INSERT INTO events VALUES(0,?)", (scope,))
        with self._db() as db:
            self._rows(db)

    def _db(self):
        st = self.path.lstat()
        require(
            self.path.resolve() == self.path
            and self.path.is_file()
            and st.st_nlink == 1
            and st.st_uid == os.geteuid()
            and not st.st_mode & 0o077
        )
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        db.execute("PRAGMA synchronous=FULL")
        return closing(db)

    def _rows(self, db):
        entries = db.execute("SELECT position,body FROM events ORDER BY position").fetchall()
        require(
            entries
            and entries[0] == (0, self.scope)
            and all(i == p for i, (p, _) in enumerate(entries))
        )
        return [json.loads(raw) for _, raw in entries[1:]]

    def check(self, scope, rows, *, append=False):
        require(scope == self.scope)
        checksum = validate(scope, rows, pending=True)
        with self._db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            saved = self._rows(db)
            require(len(saved) <= len(rows) and digest(saved) == digest(rows[: len(saved)]))
            if len(saved) != len(rows):
                require(append and len(rows) == len(saved) + 1)
                db.execute(
                    "INSERT INTO events VALUES(?,?)",
                    (len(rows), json.dumps(rows[-1], sort_keys=True)),
                )
        return checksum

    def advance(self, scope, *, count, previous, checksum, entry):
        """Compare the retained prefix and append at most one independently checked row."""
        require(scope == self.scope and type(count) is int and count >= 0)
        with self._db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            saved = self._rows(db)
            current = validate(scope, saved, pending=True)
            if count == len(saved):
                require(current == checksum)
                if entry is not None:
                    require(
                        saved
                        and digest(entry) == digest(saved[-1])
                        and previous == digest([scope, saved[:-1]])
                    )
                else:
                    require(previous == current)
                return current
            require(count == len(saved) + 1 and previous == current and type(entry) is dict)
            result = validate(scope, [*saved, entry], pending=True)
            require(result == checksum)
            db.execute("INSERT INTO events VALUES(?,?)", (count, json.dumps(entry, sort_keys=True)))
            return result
