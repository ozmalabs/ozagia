import pytest

from scripts import native_local_read as probe


@pytest.fixture
def local(tmp_path, monkeypatch):
    calls = []
    model = dict(name=probe.MODEL, digest='a' * 64)
    reply = dict(model=probe.MODEL, done=True, done_reason='stop', response='Atlas\n',
                 prompt_eval_count=20, eval_count=3)

    def request(path, body=None):
        if path == '/api/tags':
            return dict(models=[model])
        assert path == '/api/generate'
        calls.append(body)
        assert controller.owner.recover()[0]['budget_state'] == 'reserved'
        return reply

    monkeypatch.setattr(probe, 'request', request)
    controller = probe.Probe(tmp_path)
    ws = probe.Workspace({}, 'Live Ollama', factories={'inference': lambda: controller}, demo=True)
    ws.browse('inference')
    ws.open(ws.current['rows'][0]['id'])
    return ws, controller, calls, reply, model


def test_review_and_once(local):
    ws, controller, calls, _, _ = local
    assert not calls
    confirm = ws.current['rows'][1]['id']
    assert 'settled 23' in str(ws.open(confirm))
    with pytest.raises(ValueError):
        ws.open(confirm)
    controller.open('read')
    assert len(calls) == 1 and calls[0]['options']['num_predict'] == 8
    assert calls[0]['prompt'] == probe.PROMPT


def test_stale_model(local):
    ws, _, calls, _, model = local
    model['digest'] = 'b' * 64
    assert 'unavailable' in ws.open(ws.current['rows'][1]['id'])['title']
    assert not calls


@pytest.mark.parametrize('change', [dict(done=False), dict(eval_count=9), dict(prompt_eval_count=255),
                                    dict(eval_count=True), dict(model='other'), dict(done_reason='length')])
def test_uncertain_usage_stays_held(local, change):
    ws, controller, calls, reply, _ = local
    reply.update(change)
    assert 'no retry' in str(ws.open(ws.current['rows'][1]['id']))
    controller.open('read')
    row, = controller.owner.recover()
    assert len(calls) == 1 and row['budget_amount'] == '256' and row['budget_state'] == 'unknown'
