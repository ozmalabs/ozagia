import socketserver
import threading
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from ozagia import native_inference as ui
from ozagia.core.access import NOBODY
from ozagia.core.project_registry import add_project
from ozagia.harness.agent_service import AgentService, _Handler


def rows(page):
    assert page['show_details']
    result = {r['id']: r for r in page['rows']}
    assert len(result) == len(page['rows'])
    return result


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    with ExitStack() as stack:
        controller = ui.demo_controller(stack)
        yield controller
    assert not controller.root.exists()


def test_route_and_catalog(demo):
    assert 'edge/code' in rows(demo.view())['route']['detail']
    assert rows(demo.open('evidence'))['route']['label'] == 'reuse_evidence'
    assert 'reserve' not in rows(demo.open('budget'))
    assert demo.back()['focus'] == 'budget'
    assert rows(demo.open('task'))['route']['label'] == 'local_inference_candidate'
    assert rows(demo.open('task'))['route']['label'] == 'blocked'
    demo.open('task')
    demo.open('evidence')
    demo.open('revision')
    assert list(rows(demo.open('catalog'))) == ['route', 'automatic']
    demo.back()
    demo.open('revision')
    assert 'max cost unknown' in rows(demo.open('catalog'))['deployment:edge/unpriced']['detail']
    for pin, reason in [('cloud/fast', 'host-only'), ('edge/unpriced', 'cost'), ('edge/reviewer', 'availability')]:
        route = rows(demo.open('deployment:' + pin))['route']
        assert route['label'] == 'blocked' and reason in route['detail']
    assert rows(demo.open('deployment:edge/code'))['route']['label'] == 'pinned'
    assert rows(demo.open('automatic'))['route']['label'] == 'inference_candidate'
    assert demo.back()['focus'] == 'catalog'
    assert demo.back() is None


def test_settings_restart_and_restore(demo):
    path = ui.settings.repo_config_path(demo.root)
    demo.open('settings')
    demo.open('apply')
    assert 'question = "edge/code"' in rows(demo.open('preview'))['apply']['detail']
    assert not path.exists()
    assert rows(demo.open('apply'))['saved']['detail'] == 'edge/code'
    restarted = ui._Demo(demo.root)
    assert rows(restarted.view())['route']['label'] == 'pinned'
    demo.open('rollback')
    assert not path.exists()
    assert rows(restarted.view())['route']['label'] == 'inference_candidate'


def test_settings_conflict_and_external_lock(demo, monkeypatch):
    demo.open('settings')
    monkeypatch.setenv('OZAGIA_STATE_DIR', str(demo.root.parent))
    assert 'unavailable' in demo.open('preview')['title']
    monkeypatch.delenv('OZAGIA_STATE_DIR')
    demo.open('preview')
    path = ui.settings.repo_config_path(demo.root)
    path.parent.mkdir(exist_ok=True)
    path.write_text('# concurrent change')
    assert 'unavailable' in demo.open('apply')['title']
    assert path.read_text() == '# concurrent change'


def test_reservation_recovery_no_replay(demo, monkeypatch):
    demo.open('reserve')
    assert not demo._owner().recover()
    demo.open('budget')
    held = rows(demo.open('reserve'))
    assert 'Held 0.6' in held['cap']['detail'] and held['route']['label'] == 'blocked'
    monkeypatch.setattr(ui.LocalAssignmentOwner, 'assign', lambda *a, **kw: pytest.fail('replay'))
    demo.open('reserve')
    assert 'remains held' in rows(demo.open('missing'))['result']['detail']
    restarted = ui._Demo(demo.root)
    assert rows(restarted.open('budget'))['route']['label'] == 'blocked'
    settled = rows(restarted.open('recover'))
    assert 'actual 0.20' in settled['cap']['detail']
    assert settled['route']['label'] == 'inference_candidate'
    assert not {'recover', 'reserve'} & settled.keys()
    assert len(demo._owner().recover()) == 1


