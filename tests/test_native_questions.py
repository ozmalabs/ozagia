import os

import pytest

from ozagia import native_local_read as p, native_ollama


def click(ws, name):
    return ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == name))


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    models = ['example:1b', 'example:3b']
    tags = [dict(name=name, digest=str(i) * 64) for i, name in enumerate(models)]
    meta = dict(details=dict(format='gguf'), capabilities=['completion'])
    generated = []

    def request(path, body=None):
        if path == '/api/tags':
            return dict(models=tags)
        if path == '/api/show':
            return meta
        assert path == '/api/generate'
        generated.append(body)
        return dict(model=body['model'], response='Four\x1b\u202e', prompt_eval_count=25,
                    eval_count=2, done=True, done_reason='stop')

    monkeypatch.setattr(p, 'request', request)
    monkeypatch.setattr(native_ollama, 'snapshot', lambda: {
        r['name']: native_ollama.Model(r['name'], r['digest'], 512, '1B', 'Q4', None, None) for r in tags})
    with p.ThreadPoolExecutor(max_workers=1) as executor:
        controller = p.Questions(p.Question(tmp_path), executor)
        ws = p.EvaluationWorkspace(controller)
        click(ws, 'example:3b')
        yield ws, controller, generated, tags, meta


def test_review_and_readback(fixture):
    ws, controller, generated, _, _ = fixture
    click(ws, 'Ask this model')
    for bad in (' ', 'é' * 257, 'bad\u202etext'):
        assert 'input' in ws.submit(bad)
    ws.submit('Draft')
    assert click(ws, 'Edit question')['input']['value'] == 'Draft'
    ws.submit('2+2?')
    click(ws, 'Send one question')
    click(ws, 'Cancel')
    assert not generated
    review = click(ws, 'Send one question')
    assert '2+2?' in str(review) and 'example:3b' in str(review)
    click(ws, 'Confirm · Send one question')
    controller.job.result(timeout=2)
    ws.tick()
    assert 'Four' == ws.current['rows'][0]['detail'] and 'settled 27' in str(ws.current)
    assert generated == [dict(model='example:3b', prompt='2+2?', stream=False,
                              options=dict(temperature=0, num_predict=128, num_ctx=2048))]
    assert 'Four' not in str(controller.probe.owner.recover())
    ws.back()
    ws.back()
    assert 'Ask this model' not in str(click(ws, 'example:1b'))


@pytest.mark.parametrize('bad', [dict(remote_host='example.invalid'), dict(capabilities=['embedding']), dict(details={})])
def test_forbid_nonlocal_or_unsupported(fixture, bad):
    ws, _, generated, _, metadata = fixture
    metadata.update(bad)
    assert 'unavailable' in click(ws, 'Ask this model')['title']
    assert not generated


def test_stale_digest(fixture):
    ws, _, generated, tags, _ = fixture
    click(ws, 'Ask this model')
    ws.submit('Question')
    click(ws, 'Send one question')
    tags[1]['digest'] = 'e' * 64
    assert 'unavailable' in click(ws, 'Confirm · Send one question')['title']
    assert not generated


@pytest.mark.parametrize('change,expected', [({'done_reason': 'length'}, 'Partial answer'),
                                             ({'eval_count': 129}, 'No retry'),
                                             ({'prompt_eval_count': 1024}, 'No retry'),
                                             ({'model': 'unknown'}, 'No retry')])
def test_accounting_guards_and_no_replay(fixture, monkeypatch, change, expected):
    ws, controller, generated, _, _ = fixture
    request = p.request

    def changed(path, body=None):
        result = request(path, body)
        if path == '/api/generate':
            result.update(change)
        return result

    monkeypatch.setattr(p, 'request', changed)
    click(ws, 'Ask this model')
    ws.submit('2+2?')
    click(ws, 'Send one question')
    click(ws, 'Confirm · Send one question')
    controller.job.result(timeout=2)
    ws.tick()
    assert expected in str(ws.current)
    ws.back()
    assert expected in str(click(ws, 'Inspect question'))
    assert len(generated) == 1
    if expected == 'No retry':
        assert controller.probe.owner.recover()[0]['budget_amount'] == '1024'


@pytest.mark.skipif(os.getenv('OZAGIA_NATIVE_TEST') != '1', reason='requires Qt')
def test_qt_review(fixture):
    ws, _, generated, _, _ = fixture
    click(ws, 'Ask this model')
    def keys():
        yield 'submit:2+2?'
        yield 'space'
        yield 'tab-space'
        if ws.current.get('watching'):
            yield 'wait-refresh'
        yield 'render'
    p.run_native(ws, keys=keys())
    assert 'Four' in str(ws.current) and len(generated) == 1
