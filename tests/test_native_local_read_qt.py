import os
from threading import Event

import pytest

from ozagia import native_local_read as probe, native_ollama


def choose(ws, label):
    return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))


@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    calls = []
    tag = dict(name=probe.MODEL, digest='a' * 64)

    def request(path, body=None):
        if path == '/api/tags':
            return dict(models=[tag])
        calls.append(body)
        return dict(model=probe.MODEL, done=True, done_reason='stop', response='Atlas',
                    prompt_eval_count=20, eval_count=3)

    def snapshot():
        return {name: native_ollama.Model(name, tag['digest'], 512, '4B', 'Q4', None, None)
                for name in (probe.MODEL, 'another:1b')}

    monkeypatch.setattr(native_ollama, 'snapshot', snapshot)
    monkeypatch.setattr(probe, 'request', request)
    with probe.ThreadPoolExecutor(max_workers=1) as executor:
        controller = probe.EvaluationInventory(probe.Probe(tmp_path), executor)
        ws = probe.EvaluationWorkspace(controller)
        assert 'local_evaluation' in ws.current and 'rehearsal' not in ws.current
        assert 'Local evaluation' not in str(choose(ws, 'another:1b'))
        ws.back()
        choose(ws, probe.MODEL)
        choose(ws, 'Local evaluation')
        yield ws, calls, tag


def test_review_cancel_and_stale_inventory(evaluation):
    ws, calls, tag = evaluation
    choose(ws, 'Run one local question')
    choose(ws, 'Cancel')
    ws.back()
    choose(ws, 'Local evaluation')
    choose(ws, 'Run one local question')
    tag['digest'] = 'b' * 64
    assert 'unavailable' in choose(ws, 'Confirm · Run one local question')['title']
    assert not calls


def test_navigation_during_generation(evaluation, monkeypatch):
    ws, calls, _ = evaluation
    request = probe.request
    started, release = Event(), Event()

    def slow(path, body=None):
        if path == '/api/generate':
            started.set()
            assert release.wait(5)
        return request(path, body)

    monkeypatch.setattr(probe, 'request', slow)
    choose(ws, 'Run one local question')
    try:
        page = choose(ws, 'Confirm · Run one local question')
        assert page['watching'] and started.wait(2)
        assert ws.tick() is None
        ws.back()
        assert ws.tick() is None
        assert choose(ws, 'Local evaluation')['watching']
        assert choose(ws, 'Check progress')['watching']
    finally:
        release.set()
    ws.controllers['inference'].job.result(timeout=5)
    assert 'settled 23' in str(ws.tick())
    assert len(calls) == 1


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_confirm_once_in_qt(evaluation):
    ws, calls, _ = evaluation
    def keys():
        yield 'space'
        yield 'tab-space'
        if ws.current.get('watching'):
            yield 'wait-refresh'
        yield 'render'
    probe.run_native(ws, keys=keys())
    assert 'settled 23' in str(ws.current)
    ws.back()
    assert 'Answer matched' in str(choose(ws, 'Local evaluation'))
    assert len(calls) == 1
