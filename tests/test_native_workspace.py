import json
import os
from contextlib import ExitStack

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.native_workspace import Workspace, decision_queue, main, demo_workspace, Registry
from ozagia.native_navigation import Inspection, VIEWS


def test_decision_snapshot_is_scoped_stale_safe_and_read_only(tmp_path):
    root = tmp_path / 'atlas'
    root.mkdir()
    add_project(tmp_path, 'atlas', 'Atlas', root)
    store = OutcomeStore(root)
    for name in ('linked', 'private', 'old'):
        store.submit_intent('hidden', intent_id=name)
        if name != 'private':
            store.link_project(name, 'atlas')
        store.record_gate(name, name + '-gate', required=False, policy_version='1',
                          target='secret', revision_hash=store.materialize().intent(name).revision_hash)
    store.revise_intent('old', 'hidden', reason='new', expected_revision=1)
    before = store.journal.read_bytes()
    view = decision_queue(tmp_path, 'atlas')
    assert [row['id'] for row in view['rows']] == ['linked-gate']
    assert all(word not in json.dumps(view) for word in ('private', 'hidden', 'secret', str(root)))
    assert before == store.journal.read_bytes()
    with pytest.raises(ValueError, match='inactive'):
        decision_queue(tmp_path, 'other')


def test_page_and_back_follow_identity_after_reorder_and_expire_on_loss():
    rows = [dict(id=str(n), label='same', detail=f'entry {n}') for n in range(15)]
    workspace = Workspace({'projects': lambda: dict(title='Plan', rows=rows)}, 'Demo')
    menu = workspace.current['rows'][0]['id']
    first = workspace.open(menu)
    second = workspace.open(first['rows'][-1]['id'])
    selected = second['rows'][1]['id']
    assert workspace.open(selected)['rows'][0]['detail'] == 'entry 7'
    with pytest.raises(ValueError, match='expired'):
        workspace.open(selected)
    rows.insert(0, rows.pop(7))
    restored = workspace.back()
    assert restored['focus'] == restored['rows'][0]['id']
    workspace.open(restored['focus'])
    rows.clear()
    assert 'entry 7' not in json.dumps(workspace.back())
    assert workspace.back()['rows'][0]['label'] == 'Projects'


def test_failure_clears_previous_details():
    def denied():
        raise PermissionError('private resource')

    workspace = Workspace({'changes': denied}, 'Snapshot')
    result = workspace.browse('changes')
    assert 'private' not in json.dumps(result)
    assert result['rows'][0]['label'] == 'Snapshot unavailable'


def test_cli_inspection(capsys):
    main(['--demo', '--section', 'decisions', '--json'])
    snapshot = json.loads(capsys.readouterr().out)
    assert 'Demo' in snapshot['title']
    assert len(snapshot['rows']) == 2
    with pytest.raises(SystemExit):
        main(['--demo', '--project', 'other'])


def test_demo_refuses_external_state(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path))
    with pytest.raises(SystemExit):
        main(['--demo', '--section', 'decisions', '--json'])
    assert not list(tmp_path.iterdir())


def test_multi_source_requires_explicit_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'proj').mkdir()
    add_project(tmp_path, 'atlas', 'Atlas', tmp_path / 'proj')
    with pytest.raises(SystemExit):
        main(['--root', '.', '--source', 'a.py', '--json'])
    main(['--root', '.', '--project', 'atlas', '--source', 'a.py', '--pack', 'b.ozma', '--json'])
    labels = [r['label'] for r in json.loads(capsys.readouterr().out)['rows']]
    assert labels == ['Needs you', 'Projects', 'Code', 'Changes', 'Settings']


@pytest.mark.parametrize('section', [key for key in VIEWS if key != 'registry'])
def test_each_section_opens_via_home_and_returns(section):
    with ExitStack() as stack:
        workspace = demo_workspace(stack)
        menu = workspace.current['rows'][workspace.sources.index(section)]
        view = workspace.open(menu['id'])
        assert view['rows'][0]['label'] not in ('Snapshot unavailable', 'No items · Return')
        selection = view['rows'][0]
        assert 'Snapshot unavailable' not in workspace.open(selection['id'])['title']
        with pytest.raises(ValueError, match='expired'):
            workspace.open(selection['id'])
        for _ in range(6):
            result = workspace.back()
            assert 'Snapshot unavailable' not in result['title']
            if workspace.section is None:
                break
        assert result['title'] == 'Demo · Ozagia'
        assert result['focus'] == result['rows'][workspace.sources.index(section)]['id']


def test_cancel_and_delayed_confirmation():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('decisions')
        rehearsal = shell.controllers['decisions']
        before = rehearsal.store.journal.read_bytes()
        for i in [1, 1]:
            shell.open(shell.current['rows'][i]['id'])
        delayed = shell.current['rows'][1]['id']
        shell.back()
        with pytest.raises(ValueError, match='expired'):
            shell.open(delayed)
        assert rehearsal.store.journal.read_bytes() == before
    assert not rehearsal.root.exists()


def test_intervening_change_disarms_review():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('decisions')
        store = shell.controllers['decisions'].store
        for i in [1, 1]:
            shell.open(shell.current['rows'][i]['id'])
        store.submit_intent('another', intent_id='drift')
        result = shell.open(shell.current['rows'][1]['id'])
        assert 'unavailable' in result['title']
        assert not store.materialize().decisions