def test_disposable_service_lifecycle(demo, monkeypatch):
    monkeypatch.setattr(ui.RunBridge, '_rpc', lambda *a, **kw: pytest.fail('external RPC'))
    ready = rows(demo.open('service'))
    bridge = demo.drill.bridge
    assert isinstance(bridge.service, AgentService) and bridge.service.exe is None
    assert '1/1' in ready['capacity']['detail'] and 'ready' in ready['health']['label']
    assert '12 micro-USD actual' == ready['actual']['detail']
    assert '30 micro-USD reserved' == ready['held']['detail']
    assert '80 input · 20 output' in ready['tokens']['detail']
    for action in ('preview', 'confirm', 'restart', 'submit'):
        assert rows(demo.open(action)) == ready
    assert '0/1' in rows(demo.open('drain'))['capacity']['detail']
    plan = rows(demo.open('preview'))['confirm']['detail']
    assert 'edge/code' in plan and 'edge/backup' in plan and bridge.service.profiles['standby']['revision'] in plan
    assert bridge.service.profile['id'] == 'primary'
    changed = rows(demo.open('confirm'))
    assert 'previous' in changed['profile:primary']['label']
    assert 'active' in changed['profile:standby']['label'] and bridge.service.draining
    demo.open('rollback')
    restarted = rows(demo.open('restart'))
    assert bridge.service.stopping and demo.drill.bridge.service is not bridge.service
    assert 'active' in restarted['profile:primary']['label'] and 'confirm' not in restarted
    demo.open('drain')
    assert 'edge/backup' in rows(demo.open('recover'))['confirm']['detail']
    assert 'active' in rows(demo.open('confirm'))['profile:standby']['label']
    demo.open('rollback')
    assert 'active' in rows(demo.open('confirm'))['profile:primary']['label']
    assert 'ready' in rows(demo.open('resume'))['health']['label']
    assert demo.back()['focus'] == 'service'


def test_service_conflict_busy_and_discard(demo):
    demo.open('service')
    service = demo.drill.bridge.service
    service.active = ('a' * 32, None)
    assert 'busy' in rows(demo.view())['health']['label']
    assert not {'restart', 'preview'} & rows(demo.open('drain')).keys()
    service.active = None
    demo.open('preview')
    service.selection_epoch = 'changed'
    refused = rows(demo.open('confirm'))
    assert 'refused' in refused['health']['detail'] and 'confirm' not in refused
    for action in ('cancel', 'resume', 'back'):
        demo.open('drain')
        demo.open('preview')
        if action == 'back':
            demo.back()
            demo.open('service')
        else:
            demo.open(action)
        assert 'confirm' not in rows(demo.open('confirm'))
    assert service.profile['id'] == 'primary'


def test_fallback_history_is_simulation_only(demo):
    demo.open('service')
    event = rows(demo.open('fallback'))['event:0']['detail']
    assert 'cloud blocked' in event and 'host-only' in event and 'candidate edge/backup' in event
    demo.open('drain')
    demo.open('preview')
    demo.open('confirm')
    history = rows(demo.open('fallback'))
    assert 'candidate edge/code' in history['event:0']['detail'] and history['event:1']['detail'] == event
    assert demo.drill.bridge.service.profile['id'] == 'standby'
    assert rows(demo.open('restart'))['event:1']['detail'] == event
    assert not demo._owner().recover()


def test_real_service_reads_only(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    repo = tmp_path / 'repo'
    repo.mkdir()
    add_project(tmp_path, 'atlas', 'Atlas', repo)
    sock = tmp_path / 'agent.sock'
    profile = dict(id='local', label='Local', model='edge/code', revision='7')
    mesh = SimpleNamespace(principal='alice', mesh='test', authorize=lambda *a: True,
                           owner=SimpleNamespace(usage=lambda _: [dict(principal='alice', reserved=42),
                                                                  dict(principal='bob', reserved=99)]))
    service = AgentService(repo, None, [], profiles={'local': profile}, profile=profile, inference_mesh=mesh)
    calls = []

    def handle(request):
        calls.append(request['op'])
        return service.handle(request)

    with socketserver.UnixStreamServer(str(sock), _Handler) as server:
        server.service = SimpleNamespace(handle=handle)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            controller = ui.local_controller(tmp_path, 'atlas', sock)
            assert 'active' in rows(controller.open('profiles'))['profile:local']['label']
            assert controller.back()['focus'] == 'profiles'
            assert rows(controller.open('usage'))['held']['detail'] == '42 micro-USD reserved'
            assert calls == ['status', 'status', 'mesh_usage']
            service.root = tmp_path
            assert not rows(controller.view()) and calls[-1] == 'status'
            before = calls.copy()
            actor = ui.local_actor(NOBODY)
            monkeypatch.setattr(ui, 'local_actor', lambda: actor)
            assert not rows(controller.view()) and calls == before
            controller.back()
            assert controller.back() is None
        finally:
            server.shutdown()
            thread.join()
    with pytest.raises(ValueError):
        ui.local_controller(tmp_path, 'missing', sock)
