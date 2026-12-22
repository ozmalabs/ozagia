import json

from ozagia.core.project_registry import add_project
from ozagia.core.outcomes import OutcomeStore
from ozagia.studio_cursor import read_cursor
from ozagia.studio_events import publish


def test_event_graph_filters_unlinked_and_survives_restart(tmp_path):
    owner, project = tmp_path / 'owner', tmp_path / 'project'
    owner.mkdir()
    project.mkdir()
    add_project(owner, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('SECRET PROMPT', intent_id='secret-id')
    store.link_project('secret-id', 'demo')
    store.submit_intent('UNLINKED SECRET', intent_id='not-linked')
    read_cursor(owner, 'demo', once=True)

    path = publish(owner, 'demo', once=True)
    data = json.loads(path.read_text())
    assert [n['seq'] for n in data['graph']['nodes']] == [1, 2]
    assert [n['kind'] for n in data['graph']['nodes']] == ['intent.submitted', 'project.linked']
    assert data['graph']['edges'] == [{'source': 'event:1', 'target': 'event:2', 'kind': 'observed'}]
    raw = path.read_bytes()
    assert b'SECRET' not in raw and b'secret-id' not in raw and b'not-linked' not in raw
    first = data['revision']
    assert publish(owner, 'demo', once=True) == path
    assert json.loads(path.read_text())['revision'] == first + 1


def test_live_bridge_advances_without_duplicate_samples_and_clears(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pytest
    from ozagia import studio_events
    from ozagia.core.project_registry import archive_project
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('private', intent_id='i')
    store.link_project('i', 'demo')
    path = tmp_path / '.ozagia/studio/events/demo.json'
    rows = []

    def observe(_):
        rows.append(json.loads(path.read_bytes()))
        if len(rows) == 2:
            store.add_work('i', 'private work', work_id='w')
        if len(rows) == 3:
            archive_project(tmp_path, 'demo')

    monkeypatch.setattr(studio_events, 'time', SimpleNamespace(sleep=observe))
    with pytest.raises(ValueError, match='actively registered'):
        publish(tmp_path, 'demo')
    assert [r['revision'] for r in rows] == [1, 1, 2]
    assert len(rows[2]['graph']['nodes']) == 3
    assert not path.exists()
