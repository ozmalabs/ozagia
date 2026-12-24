import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.native_code import local_controller
from ozagia.studio_feed import publish


def select(ui, label):
    return ui.open(next(r['id'] for r in ui.view()['rows'] if r['label'] == label))


def test_nested_compare_and_evidence_focus(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for folder in (Path('pkg'), Path('old/pkg')):
        folder.mkdir(parents=True)
        (folder / 'same.py').write_text('pass')
        (folder / 'calc.py').write_text('# line\n' * 45 + 'def price(): return 3\ndef use(): price()\n')
    Path('old/pkg/unselected.py').write_bytes(b'\0')
    path = Path('pkg/calc.py')
    path.write_text(path.read_text().replace('return 3', 'return 4'))
    ui = local_controller([path, 'pkg/same.py'], 'price', baseline=Path('old'))
    Path('old/pkg/calc.py').unlink()
    path.unlink()
    changes = select(ui, 'Changed files')
    assert '(1)' in changes['title'] and 'same.py' not in str(changes)
    diff = select(ui, 'pkg/calc.py')
    assert any(r['detail'].startswith('-def price') for r in diff['rows'])
    line = next(r for r in diff['rows'] if r['detail'].startswith('+def price'))
    source = ui.open(line['id'])
    assert next(r for r in source['rows'] if r['id'] == source['focus'])['label'] == '46'
    select(ui, '46')
    select(ui, 'Impact')
    select(ui, 'Edge evidence')
    select(ui, 'pkg/calc.py::use → pkg/calc.py::price')
    context = select(ui, 'Source context')
    assert next(r for r in context['rows'] if r['id'] == context['focus'])['label'] == '47'
    for _ in range(6):
        restored = ui.back()
    assert restored['title'] == diff['title']
    assert next(r for r in restored['rows'] if r['id'] == restored['focus'])['label'] == line['label']


def test_larger_graph_can_reach_and_inspect_late_nodes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('def root(): pass\n' + ''.join(f'def f{i}(): root()\n' for i in range(310)))
    ui = local_controller(['a.py'], 'root')
    assert 'limited' in select(ui, 'Expand graph')['title']
    graph = select(ui, 'Expand graph')
    assert '311 nodes · 310 edges' in graph['title'] and 'limited' not in graph['title']
    edges = select(ui, 'Edge evidence')
    while any(r['label'] == 'Next page' for r in edges['rows']):
        edges = select(ui, 'Next page')
    assert 'Page 8' in edges['title']
    assert 'root()' in ui.open(edges['rows'][0]['id'])['rows'][0]['detail']


@pytest.fixture
def feed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    project = tmp_path / 'project'
    project.mkdir()
    add_project(tmp_path, 'demo', 'Demo', project)
    store = OutcomeStore(project)
    store.submit_intent('private prompt', intent_id='intent-a')
    store.link_project('intent-a', 'demo')
    store.add_work('intent-a', 'private title', work_id='work-a')
    store.start_attempt('intent-a', 'work-a', attempt_id='try-a', worker_ref='private worker')
    store.finish_attempt('intent-a', 'try-a', 'failed', detail='private fault')
    path = publish(tmp_path, 'demo', once=True).relative_to(tmp_path)
    Path('calc.py').write_text('def price(): pass\n')
    return path


def test_combined_cli_baseline_and_recording(feed, capsys):
    from ozagia.native_workspace import main
    Path('old').mkdir()
    Path('old/calc.py').write_text('def price(): return 1\n')
    main(['--source', 'calc.py', '--baseline', 'old', '--recording', str(feed), '--json'])
    data = json.loads(capsys.readouterr().out)
    assert 'private' not in str(data)
    assert {'Changed files', 'Worker timeline'} <= {r['label'] for r in data['rows']}
    for option in ('--baseline', '--recording'):
        with pytest.raises(SystemExit):
            main(['--demo', option, 'old', '--json'])


def test_real_owner_feed_and_assignment_evidence(feed):
    before = {p: p.read_bytes() for p in Path('.').rglob('*') if p.is_file()}
    ui = local_controller(['calc.py'], 'price', recording=feed)
    assert 'failed' not in str(ui.view())
    timeline = select(ui, 'Worker timeline')
    assert 'project:demo' in timeline['title'] and 'causation unknown' in timeline['title']
    assert 'failed' in timeline['rows'][0]['label']
    evidence = ui.open(timeline['rows'][0]['id'])
    assert 'private' not in str(evidence) and 'intent:' in str(evidence) and 'work:' in str(evidence)
    assert before == {p: p.read_bytes() for p in Path('.').rglob('*') if p.is_file()}


def test_recording_history_delta_and_refusal(feed):
    first = json.loads(feed.read_text())
    second = deepcopy(first)
    second['revision'] += 1
    worker = next(n for n in second['graph']['nodes'] if n['kind'] == 'worker')
    worker.update(label='private label', detail='private detail')
    recording = {'schema': 'ozma.graph-recording/v1', 'frames': [
        {'at': 10, 'snapshot': first}, {'at': 20, 'snapshot': second}]}
    delta = dict(source=first['source'], apertureId='project:demo', scope='linked-current-work',
                 generation=first['aperture']['generation'], baseRevision=first['revision'],
                 revision=second['revision'], upsertNodes=[worker], removeNodeIds=[], addEdges=[], removeEdges=[])

    def stream():
        return json.dumps(recording['frames'][0]) + '\n' + json.dumps({'at': 20, 'delta': delta})

    for text in (json.dumps(recording), stream(), json.dumps(first) + '\n' + json.dumps(second)):
        feed.write_text(text)
        ui = local_controller(['calc.py'], recording=feed)
        timeline = select(ui, 'Worker timeline')
        first_row, second_row, watch = timeline['rows']
        assert all('Assigned to' in row['detail'] for row in (first_row, second_row))
        assert watch['label'] == 'Watch worker timeline' and 'private' not in str(timeline)
    delta['baseRevision'] += 1
    feed.write_text(stream())
    with pytest.raises(ValueError):
        local_controller(['calc.py'], recording=feed)
    for obj, field, value in ((second, 'revision', first['revision']), (second, 'source', 'foreign'),
                              (second['aperture'], 'stale', True), (second['aperture'], 'id', 'project:other'),
                              (second['aperture'], 'generation', 999), (worker, 'group', 'other'),
                              (second['graph']['edges'][0], 'source', 'missing'), (worker, 'seq', True)):
        old = obj[field]
        obj[field] = value
        feed.write_text(json.dumps(recording))
        with pytest.raises(ValueError):
            local_controller(['calc.py'], recording=feed)
        obj[field] = old


def test_symlinks_and_missing_inputs_fail_closed(feed):
    Path('base').mkdir()
    Path('base/calc.py').symlink_to('../calc.py')
    Path('alias').symlink_to('.')
    Path('linked').symlink_to(feed)
    for key, paths in [('baseline', ['base', 'alias', 'missing', '..', Path.cwd()]),
                       ('recording', ['linked', 'alias' / feed, feed.absolute(), '../capture', 'calc.py'])]:
        for path in paths:
            with pytest.raises(ValueError):
                local_controller(['calc.py'], **{key: Path(path)})


@pytest.mark.skipif(not shutil.which('node'), reason='Studio encoders require Node')
def test_scoped_operations_exports_with_studio_encoders(tmp_path, monkeypatch):
    vendor = Path(__file__).resolve().parents[1] / 'web/vendor/studio-graph'
    monkeypatch.chdir(tmp_path)
    Path('a.py').write_text('pass')
    nodes = [dict(id=f'{kind}:demo:{key}', kind=kind, group='demo', state=state, seq=5,
                  label='private label', detail='private detail') for kind, key, state in (
        ('project', 'demo', 'ok'), ('intent', 'i', 'running'), ('work', 'w', 'running'),
        ('attempt', 'a', 'running'), ('worker', 'private%20worker', 'running'))]
    edges = [dict(source=nodes[a]['id'], target=nodes[b]['id'], kind=kind) for a, b, kind in (
        (0, 1, 'contains'), (1, 2, 'contains'), (2, 3, 'attempt'), (4, 3, 'assigned'))]
    snapshot = dict(source='ozagia.projects', revision=4, graph=dict(nodes=nodes, edges=edges),
                    aperture=dict(id='current-work', scope='project:demo', generation=1, stale=False,
                                  omittedNodes=None, omittedEdges=None))
    second = deepcopy(snapshot)
    second['revision'] = 6
    second['graph']['nodes'][2]['state'] = 'failed'
    second['graph']['nodes'][3]['state'] = 'terminal'
    second['graph']['nodes'][4]['state'] = 'idle'
    frames = [dict(at=1, snapshot=snapshot), dict(at=2, snapshot=second)]
    encoded = subprocess.check_output(['node', '--input-type=module', '-e', """
        import {encodeCapture} from './document.js';
        import {encodeRecording} from './recording.js';
        const input = JSON.parse(process.argv[1]);
        console.log(JSON.stringify([encodeCapture(input), encodeRecording(input)]));
    """, json.dumps(frames)], cwd=vendor)
    path = Path('export')
    for document in json.loads(encoded):
        path.write_text(document)
        ui = local_controller(['a.py'], recording=path)
        rows = select(ui, 'Worker timeline')['rows']
        assert 'running' in rows[0]['label'] and 'idle · work failed' in rows[1]['label']
        assert 'terminal' in rows[1]['detail'] and 'private' not in str(rows)
        assert 'private' not in str(ui.open(rows[1]['id']))
        path.write_text(document.replace('project:demo"', 'visible-projects"'))
        with pytest.raises(ValueError):
            local_controller(['a.py'], recording=path)
