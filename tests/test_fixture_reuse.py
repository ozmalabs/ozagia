import json

from ozagia.core import fixture_review as fixtures
from ozagia.core.round_loop import tick


def test_refresh_only_reuses_bound_independent_evidence(tmp_path, monkeypatch):
    calls = []
    def execute(*args):
        calls.append(1)
        return dict(count=3, errors=[], failures=0)
    monkeypatch.setattr(fixtures, 'sandbox', execute)
    clock = [100]
    monkeypatch.setattr(fixtures.time, 'time', lambda: clock[0])
    fixture = 'conformance/golden/example.json'
    test = 'conformance/test_sample.py'
    files = {test:b'test',fixture:b'{}'}
    runner = dict(job='v2', runtime='one')
    def run(snapshot):
        packet = dict(ok=True,task=dict(id='t',summary=f'`{fixture}`',needs=[]),revision='a',
                      snapshot=snapshot,dispatch_authorized=False,blockers=[],unknown_dependencies=[],prerequisites=[])
        queue = dict(snapshot_digest=snapshot,candidates=[dict(id='t',blockers=[],source_revision_state='current')])
        audit = dict(snapshot=snapshot,dispatch_authorized=False,queue={'candidates':1},qwen_review_profile={})
        jobs = {'t':('v2',lambda p:fixtures.fixture_review(p,files,test,fixture,tmp_path,runner=runner))}
        row = tick(tmp_path,audit,queue,{'t':packet},jobs,lambda _: {'t':1})['candidates']['t']
        return json.loads((tmp_path/row['record']).read_bytes())
    assert run('a')['status']=='suite_passed'
    clock[0] += 200
    reused = run('b')['evidence']
    assert reused['status']=='suite_reused' and not reused['executed'] and reused['observed_at']==100
    assert run('c')['evidence']['source_snapshot']=='a' and len(calls)==1
    clock[0] = 86500
    assert run('d')['status']=='suite_passed'
    files[fixture] = b'[]'
    assert run('e')['status']=='suite_passed'
    runner['runtime']='two'
    assert run('f')['status']=='suite_passed' and len(calls)==4
    cache = tmp_path/('fixture-'+run('f')['evidence']['scope_digest']+'.json')
    cache.write_bytes(cache.read_bytes()+b' ')
    assert run('g')['status']=='blocked'