def test_filter_scoped_handles_and_back():
    source = {'projects': lambda: dict(title='Items', rows=[dict(id=str(n), label=f'Task {n}') for n in range(20)])}
    shell = Workspace(source, 'Atlas')
    original = shell.browse('projects')['rows'][0]['id']
    other = Workspace(source, 'Atlas').browse('projects')['rows'][0]['id']
    assert original != other
    result = shell.search('task 18')
    assert len(result['rows']) == 1
    for stale in (original, other):
        with pytest.raises(ValueError):
            shell.open(stale)
    detail = shell.open(result['rows'][0]['id'])
    assert 'search' not in detail
    assert shell.back()['search'] == 'task 18'
    assert shell.search('no results')['rows'][0]['label'] == 'Clear filter'
    assert shell.open(shell.current['rows'][0]['id'])['search'] == ''


def test_switch_scope_and_archival(tmp_path):
    from ozagia.core.project_registry import archive_project
    for name in ('a', 'b'):
        (tmp_path / name).mkdir()
        add_project(tmp_path, name, name, tmp_path / name)
    reg = Registry(tmp_path, 'a')
    shell = Workspace({}, reg.scope(), guard=reg.guard, switch=reg.choose, factories={
        'registry': lambda: Inspection(reg.choices),
        'projects': lambda: Inspection(lambda: dict(title=reg.scope(), rows=[dict(id='x', label='private')]))})
    stale = shell.browse('projects')['rows'][0]['id']
    choices = shell.browse('registry')
    shell.open(next(r['id'] for r in choices['rows'] if r['label'].endswith('· b')))
    assert reg.active.project_id == 'b' and not shell.controllers
    with pytest.raises(ValueError):
        shell.open(stale)
    selected = shell.browse('projects')['rows'][0]['id']
    archive_project(tmp_path, 'b')
    assert 'private' not in str(shell.open(selected))
    assert 'unavailable' in shell.current['title']


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs SDK + Qt display')
def test_qt_rehearsal_and_all_sections():
    from ozagia.native_host import _run
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        trace = []

        def activate(handle):
            view = shell.open(handle)
            trace.append(view['title'])
            return view

        # Open queue, select B, review, explicitly confirm, return to A.
        result = _run(shell.current, activate, shell.back,
                      keys=iter(['space', 'tab-space', 'tab-space', 'tab-space', 'space', 'render']))
        assert 'Rejected' in trace[3]
        rehearsal = shell.controllers['decisions']
        assert result['focus'] == shell.current['rows'][0]['id']
        assert [row['id'] for row in rehearsal.queue()['rows']] == ['review-source']
        assert len(rehearsal.store.materialize().decisions) == 1
        for section in shell.sources:
            initial = shell.browse(section)
            assert initial['rows'][0]['label'] != 'Snapshot unavailable'
            assert _run(initial, activate, shell.back, keys=iter(['space', 'render']))['surface'] == 'qt'


def test_cli_pack_and_source(tmp_path, monkeypatch, capsys):
    from ozagia.native_changes import Package
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'price.py').write_text('def price():\n    return 1\n')
    main(['--source', 'price.py', '--symbol', 'price.py::price', '--json'])
    assert 'def price' in capsys.readouterr().out
    with Package.create(tmp_path / 'test.ozma') as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put('file:price.py', b'first')
        base = pack.head
        with pack.workspace(expected=base) as batch:
            batch.put('file:price.py', b'second')
    main(['--pack', 'test.ozma', '--at', base, '--json'])
    assert 'first' in capsys.readouterr().out
    main(['--pack', 'test.ozma', '--base', base, '--json'])
    diff = capsys.readouterr().out
    assert '-first' in diff and '+second' in diff


def test_local_service_scope(tmp_path, monkeypatch, capsys):
    from ozagia.core.agent_bridge import PROTOCOL, RunBridge
    root = tmp_path / 'example'
    root.mkdir()
    add_project(tmp_path, 'example', 'Example', root)
    calls = []

    def rpc(self, op, **kwargs):
        calls.append(op)
        return dict(ok=True, root=str(root), protocol=PROTOCOL, features=['list'], sessions=[])

    monkeypatch.setattr(RunBridge, '_rpc', rpc)
    for section in ('inference', 'sessions'):
        main(['--root', str(tmp_path), '--project', 'example', '--agent-service', 'unused',
              '--section', section, '--json'])
        result = json.loads(capsys.readouterr().out)
        assert 'unavailable' not in str(result).lower()
    assert set(calls) == {'list', 'status'}


@pytest.mark.skipif(os.getenv('OZAGIA_LIVE_LSP') != '1', reason='needs local Pyright')
def test_reference_and_definition_match_pyright(tmp_path):
    from ozagia.native_code import Navigator, View, index_texts
    from ozagia.lsp import LSPClient
    files = {'calc.py': 'def price():\n    return 4\n',
             'check.py': 'from calc import price\n\ndef check():\n    assert price() == 3\n'}
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    nav = Navigator({'head': index_texts(files)}.get)
    definition = nav.open(View('head', 'definition', 'calc.py::price'))
    reference = nav.open(View('head', 'reference', 'check.py::check', target='calc.py::price'))
    with LSPClient(tmp_path, 'python') as client:
        defined = client.definition('check.py', 3, 12)
        used = client.references('calc.py', 0, 5)
    for response, item in ((defined, definition), (used, reference)):
        assert response['ok']
        assert item['span'][:2] in {(loc['path'], loc['line'] + 1) for loc in response['locations']}
