import json
from contextlib import ExitStack
from pathlib import Path
from socketserver import UnixStreamServer
from tempfile import TemporaryDirectory
from threading import Thread

import pytest

from ozagia.core import gate_policy, project_registry
from ozagia.harness.agent_service import AgentService, _Handler
from ozagia.native_sessions import demo_controller, local_controller


def ids(page):
    return [row['id'] for row in page['rows']]


def confirm(controller, action):
    review = controller.open(action)
    assert 'Review' in review['title']
    key, = ids(review)
    return controller.open(key)


def test_disconnect_recover_cancel_continue(tmp_path, monkeypatch):
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(tmp_path))
    with ExitStack() as stack:
        controller = demo_controller(stack)
        root = controller.bridge.owner_root
        assert len(ids(controller.view())) == 22
        page = confirm(controller, 'disconnect')
        assert 'do not retry' in str(page) and 'start' not in ids(page)
        original = controller.pending.copy()
        assert original['idempotency_key'] not in str(page)
        before = controller.bridge.map.path.read_bytes()
        history = controller.open('recover')
        assert 'accepted' in history['title'] and 'Tool denied' in str(history)
        assert controller.bridge.map.path.read_bytes() == before
        sid, worker = ids(history)[:2]
        assert 'Checking grammar' in str(controller.open(worker))
        assert controller.back()['focus'] == worker
        recorded = controller.open('turn-records')
        assert 'Request SHA-256' in str(recorded) and 'cost unverified' in recorded['title']
        assert original['idempotency_key'] not in str(recorded)
        assert controller.back()['focus'] == 'turn-records'
        assert 'Cancelled' in str(confirm(controller, 'cancel'))
        assert 'running' in str(confirm(controller, 'continue'))
        assert controller.session == sid
        turns = controller.bridge.map.read()['sessions'][sid]['turns']
        assert len(turns) == 2 and turns[0]['cancelled_by_creator']
        assert controller.back()['focus'] == sid
        assert controller.back() is None
    assert not root.exists() and not list(tmp_path.iterdir())


def test_governed_review_superseded_and_consumed(monkeypatch):
    with ExitStack() as stack:
        controller = demo_controller(stack)
        assert controller.actor.governed
        stale, = ids(controller.open('start'))
        assert controller.back()['focus'] == 'start'
        current, = ids(controller.open('start'))
        assert ids(controller.open(stale)) == [current]
        with monkeypatch.context() as patch:
            patch.setattr(controller.bridge, '_policy', lambda p: gate_policy.Effective(p, 'changed', gate_policy.Policy()))
            assert 'unavailable' in controller.open(current)['title']
            assert not controller.bridge.map.read()['sessions']
        page = confirm(controller, 'start')
        assert 'cancel' in ids(page)
        assert controller.open(current) == page
        assert len(controller.bridge.map.read()['sessions']) == 1


def test_unconfirmed_recovery_never_replays(monkeypatch):
    with ExitStack() as stack:
        controller = demo_controller(stack)
        confirm(controller, 'disconnect')
        payload = controller.pending.copy()
        with monkeypatch.context() as patch:
            patch.setattr(controller.bridge, '_turn_accepted', lambda *args: False)
            for _ in range(2):
                page = controller.open('recover')
                assert 'unknown' in str(page) and 'start' not in ids(page)
                assert controller.pending == payload
        assert 'accepted' in controller.open('recover')['title']
        entry, = controller.bridge.map.read()['sessions'].values()
        assert len(entry['turns']) == 1


def test_real_local_service_navigation_is_read_only(monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        project_registry.add_project(root, 'atlas', 'Atlas', root)
        service = AgentService(root, None, [])
        service.directory.mkdir(parents=True)
        sock = service.directory / 'agent.sock'
        sid = 'a' * 32
        path = service.directory / f'{sid}.json'
        record = dict(root=str(root), session=sid, state='running', messages=[['You', 'Parser check']],
                      activity={'worker': ['worker', ['a', 'Grammar', 'Held', 'Denied /home/alice/test']]})
        path.write_text(json.dumps(record))
        before = path.read_bytes()
        calls = []
        handle = service.handle

        def read_only(request):
            calls.append(request['op'])
            assert request['op'] in {'status', 'list'}
            return handle(request)

        service.handle = read_only
        server = stack.enter_context(UnixStreamServer(str(sock), _Handler))
        server.service = service
        thread = Thread(target=server.serve_forever, args=(.05,))
        thread.start()
        stack.callback(thread.join)
        stack.callback(server.shutdown)
        controller = local_controller(root, 'atlas', sock, query='PARSER')
        assert ids(controller.view()) == [sid]
        assert ids(controller.open('start')) == [sid]
        history = controller.open(sid)
        assert history['rows'][0]['label'] == 'interrupted'
        _, worker, message = ids(history)
        assert 'Denied' in str(controller.open(worker)) and '/home' not in str(controller.view())
        assert controller.back()['focus'] == worker
        assert 'Parser check' in str(controller.open(message))
        assert controller.back()['focus'] == message
        assert controller.back()['focus'] == sid
        direct = local_controller(root, 'atlas', sock, session=sid)
        assert direct.open('cancel') == history
        assert path.read_bytes() == before and set(calls) == {'status', 'list'}
        from ozagia.native_workspace import SessionMonitor, Workspace
        monitor = Workspace({}, 'Local', factories={'sessions': lambda: SessionMonitor(direct)})
        page = monitor.browse('sessions')
        monitor.open(next(r['id'] for r in page['rows'] if r['label'] == 'Watch session'))
        assert monitor.tick() is None
        updated = dict(record, messages=[['You', 'Updated session']])
        path.write_text(json.dumps(updated))
        fresh = monitor.tick()
        assert 'Updated session' in str(fresh) and 'Parser check' not in str(fresh)
        assert json.loads(path.read_bytes()) == updated and set(calls) == {'status', 'list'}
        path.write_text(json.dumps(dict(record, root=str(root / 'other'))))
        assert 'unavailable' in monitor.tick()['title'] and monitor.tick() is None
        assert direct.view()['rows'] == []
        calls.clear()
        project_registry.archive_project(root, 'atlas')
        assert not direct.view()['rows'] and not controller.open(sid)['rows'] and not calls
        with pytest.raises(ValueError):
            local_controller(root, 'atlas', sock)
