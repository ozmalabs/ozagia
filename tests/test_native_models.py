import json
import os

import pytest

from ozagia import native_models as models, native_ollama


class Endpoint:
    status = 200
    loaded = False
    timeout_after_send = False
    unchanged = False

    def __init__(self):
        self.calls = []
        self.tag = dict(name='atlas:4b', model='atlas:4b', digest='a' * 64, size=10)
        self.info = dict(details={'format': 'gguf'}, capabilities=['completion'])
        self.reply = {}

    def connect(self, host, port, timeout):
        assert (host, port) == ('127.0.0.1', 11434)
        return self

    def request(self, method, path, body=None, headers=None):
        self.calls.append((method, path, json.loads(body) if body else None))

    def getresponse(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def close(self):
        pass

    def read(self, size):
        method, path, body = self.calls[-1]
        if path == '/api/tags':
            data = dict(models=[self.tag])
        elif path == '/api/ps':
            data = dict(models=[self.tag] if self.loaded else [])
        elif path == '/api/show':
            assert body == {'model': 'atlas:4b'}
            data = self.info
        else:
            assert (method, path) == ('POST', '/api/generate')
            load = body['keep_alive'] != 0
            if not self.unchanged:
                self.loaded = load
            if self.timeout_after_send:
                raise TimeoutError
            data = dict(model='atlas:4b', done=True, done_reason='load' if load else 'unload') | self.reply
        return json.dumps(data).encode()[:size]

    @property
    def requests(self):
        return [body for _, path, body in self.calls if path == '/api/generate']


@pytest.fixture
def endpoint(monkeypatch):
    server = Endpoint()
    for module in (models, native_ollama):
        monkeypatch.setattr(module, 'HTTPConnection', server.connect)
    return server


def choose(ws, label):
    handle, = [row['id'] for row in ws.current['rows'] if row['label'] == label]
    ws.open(handle)
    return handle


@pytest.mark.parametrize('loaded', [False, True])
def test_review_once(endpoint, loaded):
    endpoint.loaded = loaded
    with models.ThreadPoolExecutor() as executor:
        controller = models.Models(executor)
        ws = models.ModelWorkspace(controller)
        assert ws.current['local_models'] is True
        choose(ws, 'atlas:4b')
        action = 'Unload' if loaded else 'Load for 5 minutes'
        choose(ws, action)
        assert 'a' * 64 in ws.current['rows'][1]['detail']
        choose(ws, 'Cancel')
        assert not endpoint.requests
        choose(ws, action)
        handle = choose(ws, 'Confirm · ' + action)
        with pytest.raises(ValueError):
            ws.open(handle)
        controller.open('apply')
        assert controller.job.result().startswith('Verified ')
        ws.tick()
        assert 'Verified' in ws.current['title']
        ws.back()
        ws.browse('inference')
        assert 'Verified' in ws.current['title']
    assert endpoint.requests == [dict(model='atlas:4b', stream=False, keep_alive=0 if loaded else '5m')]
    assert [path for _, path, _ in endpoint.calls][-3:] == ['/api/generate', '/api/tags', '/api/ps']


@pytest.mark.parametrize('change', ['digest', 'remote_tag', 'remote_show', 'residency', 'format'])
def test_revalidate_after_review(endpoint, change):
    with models.ThreadPoolExecutor() as executor:
        controller = models.Models(executor)
        ws = models.ModelWorkspace(controller)
        choose(ws, 'atlas:4b')
        choose(ws, 'Load for 5 minutes')
        if change == 'digest':
            endpoint.tag.update(digest='b' * 64)
        elif change == 'remote_tag':
            endpoint.tag.update(remote_model='other')
        elif change == 'remote_show':
            endpoint.info.update(remote_host='other')
        elif change == 'residency':
            endpoint.loaded = True
        else:
            endpoint.info['details'].clear()
        choose(ws, 'Confirm · Load for 5 minutes')
        assert controller.job.result().startswith('Blocked')
        assert not endpoint.requests


def test_delayed_unload_only_rechecks_inventory(endpoint, monkeypatch):
    endpoint.loaded = endpoint.unchanged = True
    monkeypatch.setattr(models.time, 'sleep', lambda _: setattr(endpoint, 'loaded', False))
    assert models.apply(models.inventory()['atlas:4b']) == 'Verified unloaded'
    assert len(endpoint.requests) == 1


@pytest.mark.parametrize('failure', ['timeout_after_send', 'unchanged', 'wrong_ack'])
def test_unknown_is_final(endpoint, failure):
    if failure == 'wrong_ack':
        endpoint.reply.update(done_reason='stop')
    else:
        setattr(endpoint, failure, True)
    with models.ThreadPoolExecutor() as executor:
        controller = models.Models(executor)
        controller.open('atlas:4b')
        controller.open('apply')
        assert controller.job.result() == 'Unknown · no retry'
        assert controller.open('apply')['title'] == 'Unknown · no retry'
        assert len(endpoint.requests) == 1


def test_cloud_excluded(endpoint):
    endpoint.tag.update(name='atlas:4b-cloud', model='atlas:4b-cloud')
    assert models.inventory() == {}
    assert not endpoint.requests


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='needs Qt')
@pytest.mark.parametrize('loaded', [False, True])
def test_qt_lifecycle(endpoint, loaded):
    endpoint.loaded = loaded
    with models.ThreadPoolExecutor() as executor:
        controller = models.Models(executor)
        ws = models.ModelWorkspace(controller)
        choose(ws, 'atlas:4b')

        def keys():
            yield 'tab-space'
            yield 'tab-space'
            if ws.current.get('watching'):
                yield 'wait-refresh'
            yield 'render'

        models.run_native(ws, keys=keys())
        assert 'Verified' in ws.current['title'] and len(endpoint.requests) == 1


def test_qt_status_and_opt_in(monkeypatch, endpoint):
    frames = []
    monkeypatch.setattr(models, 'run_native', lambda ws: frames.append(ws.current))
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', 'true')
    with pytest.raises(SystemExit):
        models.main(['--live', '--qt'])
    assert not frames and not endpoint.calls
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', '1')
    assert models.main(['--live', '--qt']) == 1
    assert frames[0]['local_models'] is True and 'rehearsal' not in frames[0]
    assert not endpoint.requests


def test_live_required_and_terminal_cancel(monkeypatch, endpoint):
    monkeypatch.delenv('OZAGIA_EVAL_LIVE', raising=False)
    with pytest.raises(SystemExit):
        models.main(['--live', '--qt'])
    monkeypatch.setenv('OZAGIA_EVAL_LIVE', '1')
    for args in ([], ['--qt'], ['--li']):
        with pytest.raises(SystemExit):
            models.main(args)
    assert not endpoint.calls
    commands = iter(['2', '2', '1', 'q'])
    output = []
    terminal = models.run_terminal
    monkeypatch.setattr(models, 'run_terminal', lambda ws: terminal(ws, read=lambda _: next(commands), write=output.append))
    assert models.main(['--live']) == 1
    assert any('Confirm · Load' in line for line in output)
    assert not endpoint.requests
