"""Limit SQLite checkpoint churn while building a private demo journal."""

import sqlite3
from contextlib import ExitStack, contextmanager


@contextmanager
def keep_ledger_open(directory):
    # The first owner commit creates the WAL ledger with private permissions.
    # Keep one idle connection until the last seed write so SQLite needn't
    # checkpoint and delete the WAL at every intermediate last-close.
    path = directory / 'ozmadelta.sqlite3'
    with ExitStack() as stack:
        if not path.is_symlink() and path.is_file():
            try:
                db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=0)
                stack.callback(db.close)
                db.execute('PRAGMA schema_version').fetchall()
            except sqlite3.Error:
                # Projection is recoverable. Leave its errors to the owner.
                stack.close()
        yield
