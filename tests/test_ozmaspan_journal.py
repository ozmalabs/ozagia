import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from ozagia.core.ozmaspan import identity
from ozagia.core.ozmaspan_journal import Journal
from scripts.ozmaspan_example import events


@pytest.fixture
def path(tmp_path):
    file = tmp_path / 'capture #1.db'
    Journal.create(file, {'a': 'alice', 'b': 'bob'}, capacity=3)
    return file


def test_access_and_revocation(path):
    journal = Journal(path)
    row = events()[0]
    for scope, owner in [('a', 'alice'), ('b', 'bob')]:
        assert journal.append(scope, owner, row) == 1

    def denied(scope, owner):
        with pytest.raises(PermissionError):
            journal.append(scope, owner, {})
        with pytest.raises(PermissionError):
            journal.replay(scope, owner, 'publish1')
        with pytest.raises(PermissionError):
            journal.erase(scope, owner, 'publish1')
        with pytest.raises(PermissionError):
            journal.revoke(scope, owner)

    denied('a', 'bob')
    denied('unknown', 'alice')
    Journal(path).revoke('a', 'alice')
    denied('a', 'alice')
    with pytest.raises(FileExistsError):
        Journal.create(path, {'a': 'alice'})
    assert Journal(path).replay('b', 'bob', 'publish1').events == (row,)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT scope FROM observations').fetchall() == [('b',)]


def test_atomic_batch(path):
    journal = Journal(path)
    a, b, c, d, _ = events()
    def append(*rows):
        return journal.append_many('a', 'alice', rows)
    assert append(b, b) == [1, 1]
    with pytest.raises(ValueError, match='Conflicting'):
        append(a, dict(b, actor='other'))
    with pytest.raises(ValueError, match='cycle'):
        append(c, dict(a, predecessors=[identity(c)]))
    with pytest.raises(ValueError, match='limit'):
        append(a, c, d)
    assert journal.records('a', 'alice', 'publish1') == [b]
    assert append(c, a, b) == [2, 3, 1]
    assert journal.records('a', 'alice', 'publish1') == [a, b, c]
    assert append(b, a, c) == [1, 3, 2]


def test_late_arrivals_and_revision_history(path):
    first, second, third = events()[:3]
    journal = Journal(path)
    assert journal.append('a', 'alice', second) == 1
    with pytest.raises(ValueError, match='cycle'):
        journal.append('a', 'alice', first | dict(predecessors=[identity(second)]))
    assert journal.append('a', 'alice', first) == 2
    journal = Journal(path)
    old = journal.replay('a', 'alice', 'publish1', through=1)
    assert old.events == (second,) and old.missing == {identity(first)}
    new = journal.replay('a', 'alice', 'publish1')
    assert new.events == (first, second) and not new.missing and not new.complete
    for through in (0, 3, True, '2'):
        with pytest.raises(ValueError):
            journal.replay('a', 'alice', 'publish1', through=through)
    third['predecessors'].append(identity(first))
    assert journal.append('a', 'alice', third) == 3
    third['predecessors'].reverse()
    assert journal.append('a', 'alice', third) == 3


def test_conflicts_limits_and_retention(path):
    journal = Journal(path)
    row = events()[0]
    with pytest.raises(ValueError):
        journal.append('a', 'alice', row | dict(extra='bad'))
    assert journal.append('a', 'alice', row) == 1
    for change in (dict(actor='other'), dict(occurrence='other')):
        with pytest.raises(ValueError, match='Conflicting'):
            journal.append('a', 'alice', row | change)
    other = row | dict(source='other', occurrence='keep')
    assert journal.append('a', 'alice', other) == 2
    assert journal.append('a', 'alice', row | dict(epoch='two')) == 3
    with pytest.raises(ValueError, match='limit'):
        journal.append('a', 'alice', events()[1])
    assert journal.append('a', 'alice', row) == 1
    assert journal.erase('a', 'alice', 'publish1') == 2
    journal = Journal(path)
    assert journal.erase('a', 'alice', 'publish1') == 0
    with pytest.raises(ValueError, match='Empty'):
        journal.replay('a', 'alice', 'publish1', through=1)
    with pytest.raises(ValueError, match='Erased'):
        journal.append('a', 'alice', events()[1])
    assert journal.replay('a', 'alice', 'keep').events == (other,)
    assert journal.append('a', 'alice', other | dict(id='new')) == 4


def test_lifetime_limit_reserves_last_erasure(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany('INSERT INTO erased VALUES (?, ?)', [('a', str(i)) for i in range(4095)])
    journal = Journal(path)
    first, second = events()[:2]
    journal.append('a', 'alice', first)
    with pytest.raises(ValueError, match='Lifetime'):
        journal.append('a', 'alice', second | dict(occurrence='new'))
    assert journal.append('a', 'alice', second) == 2
    assert journal.erase('a', 'alice', 'publish1') == 2
    journal.revoke('a', 'alice')
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT count(*) FROM erased').fetchone() == (0,)


def test_concurrent_duplicate_writers(path):
    barrier = Barrier(8, timeout=10)
    row = events()[0]

    def write(_):
        journal = Journal(path)
        barrier.wait()
        return journal.append('a', 'alice', row)

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(write, range(8))) == [1] * 8
    assert Journal(path).append('a', 'alice', events()[1]) == 2


def test_process_exit_during_append(path):
    # Exit after the second INSERT, before commit. No context manager cleanup runs.
    code = '''
import json, os, sys
import ozagia.core.ozmaspan_journal as module
first, second = json.load(sys.stdin)
journal = module.Journal(sys.argv[1])
journal.append('a', 'alice', first)
def interrupt(rows):
    if list(rows) == [first, second]:
        os._exit(73)
module.Traversal = interrupt
journal.append('a', 'alice', second)
'''
    rows = events()[:2]
    result = subprocess.run([sys.executable, '-c', code, path], text=True,
                            input=json.dumps(rows), timeout=20)
    assert result.returncode == 73
    journal = Journal(path)
    assert journal.replay('a', 'alice', 'publish1').events == (rows[0],)
    assert journal.append('a', 'alice', rows[1]) == 2


def test_fail_closed(path, tmp_path):
    missing = tmp_path / 'missing'
    with pytest.raises(sqlite3.OperationalError):
        Journal(missing).append('a', 'alice', events()[0])
    assert not missing.exists()
    for owners, capacity in [({}, 1), ({'a': ''}, 1), ({'a': 'alice'}, True),
                             ({'a': 'alice'}, 4097)]:
        with pytest.raises(ValueError):
            Journal.create(missing, owners, capacity=capacity)
    journal = Journal(path)
    journal.append('a', 'alice', events()[0])
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE observations SET source_key='wrong'")
    with pytest.raises(ValueError, match='Inconsistent'):
        journal.replay('a', 'alice', 'publish1')
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('PRAGMA user_version=2')
    with pytest.raises(ValueError, match='version'):
        journal.append('a', 'alice', events()[1])
