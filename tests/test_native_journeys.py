"""Exercise the same visible-row bindings used by the native intent host."""
from contextlib import ExitStack
import json
import os

import pytest

from ozagia.native_workspace import demo_workspace


@pytest.fixture
def shell():
    with ExitStack() as stack:
        yield demo_workspace(stack)


def activate(shell, key):
    matches = [handle for handle, (action, target) in shell.actions.items()
               if (target['id'] if action == 'review' else target) == key]
    assert len(matches) == 1, (key, shell.current['title'])
    result = shell.open(matches[0])
    assert 'Snapshot unavailable' not in result['title']
    return result


def test_work_item_priority_and_group(shell):
    activate(shell, 'projects')
    assert shell.search('installation')['rows'][0]['group'] == 'queued'
    activate(shell, 'review')
    preview = activate(shell, 'priority:urgent')
    assert 'search' not in preview and 'urgent' in str(preview)
    activate(shell, 'approve')
    shell.back()
    shell.search('')
    activate(shell, '/group')
    board = activate(shell, 'priority')
    assert any(r['group'] == 'urgent' and 'installation' in r['label'] for r in board['rows'])


def test_inference_budget(shell):
    activate(shell, 'inference')
    activate(shell, 'budget')
    assert activate(shell, 'reserve')['rows'][0]['label'] == 'blocked'
    assert activate(shell, 'missing')['rows'][0]['label'] == 'blocked'
    assert activate(shell, 'recover')['rows'][0]['label'] == 'inference_candidate'


def test_session_search_and_recovery(shell):
    activate(shell, 'sessions')
    assert len(shell.search('parser')['rows']) == 4
    shell.search('')
    review = activate(shell, 'disconnect')
    assert 'search' not in review
    handle = review['rows'][0]['id']
    unknown = shell.open(handle)
    assert 'Acceptance unknown' in str(unknown)
    with pytest.raises(ValueError, match='expired'):
        shell.open(handle)
    assert 'Owner reports accepted' in activate(shell, 'recover')['title']


def test_delta_review_cancel_replace_and_readback(shell):
    activate(shell, 'changes')
    activate(shell, 'inbox')
    activate(shell, 'change-1')
    activate(shell, 'check')
    confirmation = activate(shell, 'approve:bea')
    assert '0/2 approvals' in str(confirmation)
    assert '0/2 approvals' in str(activate(shell, 'cancel'))
    activate(shell, 'approve:bea')
    assert '1/2 approvals' in str(activate(shell, 'confirm'))
    activate(shell, 'request')
    assert 'rejected' in activate(shell, 'confirm')['title']
    activate(shell, 'resubmit')
    fresh = activate(shell, 'confirm')
    assert 'change-2' in fresh['title'] and '0/2 approvals' in str(fresh)
    activate(shell, 'check')
    for voter in ['bea', 'cy']:
        activate(shell, 'approve:' + voter)
        result = activate(shell, 'confirm')
    assert 'accepted' in result['title']
    shell.back()
    shell.back()
    assert '2/2 approvals' in str(activate(shell, 'reopen'))


def test_shared_review_integration_and_typed_comment(shell):
    activate(shell, 'changes')
    activate(shell, 'clients')
    for identity in ('bea', 'cy', 'host'):
        activate(shell, identity)
        shell.open(shell.current['rows'][0]['id'])
        if identity == 'bea':
            activate(shell, 'comment:file:README.md')
            message = 'Review this line before harvest.'
            event = shell.frame.interaction('draft', message)
            assert message in str(shell.interact(event))
            assert message not in str(shell.frame.intent)
            with pytest.raises(ValueError):
                shell.interact(event)
            shell.back()
        activate(shell, 'integrate' if identity == 'host' else 'approve')
        result = activate(shell, 'confirm')
        assert 'unavailable' not in result['title']
        shell.back()
        shell.back()
    assert 'Verified local Pack' in str(result)


def test_service_rehearsal(shell):
    for key in ('inference', 'service', 'drain', 'preview', 'confirm'):
        page = activate(shell, key)
    assert 'active' in str(page)
    for key in ('restart', 'drain', 'recover', 'confirm', 'rollback', 'confirm', 'resume'):
        page = activate(shell, key)
    assert 'ready' in str(page)


def test_settings_member_change_readback_and_rollback(shell):
    for key in ('settings', 'members', 'contributor', 'confirm'):
        page = activate(shell, key)
    assert 'contributor' in page['rows'][1]['detail']
    shell.back()
    activate(shell, 'ui.theme')
    preview = activate(shell, 'choice-2')
    assert 'dark' in str(preview)
    assert 'Saved and read back' in str(activate(shell, 'confirm'))
    activate(shell, 'rollback')
    assert 'Prior bytes restored' in str(activate(shell, 'confirm'))


def test_human_delivery_via_local_intent(shell):
    activate(shell, 'projects')
    activate(shell, 'review')
    activate(shell, 'milestone:custom')
    draft = shell.frame.interaction('draft', 'Release candidate')
    assert 'Release candidate' in str(shell.interact(draft))
    with pytest.raises(ValueError):
        shell.interact(draft)
    activate(shell, 'approve')
    for step in ('assign:editor', 'clear_blocker', 'human:start', 'human:verify', 'human:review', 'human:complete'):
        if step == 'human:complete':
            assert 'Review recorded' in str(activate(shell, 'reopen'))
            shell.back()
        activate(shell, step)
        result = activate(shell, 'approve')
    assert '[completed]' in result['title']
    board = shell.back()
    assert any(row['group'] == 'completed' and 'Release candidate' in row['detail'] for row in board['rows'])
    activate(shell, '/group')
    assert '1/1 completed' in str(activate(shell, 'summary'))


