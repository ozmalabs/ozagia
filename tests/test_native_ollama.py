import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from ozagia import native_ollama as service
from ozagia.native_workspace import Workspace, main, run_native


@pytest.fixture
def endpoint(monkeypatch):
    tags = [dict(name=name, size=i * 2**30, digest=str(i) * 64,
                 details=dict(parameter_size='4B', quantization_level='Q4', template='secret'))
            for i, name in enumerate(('alpha:4b', 'beta:4b'), 1)]
    live = [dict(tags[0], size_vram=123)]
    state = SimpleNamespace(tags=tags, live=live, calls=[], status=200, raw=None)

    class Client:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ('127.0.0.1', 11434, 2)

        def request(self, method, path):
            assert method == 'GET' and path in ('/api/tags', '/api/ps')
            state.calls.append(path)
            self.models = state.tags if path == '/api/tags' else state.live

        def getresponse(self):
            self.status = state.status
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            assert limit == 1048577
            return state.raw or json.dumps(dict(models=self.models)).encode()

        def close(self):
            pass

    monkeypatch.setattr(service, 'HTTPConnection', Client)
    return state


def shell():
    ws = Workspace({}, 'Local', factories={'inference': service.Inventory})
    ws.browse('inference')
    return ws


def click(ws, label):
    return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))


def test_snapshot_compare_and_refresh(endpoint):
    ws = shell()
    assert '1 loaded · 2 installed' in ws.current['title'] and 'secret' not in str(ws.current)
    assert 'beta:4b' not in str(click(ws, 'Show loaded only'))
    click(ws, 'Show all models')
    assert 'VRAM 123' in str(click(ws, 'alpha:4b'))
    click(ws, 'Pin for comparison')
    assert '+1.00 GiB' in str(click(ws, 'beta:4b'))
    ws.back()
    assert endpoint.calls == ['/api/tags', '/api/ps']
    stale = ws.current['rows'][0]['id']
    endpoint.live.clear()
    fresh = click(ws, 'Refresh inventory')
    assert '0 loaded' in fresh['title'] and 'Clear comparison' not in str(fresh)
    with pytest.raises(ValueError):
        ws.open(stale)
    endpoint.status = 302
    assert 'unavailable' in click(ws, 'Refresh inventory')['title']
    assert 'alpha' not in str(ws.current)


@pytest.mark.parametrize('bad', ['digest', 'size', 'name', 'duplicate', 'unknown', 'oversize', 'ambiguous'])
def test_fail_closed(endpoint, bad):
    if bad == 'digest':
        endpoint.live[0]['digest'] = 'a' * 64
    elif bad == 'size':
        endpoint.tags[0]['size'] = True
    elif bad == 'name':
        endpoint.tags[1]['name'] = 'bad\nname'
    elif bad == 'duplicate':
        endpoint.tags.append(endpoint.tags[0])
    elif bad == 'unknown':
        endpoint.live[0]['name'] = 'unknown'
    elif bad == 'oversize':
        endpoint.raw = b' ' * 1048577
    else:
        endpoint.raw = b'{"models":[],"models":[]}'
    assert 'unavailable' in shell().current['title']


def test_explicit_source_only(endpoint, capsys):
    for flag in ('--demo', '--root=.', '--pack=sample'):
        with pytest.raises(SystemExit):
            main(['--ollama', flag, '--json'])
    assert not endpoint.calls
    main(['--ollama', '--json'])
    assert 'Local Ollama' in capsys.readouterr().out


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_qt_inventory_search(endpoint):
    ws = shell()
    result = run_native(ws, keys=iter(['search:beta', 'render']))
    assert result['surface'] == 'qt'
    assert [r['label'] for r in ws.current['rows']] == ['beta:4b']


@pytest.mark.skipif(os.getenv('OZAGIA_OLLAMA_INSPECT') != '1', reason='trusted local Ollama required')
def test_against_ollama_cli():
    models = service.snapshot()
    for op in ('list', 'ps'):
        output = subprocess.check_output(['ollama', op], text=True, timeout=10,
                                         env=dict(os.environ, OLLAMA_HOST='http://127.0.0.1:11434',
                                                  NO_PROXY='127.0.0.1', no_proxy='127.0.0.1'))
        rows = {p[0]: p[1] for line in output.splitlines()[1:] if (p := line.split())}
        expected = {name: m.digest[:12] for name, m in models.items() if op == 'list' or m.memory is not None}
        if expected != rows:
            pytest.fail('local inventory changed or differs from CLI')
