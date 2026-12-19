from hashlib import sha256
import pytest
from ozagia.core.decision_worker import Question, recommend, nemotron_choice
from ozagia.core.supervised import propose, stage, extend_handlers
from ozagia.core.round_loop import tick


def test_decision_is_implementation_independent():
    q = Question('Which repair?', (('failure', 'both'),), (('a', 'first'), ('b', 'both')))
    def local(request):
        assert list(request['questions']['route']['criteria']) == ['a', 'b']
        return {'route': {'probabilities': [0.1, 0.9]}}
    assert recommend(q, nemotron_choice(local)) == recommend(q, lambda _: {'a': -2, 'b': 3}) == 'b'
    assert recommend(q, lambda _: None) is None
    assert recommend(Question('One option', (), (('x', 'only'),)), nemotron_choice(local)) is None
    assert recommend(q, lambda _: {'a': 1, 'b': 1}) is None
    for scores in [{'a': 1}, {'a': True, 'b': 0}, {'a': 1, 'b': float('nan')}, {'execute': 1}]:
        with pytest.raises(ValueError):
            recommend(q, lambda _: scores)


TEXT = 'def f():\n    try: pass\n    except (TypeError, ValueError): pass\n'


@pytest.mark.parametrize('raw', ['{"handlers":[true]}','{"handlers":[99]}',
                                  '{"handlers":[3],"handlers":[3]}','{"handlers":[3],"cmd":"x"}'])
def test_bad_selection(raw):
    with pytest.raises(ValueError):
        extend_handlers(TEXT, ['f'], 'RecursionError', raw)


def test_retry_preview_and_stale_stage(tmp_path):
    file = tmp_path/'x.py'
    file.write_text(TEXT)
    base = sha256(file.read_bytes()).hexdigest()
    packet = dict(task={'id':'x'}, snapshot='v', revision='a')
    def repair(text, failures):
        assert failures == ('depth',)
        return extend_handlers(text, ['f'], 'RecursionError', '{"handlers":[3]}')
    report, text = propose(tmp_path, 'x.py', base, packet,
        lambda raw: [] if b'RecursionError' in raw else ['depth'],
        [('noop', lambda t, _: t), ('repair', repair)])
    assert report['attempts'][0]['failed'] == ['depth'] and report['approval'] is None
    assert file.read_text() == TEXT and 'RecursionError' in text
    file.write_text('# changed')
    with pytest.raises(ValueError):
        stage(tmp_path, 'x.py', base, text, report['attempts'][1]['sha256'])


def test_durable_single_execution(tmp_path):
    audit = dict(snapshot='v', dispatch_authorized=False, queue={'candidates':1}, qwen_review_profile={})
    queue = dict(snapshot_digest='v', candidates=[dict(id='x', blockers=[], source_revision_state='current')])
    packet = dict(ok=True, task=dict(id='x', summary='check', needs=[]), snapshot='v',
                  dispatch_authorized=False, blockers=[], unknown_dependencies=[], prerequisites=[])
    ran = []
    def job(p):
        ran.append(p)
        return dict(task='x', snapshot='v', status='review_required', dispatch_authorized=False, approval=None)
    def run():
        return tick(tmp_path, audit, queue, {'x':packet}, {'x':('v1', job)}, lambda _: {'x':1})
    assert run()['selected'] == 'x'
    assert run()['selected'] is None and ran == [packet]
    packet['snapshot'] = 'other'
    with pytest.raises(ValueError):
        run()
