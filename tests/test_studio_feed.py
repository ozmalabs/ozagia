import json
from pathlib import Path

import pytest

from ozagia.core.project_registry import add_project, archive_project
from ozagia.core.outcomes import OutcomeStore
from ozagia import studio_feed
from ozagia.studio_feed import publish


def test_once_publishes_registered_local_snapshot(tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    project = tmp_path / "project"
    owner.mkdir()
    project.mkdir()
    add_project(owner, "demo", "Demo", project)
    path = publish(owner, "demo", once=True)
    data = json.loads(path.read_text())
    assert data["source"] == "ozagia.local"
    assert data["aperture"]["id"] == "project:demo"
    assert isinstance(data["revision"], int)
    assert data["graph"] == {"nodes": [], "edges": []}


def test_resource_report_separate_from_observation(tmp_path, capsys):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    path = publish(tmp_path, 'demo', once=True, resources=True)
    report = json.loads(capsys.readouterr().err)
    assert report['elapsed_ns'] > 0 and report['process_cpu_ns'] >= 0
    assert 'process_cpu_ns' not in path.read_text()
    assert not path.with_name(path.name + '.history').exists()


def test_missing_registration_fails_closed(tmp_path: Path) -> None:
    tmp_path.mkdir(exist_ok=True)
    with pytest.raises(ValueError, match="actively registered"):
        publish(tmp_path, "missing", once=True)


def test_live_projection_lock_updates_and_revocation(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('private prompt', intent_id='intent-a')
    store.link_project('intent-a', 'demo')
    store.add_work('intent-a', 'private title', work_id='work-a')
    store.submit_intent('private standalone', intent_id='intent-b')
    store.start_attempt('intent-a', 'work-a', attempt_id='try-a', worker_ref='private worker')
    path = tmp_path / '.ozagia/studio/demo.json'
    records = []

    def observe(_):
        text = path.read_text()
        assert 'private' not in text
        records.append(json.loads(text))
        if len(records) == 1:
            with pytest.raises(RuntimeError, match='already running'):
                publish(tmp_path, 'demo')
            assert path.read_text() == text
        elif len(records) == 2:
            store.finish_attempt('intent-a', 'try-a', 'failed', detail='private fault')
        else:
            archive_project(tmp_path, 'demo')

    monkeypatch.setattr(studio_feed.time, 'sleep', observe)
    with pytest.raises(ValueError, match='actively registered'):
        publish(tmp_path, 'demo')
    assert not path.exists()
    assert not path.with_name(path.name + '.history').exists()
    assert records[0] == records[1]
    assert records[2]['revision'] == records[0]['revision'] + 1
    assert len(records[0]['graph']['nodes']) == 4
    contract = studio_feed.workload_contract(records[0])
    assert contract['revision'] == records[0]['revision']
    worker, = contract['records']
    assert worker['running'] == worker['attempts'] == 1 and worker['queued'] == 0
    assert studio_feed.workload_contract(records[-1])['records'][0]['running'] == 0
    assert [n['state'] for r in records for n in r['graph']['nodes'] if n['kind'] == 'worker'] == [
        'running', 'running', 'idle']


def test_revision_survives_cleanup_and_bad_reads_clear_output(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    target = publish(tmp_path, 'demo', once=True)
    old = json.loads(target.read_text())
    target.unlink()
    current = json.loads(publish(tmp_path, 'demo', once=True).read_text())
    assert current['revision'] > old['revision']
    assert current['aperture']['generation'] > old['aperture']['generation']
    monkeypatch.setattr(studio_feed, 'project_workspace', lambda *_a, **_kw: {'projects': [{'stale_snapshot': True}]})
    with pytest.raises(ValueError, match='stale'):
        publish(tmp_path, 'demo', once=True)
    assert not target.exists()
    assert not target.with_name(target.name + '.history').exists()


def test_history_has_raw_snapshot_lines_and_is_removed_on_revoke(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    path = tmp_path / '.ozagia/studio/demo.json'
    history = path.with_name(path.name + '.history')

    def revoke(_):
        lines = history.read_bytes().splitlines()
        assert lines[-1] == path.read_bytes()
        assert all(json.loads(line)['source'] == 'ozagia.local' for line in lines)
        archive_project(tmp_path, 'demo')

    monkeypatch.setattr(studio_feed.time, 'sleep', revoke)
    with pytest.raises(ValueError, match='actively registered'):
        publish(tmp_path, 'demo')
    assert not path.exists()
    assert not history.exists()


def test_history_rolls_over_and_once_removes_abandoned_history(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    path = tmp_path / '.ozagia/studio/demo.json'
    history = path.with_suffix('.json.history')
    revisions = iter(range(35))
    monkeypatch.setattr(studio_feed, '_graph', lambda *_, worker_resources=None: {
        'nodes': [{'id': 'x', 'label': 'X', 'kind': 'work', 'seq': next(revisions)}], 'edges': []})

    def observe(_):
        if json.loads(path.read_bytes())['revision'] == 34:
            rows = [json.loads(line) for line in history.read_bytes().splitlines()]
            assert [row['revision'] for row in rows] == list(range(3, 35))
            assert len({row['aperture']['generation'] for row in rows}) == 1
            raise KeyboardInterrupt

    monkeypatch.setattr(studio_feed.time, 'sleep', observe)
    with pytest.raises(KeyboardInterrupt):
        publish(tmp_path, 'demo')
    assert not history.exists()
    history.write_text('abandoned')
    publish(tmp_path, 'demo', once=True)
    assert not history.exists()
