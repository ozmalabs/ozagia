import sqlite3

import pytest

from ozagia.core.project_registry import add_project, archive_project
from ozagia.core.outcomes import OutcomeStore
from ozagia.studio_cursor import read_cursor


def test_incremental_cursor_restart_redaction_and_invalidation(tmp_path):
    owner, project = tmp_path / 'owner', tmp_path / 'project'
    owner.mkdir()
    project.mkdir()
    add_project(owner, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('PRIVATE PROMPT', intent_id='private-intent')
    db_path = read_cursor(owner, 'demo', once=True)
    with sqlite3.connect(db_path) as db:
        assert db.execute('select seq,kind from events').fetchall() == [(1, 'intent.submitted')]
    store.link_project('private-intent', 'demo')
    read_cursor(owner, 'demo', once=True)
    with sqlite3.connect(db_path) as db:
        rows = db.execute('select seq,kind from events order by seq').fetchall()
        assert rows == [(1, 'intent.submitted'), (2, 'project.linked')]
    assert b'PRIVATE' not in db_path.read_bytes()
    archive_project(owner, 'demo')
    with pytest.raises(ValueError, match='actively registered'):
        read_cursor(owner, 'demo', once=True)


def test_cursor_fails_closed_on_journal_rotation(tmp_path):
    owner, project = tmp_path / 'owner', tmp_path / 'project'
    owner.mkdir()
    project.mkdir()
    add_project(owner, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('x', intent_id='i')
    read_cursor(owner, 'demo', once=True)
    store.journal.write_bytes(b'')
    with pytest.raises(ValueError, match='changed'):
        read_cursor(owner, 'demo', once=True)


def test_cursor_drains_multiple_batches_and_refuses_incomplete_tail(tmp_path):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    for i in range(5):
        store.submit_intent('private', intent_id=f'i{i}')
    path = read_cursor(tmp_path, 'demo', once=True, limit=2)
    with sqlite3.connect(path) as db:
        assert db.execute('select seq from events order by seq').fetchall() == [(i,) for i in range(1, 6)]
    with store.journal.open('ab') as stream:
        stream.write(b'{')
    with pytest.raises(ValueError, match='incomplete'):
        read_cursor(tmp_path, 'demo', once=True)