def test_task_composer_and_history(shell):
    activate(shell, 'projects')
    activate(shell, '/create')
    shell.submit('Inspect migration')
    board = activate(shell, 'confirm')
    task = next(row for row in board['rows'] if row['label'] == 'Inspect migration')
    shell.open(task['id'])
    history = activate(shell, 'history')
    assert 'Created by' in history['title'] and 'UTC' in history['title']


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs SDK + Qt display')
def test_native_typed_milestone_and_return(shell):
    from ozagia.native_workspace import run_native
    for key in ('projects', 'review', 'milestone:custom'):
        activate(shell, key)
    result = run_native(shell, keys=iter(['submit:Milestone 4', 'tab-space', 'render']))
    assert result['surface'] == 'qt'
    assert 'Milestone 4' in str(shell.back())


def test_local_settings_redaction_and_no_writes(tmp_path):
    from ozagia.native_settings import local_controller
    from ozagia.core import access, settings
    from ozagia.core.project_registry import add_project
    project = tmp_path / 'demo'
    project.mkdir()
    add_project(tmp_path, 'atlas', 'Atlas', project)
    access.grant(tmp_path, 'https://example.invalid', 'private-member', 'other', 'viewer')
    path = settings.repo_config_path(project)
    path.parent.mkdir(exist_ok=True)
    path.write_text('[models.tasks]\nquestion = "fixture/private-model"\n')
    before = path.read_bytes()
    controller = local_controller(project, tmp_path, 'atlas')
    assert 'private-model' not in str(controller.view())
    assert 'private-member' not in str(controller.open('members'))
    controller.back()
    controller.open('ui.theme')
    with pytest.raises(ValueError):
        controller.open('choice-2')
    assert path.read_bytes() == before


def test_graph_impact_and_back(shell):
    graph = activate(shell, 'code')
    assert graph['layout'] == 'graph'
    assert graph['rows'][1]['links'] == [graph['rows'][0]['id']]
    assert shell.frame.intent['content'][2]['relationships'] == graph['rows'][1]['links']
    assert any('test_price' in r['label'] for r in graph['rows'])
    edge = next(r for r in graph['rows'] if r['label'] == 'Edge evidence')
    result = shell.open(edge['id'])
    assert 'test_price' in str(result)
    returned = shell.back()
    assert 'Impact' in returned['title']


def test_terminal_owner_trace(shell):
    from ozagia.native_workspace import run_terminal
    steps = iter(['1', '2', '2', '2', '1', 'q'])
    output = []
    run_terminal(shell, read=lambda _: next(steps), write=output.append)
    assert 'Rejected · temporary journal' in '\n'.join(output)
    rehearsal = shell.controllers['decisions']
    assert [row['id'] for row in rehearsal.queue()['rows']] == ['review-source']
    state = rehearsal.store.materialize()
    assert len(state.decisions) == 1 and not state.attempts


def test_terminal_rejects_noninteractive_confirmation(monkeypatch):
    from ozagia.native_workspace import main
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    with pytest.raises(SystemExit):
        main(['--demo', '--terminal'])


def test_application_intent_and_local_interaction_validation(shell):
    frame = shell.frame
    handle = shell.current['rows'][0]['id']
    event = frame.interaction('selection', handle)
    assert frame.application['revision'] == frame.intent['application']['revision'] == event['revision']
    assert 'Needs you' not in json.dumps(frame.intent)
    for altered in (dict(event, extra=True), dict(event, app_id='other'), dict(event, kind='invoke'),
                    dict(event, value='absent'), dict(event, slot='unknown')):
        with pytest.raises(ValueError):
            shell.interact(altered)
    shell.interact(event)
    with pytest.raises(ValueError):
        shell.interact(event)
    with pytest.raises(ValueError, match='presentation'):
        frame.admit(None, shell.current)


def test_reorder_preserves_entity_but_expires_activation(shell):
    frame = shell.frame
    original = frame.intent['content'][2]
    shell.search('projects')
    fresh = shell.frame.intent['content'][1]
    assert fresh['entity'] == original['entity']
    assert original['id'] != fresh['id']
    assert 'projects' not in json.dumps(shell.frame.intent)
    with pytest.raises(ValueError):
        shell.open(original['id'])


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs SDK + Qt display')
def test_admitted_search_and_board(shell):
    from ozagia.native_workspace import run_native
    shell.browse('projects')
    output = run_native(shell, keys=iter(['search:installation', 'render']))
    assert output['surface'] == 'qt'
    records = [r for r in shell.current['rows'] if r.get('group') != 'View']
    assert len(records) == 1 and shell.current['search'] == 'installation'
    assert 'New task' in {r['label'] for r in shell.current['rows']}
    run_native(shell, keys=iter(['search:', 'render-board']))
    assert len(shell.current['rows']) >= 3
