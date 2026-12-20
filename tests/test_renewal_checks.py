from datetime import datetime, timedelta, timezone
import json
import pytest
from ozagia.core.renewal_checks import check_batches, check_due


def test_missing_due_record_refuses_second_invocation(tmp_path):
    now=datetime.now(timezone.utc)
    batch=dict(phase='due',revision='r',tasks=['t'],expires_at=(now+timedelta(hours=1)).isoformat())
    plan=dict(snapshot='s',approval=None,dispatch_authorized=False,lead_seconds=7200,batches=[batch])
    calls=[]
    def run():
        return check_due(tmp_path,plan,'s','r',['t'],'v',lambda:calls.append(1) or {'t':'a'*64},clock=lambda:now)
    path=run()
    assert path.with_suffix('.started').exists()
    path.unlink()
    with pytest.raises(ValueError,match='unreconciled'):
        run()
    assert calls==[1]


@pytest.mark.parametrize('status',['blocked','interrupted','outside_window','review_required'])
def test_due_review_visible_without_worklist(tmp_path,status):
    from ozagia.core.completion_checkpoint import escalations
    path=tmp_path/'renewal.json'
    plan=dict(snapshot='s',approval=None,dispatch_authorized=False,batches=[dict(tasks=['a'],phase='due'),dict(tasks=['b'],phase='upcoming')],
        sdk_verification=dict(tasks=['a'],status=status),studio_verification=dict(tasks=['b'],status='upcoming'))
    path.write_text(json.dumps(plan))
    assert escalations(tmp_path,'s')=={'renewal:sdk':status}
    assert not escalations(tmp_path,'other')
    del plan['sdk_verification']
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError,match='missing due'):
        escalations(tmp_path,'s')


def test_preflight_all_bindings_and_isolate_simultaneous_results(tmp_path):
    now = datetime.now(timezone.utc)
    plan = dict(snapshot='s',approval=None,dispatch_authorized=False,lead_seconds=7200,
                batches=[dict(phase='due',revision=k,tasks=[k],expires_at=(now+timedelta(hours=1)).isoformat())
                         for k in ('a','b')])
    calls = []
    def good():
        calls.append('a')
        return {'a':'1'*64}
    def bad():
        calls.append('b')
        raise ValueError('failed')
    adapters = {'a':('a',['a'],'v',good),'b':('wrong',['b'],'v',bad)}
    with pytest.raises(ValueError):
        check_batches(tmp_path,plan,'s',adapters)
    assert not calls
    adapters['b'] = ('b',['b'],'v',bad)
    for _ in range(2):
        report = check_batches(tmp_path,plan,'s',adapters)
        assert report['a']['status']=='review_required' and report['b']['status']=='blocked'
    assert calls==['a','b']


def test_exact_due_window_and_restart(tmp_path):
    expiry = datetime.now(timezone.utc)
    batch = dict(phase='due',revision='a',tasks=['a','b'],expires_at=expiry.isoformat())
    plan = dict(snapshot='s',dispatch_authorized=False,approval=None,lead_seconds=7200,batches=[batch])
    calls = []
    def verify():
        calls.append(1)
        return {'a':'0'*64,'b':'1'*64}
    def run(seconds):
        return check_due(tmp_path,plan,'s','a',['a','b'],'v',verify,clock=lambda:expiry-timedelta(seconds=seconds))
    assert run(7201) is None and run(0) is None and not calls
    path = run(7200)
    assert run(60)==path and calls==[1]
    record = json.loads(path.read_bytes())
    assert record['status']=='review_required' and record['approval'] is None
    path.write_text(json.dumps(dict(record,status='running')))
    with pytest.raises(ValueError,match='changed renewal completion'):
        run(10)
    assert calls==[1]
    batch['tasks']=['a']
    with pytest.raises(ValueError):
        run(10)


def test_no_credit_for_partial_or_late_checks(tmp_path):
    expiry = datetime.now(timezone.utc)
    plan = dict(snapshot='s',dispatch_authorized=False,approval=None,lead_seconds=7200,
                batches=[dict(phase='due',revision='a',tasks=['x'],expires_at=expiry.isoformat())])
    for version, evidence, delay in [('a',{},1),('b',{'x':'a'*64},0)]:
        times = iter([expiry-timedelta(seconds=10),expiry-timedelta(seconds=delay)])
        path = check_due(tmp_path,plan,'s','a',['x'],version,lambda:evidence,clock=lambda:next(times))
        assert json.loads(path.read_bytes())['status']=='blocked'


@pytest.mark.parametrize('fault', ['start', 'finish', 'changed', 'crash', 'interrupted'])
def test_renewal_completion_never_recreates_a_reservation(tmp_path, monkeypatch, fault):
    from ozagia.core import renewal_checks as module

    now = datetime.now(timezone.utc)
    batch = dict(phase='due', revision='r', tasks=['t'], expires_at=(now+timedelta(hours=1)).isoformat())
    plan = dict(snapshot='s', approval=None, dispatch_authorized=False, lead_seconds=7200, batches=[batch])
    calls = []

    def verify():
        calls.append(1)
        if fault == 'interrupted':
            raise SystemExit(2)
        return {'t': 'f'*64}

    def run():
        return check_due(tmp_path, plan, 's', 'r', ['t'], 'v', verify, clock=lambda:now)

    save = module.save
    def crash(path, row):
        if row['status'] == 'review_required':
            raise SystemExit(3)
        save(path, row)

    if fault in ('crash', 'interrupted'):
        with monkeypatch.context() as patch:
            patch.setattr(module, 'save', crash)
            with pytest.raises(SystemExit):
                run()
        path = run()
        expected = 'review_required' if fault == 'crash' else 'interrupted'
        assert json.loads(path.read_bytes())['status'] == expected
        assert run() == path
    else:
        path = run()
        if fault == 'changed':
            data = json.loads(path.read_bytes())
            data['finished_at'] = (now+timedelta(minutes=1)).isoformat()
            path.write_text(json.dumps(data))
        else:
            path.with_suffix('.started' if fault == 'start' else '.finished').unlink()
        before = {p:p.read_bytes() for p in tmp_path.iterdir()}
        with pytest.raises(ValueError):
            run()
        assert before == {p:p.read_bytes() for p in tmp_path.iterdir()}
    assert calls == [1]
