from datetime import datetime, timedelta, timezone
import json
import pytest
from ozagia.core.renewal_checks import check_due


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
    assert json.loads(run(10).read_bytes())['status']=='interrupted' and calls==[1]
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
