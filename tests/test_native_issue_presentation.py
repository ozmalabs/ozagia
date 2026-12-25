from contextlib import ExitStack
from copy import deepcopy

import pytest

from ozagia.native_issue_presentation import presentation
from ozagia.native_workspace import demo_workspace


@pytest.fixture
def workspace():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        assert presentation(shell) is None
        shell.browse('delivery')
        yield shell


def activate(shell, key):
    handle, = [h for h, (op, value) in shell.actions.items()
               if (value['id'] if op == 'review' else value) == key]
    shell.open(handle)


def actions(shell, view):
    by_key = {}
    for action in view['actions']:
        assert set(action) == {'target', 'style', 'group', 'label'}
        op, key = shell.actions[action['target']]
        assert op == 'open' and key not in by_key
        by_key[key] = action
    return by_key


def facts(view):
    return {f['label']: f['value'] for f in view['facts']}


def test_issue_uses_current_bindings_and_evidence(workspace):
    workspace.current['rows'].reverse()
    for row in workspace.current['rows']:
        row.update(label='unrelated', detail='unrelated')
    before = deepcopy(workspace.actions)
    issue = presentation(workspace)
    assert workspace.actions == before
    assert set(issue) == {'kind', 'title', 'summary', 'facts', 'outcomes', 'actions'}
    assert issue['kind'] == 'issue' and issue['title'] == 'Accept identifiers like a1'
    assert 'Atlas' in issue['summary'] and '#42' in issue['summary']
    assert facts(issue)['Task'] == 'queued'
    assert facts(issue)['Review'] == '0/2 votes · open'
    assert facts(issue)['Integration'] == 'Not integrated'
    assert issue['outcomes'] == [dict(label='Accept a1', status='Passed', basis='observed'),
                                 dict(label='Reject 1a', status='Required · not observed', basis='unknown')]
    links = actions(workspace, issue)
    assert set(links) == {'diff', 'task', 'session', 'trace', 'code', 'bea', 'cy', 'integrator', 'route'}
    assert {k for k, a in links.items() if a['group'] == 'Temporary demo roles'} == {'bea', 'cy', 'integrator'}
    assert [k for k, a in links.items() if a['style'] == 'primary'] == ['diff']
    workspace.row_keys = {h: key for h, (_, key) in before.items() if key != 'cy'}
    assert 'cy' not in actions(workspace, presentation(workspace))


def test_pinned_diff_and_fresh_return(workspace):
    workspace.open(actions(workspace, presentation(workspace))['diff']['target'])
    diff = presentation(workspace)
    assert set(diff) == {'kind', 'title', 'summary', 'facts', 'lines', 'actions'}
    assert diff['kind'] == 'diff' and diff['title'] == 'parser.py'
    assert facts(diff)['Local check'] == 'PASS test_parser.py::test_name'
    assert diff['lines'] == [
        dict(kind='hunk', text='@@ -1,2 +1,2 @@'),
        dict(kind='context', text=' def identifier(text):'),
        dict(kind='remove', text='-    return text.isalpha()'),
        dict(kind='add', text='+    return bool(text) and text[0].isalpha() and text.isalnum()'),
    ]
    for key in ('impact', 'behavior', 'tree'):
        links = actions(workspace, diff)
        assert len(links) == len(workspace.actions) == 4
        assert links['impact']['style'] == 'primary'
        old = links[key]['target']
        workspace.open(old)
        assert presentation(workspace) is None
        workspace.back()
        restored = presentation(workspace)
        assert restored['lines'] == diff['lines']
        assert actions(workspace, restored)[key]['target'] != old
        diff = restored
    workspace.back()
    assert presentation(workspace)['kind'] == 'issue'


def test_integration_does_not_accept_task_record_receipt_or_publish(workspace):
    for actor, key in [('bea', 'approve'), ('cy', 'approve'), ('integrator', 'integrate')]:
        activate(workspace, actor)
        assert presentation(workspace) is None
        activate(workspace, key)
        assert presentation(workspace) is None
        activate(workspace, 'confirm')
        workspace.back()
    issue = presentation(workspace)
    assert facts(issue)['Review'] == '2/2 votes · accepted'
    assert facts(issue)['Integration'] == 'Integrated into a local Pack'
    assert facts(issue)['Task'] == 'queued'
    assert facts(issue)['Issue journal'] == 'No integration recorded'
    assert facts(issue)['Publication'] == 'No publication observed'
    assert 'releases' not in actions(workspace, issue)
    workspace.open(actions(workspace, issue)['receipt']['target'])
    assert presentation(workspace) is None
    activate(workspace, 'record')
    assert presentation(workspace) is None
    activate(workspace, 'confirm')
    workspace.back()
    assert facts(presentation(workspace))['Issue journal'] == 'Integration recorded'
