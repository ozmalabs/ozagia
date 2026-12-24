import json
from contextlib import ExitStack

import pytest

from ozagia.core import gate_policy
from ozagia.native_sessions import demo_controller


def ids(page):
    return [row['id'] for row in page['rows']]


def confirm(ui, action):
    token, = ids(ui.open(action))
    return ui.open(token)


def test_fork_interrupted_parent_independent_turn_and_consent():
    with ExitStack() as stack:
        ui = demo_controller(stack)
        assert 'fork' not in ids(confirm(ui, 'start'))
        parent = ui.session
        assert 'fork' in ids(confirm(ui, 'cancel'))
        root = ui.bridge.owner_root
        original = (root / f'{parent}.json').read_bytes()
        entry = ui.bridge.map.read()['sessions'][parent]
        obsolete, = ids(ui.open('fork'))
        review = ui.submit('Try a different parser')
        assert ui.open(obsolete) == review
        detail = review['rows'][0]['detail']
        assert 'Atlas · new' in detail and parent in detail and 'interrupted' in detail
        assert 'Inspect parser regression' in detail and 'Try a different parser' in detail
        token, = ids(review)
        page = ui.open(token)
        child = ui.session
        assert child != parent and ui.open(token) == page
        record = json.loads((root / f'{child}.json').read_text())
        assert record['turn_count'] == len(record['turns']) == 1
        assert record['messages'][0] == ['You', detail.split('worker · request: ')[1]]
        assert record['turns'][0]['requested_by']
        deny, = [key for key in ids(page) if key.startswith('deny:')]
        ui.open(deny)
        sessions = ui.bridge.map.read()['sessions']
        assert set(sessions) == {parent, child} and sessions[parent] == entry
        assert sessions[child]['turns'][0]['requested'] is None
        assert (root / f'{parent}.json').read_bytes() == original


def test_failed_turn_can_fork_without_inheriting_consent():
    with ExitStack() as stack:
        ui = demo_controller(stack)
        page = confirm(ui, 'start')
        parent = ui.session
        (ui.bridge.owner_root / 'grammar.txt').unlink()
        allow, = [key for key in ids(page) if key.startswith('allow:')]
        assert ui.open(allow)['rows'][0]['label'] == 'failed'
        fork = confirm(ui, 'fork')
        assert parent != ui.session and 'Sandbox read unavailable' in str(fork)
        assert ui.open(allow) == fork and any(key.startswith('allow:') for key in ids(fork))


def test_seed_context_is_bounded_filtered_and_rechecked():
    with ExitStack() as stack:
        ui = demo_controller(stack)
        parent = ids(ui.view())[0]
        path = ui.bridge.owner_root / f'{parent}.json'
        record = json.loads(path.read_text())
        record['messages'] = [['You', 'omitted'], ['Status', 'a' * 300 + 'suffix'],
                              ['You', 'review /home/private/file'], ['Status', 'done']]
        path.write_text(json.dumps(record))
        ui.open(parent)
        review = ui.open('fork')
        detail = review['rows'][0]['detail']
        assert 'a' * 159 + '…' in detail and 'done' in detail
        assert all(word not in detail for word in ('omitted', 'suffix', 'private'))
        record['messages'][-1][1] = 'changed'
        path.write_text(json.dumps(record))
        assert 'unavailable' in ui.open(ids(review)[0])['title']
        assert not ui.bridge.map.read()['sessions'] and not ui.pending
        ui.open('archive')
        ui.open('archived')
        archived = ui.open(parent)
        assert 'restore' in ids(archived) and ui.open('fork') == archived


def test_fork_policy_change_consumes_confirmation(monkeypatch):
    with ExitStack() as stack:
        ui = demo_controller(stack)
        ui.open(ids(ui.view())[0])
        token, = ids(ui.open('fork'))
        monkeypatch.setattr(ui.bridge, '_policy', lambda p: gate_policy.Effective(p, 'changed', gate_policy.Policy()))
        assert 'unavailable' in ui.open(token)['title']
        assert token not in ids(ui.view()) and not ui.pending and not ui.bridge.map.read()['sessions']


@pytest.mark.parametrize('restart', [False, True])
def test_fork_lost_reply_lookup_only(restart, monkeypatch):
    with ExitStack() as stack:
        ui = demo_controller(stack)
        parent = ids(ui.view())[0]
        ui.open(parent)
        path = ui.bridge.owner_root / f'{parent}.json'
        before = path.read_bytes()
        assert 'recover' in ids(confirm(ui, 'fork_disconnect'))
        assert 'session' not in ui.pending and parent in ui.pending['request']
        ui = ui.reopen(restart=restart)
        monkeypatch.setattr(ui.bridge, 'submit', lambda *a, **kw: pytest.fail('resubmitted'))
        with monkeypatch.context() as patch:
            patch.setattr(ui.bridge, 'lookup', lambda *a: {'accepted': False})
            assert 'recover' in ids(ui.open('recover'))
            assert 'fork' not in ids(ui.open(parent))
            ui.back()
        assert 'accepted' in ui.open('recover')['title']
        assert ui.session != parent and not ui.pending
        child, = ui.bridge.map.read()['sessions']
        assert child == ui.session and path.read_bytes() == before
        assert json.loads((path.parent / f'{child}.json').read_text())['turn_count'] == 1
