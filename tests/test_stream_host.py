from hashlib import sha256
import json
from threading import Barrier

import pytest

from ozagia.core.stream_host import project_checks, task_jobs, resource_limits


def test_host_policy_cannot_silently_ignore_a_limit():
    limits = resource_limits(['a','b'],weights={'project/b':2},intervals={'stream/a/plan':30})
    assert limits['global']['capacity']=={'slots':4,'heavy':1}
    assert limits['pool/inventory']['capacity']=={'slots':4,'heavy':0}
    assert limits['pool/offline']['capacity']=={'slots':1,'heavy':1}
    assert limits['stream/a/plan']['interval_ms']==30 and limits['project/b']['weight']==2
    with pytest.raises(ValueError):
        resource_limits(['a'],intervals={'stream/b/plan':30})


def test_shared_dependency_is_not_an_impact():
    queue = dict(snapshot_digest='s',verified_done=[dict(id='b:p:1')],candidates=[
        dict(id='a:p:2',project='a',blockers=[],source_revision_state='current')])
    graph = dict(snapshot_digest='s',edges=[{'kind':'impacts','from':'a:p:2','to':'c:p:3'},
                                         {'kind':'depends_on','from':'a:p:2','to':'a:p:1'}])
    jobs,done = task_jobs(graph,queue,['a:p:2'],cross_edges=[('a:p:2','b:p:1')])
    assert jobs[0]['needs']==['a:p:1','b:p:1'] and done=={'b:p:1'}
    graph['snapshot_digest']='stale'
    with pytest.raises(ValueError):
        task_jobs(graph,queue,['a:p:2'])


def test_plan_fanout_and_join(tmp_path, monkeypatch):
    from ozagia.core import stream_host
    inspect = stream_host.inspect_plan
    barrier = Barrier(4, timeout=5)
    def concurrent_check(*args):
        barrier.wait()
        return inspect(*args)
    monkeypatch.setattr(stream_host, 'inspect_plan', concurrent_check)
    graph = dict(snapshot_digest='s',members=[],tasks=[],edges=[])
    for name in ['a','b','c','d']:
        path = tmp_path/name
        path.write_text(name)
        graph['members'].append(dict(id=name,root=str(tmp_path),plans=[dict(id='p',path=str(path),
            digest=sha256(path.read_bytes()).hexdigest(),task_count=1)]))
        graph['tasks'].append(dict(id=name+':p:t',project=name,plan='p'))
    def allocate(jobs,completed):
        event = dict(snapshot='s',dispatch_authorized=False,
                     selected=[j['id'] for j in jobs if set(j['needs'])<=completed])
        with (tmp_path/'stream-events.jsonl').open('a') as log:
            log.write(json.dumps(event)+'\n')
        return event
    assert project_checks(tmp_path,graph,allocate)['selected']==['a:p','b:p','c:p','d:p']
    monkeypatch.setattr(stream_host, 'inspect_plan', inspect)
    assert project_checks(tmp_path,graph,allocate)['selected']==['shared:join']
    assert project_checks(tmp_path,graph,allocate) is None
    assert len(json.loads((tmp_path/'plans-s/shared.json').read_bytes())['needs'])==4


@pytest.mark.parametrize('fault', ['missing','lost_join','source','edge','unknown','impact','grant',
                                   'duplicate','order','unselected','indirect','extra','no_log','torn'])
def test_plan_reconciliation(tmp_path, fault):
    from ozagia.core.stream_host import audit_plans

    source = tmp_path/'plan.md'
    source.write_text('plan')
    plan = dict(id='p',path=str(source),digest=sha256(source.read_bytes()).hexdigest(),task_count=1)
    graph = dict(snapshot_digest='s',members=[dict(id='a',root=str(tmp_path),plans=[plan])],
                 tasks=[dict(id='a:p:t',project='a',plan='p',unknown_dependencies=['review'])],
                 edges=[{'from':'a:p:t','kind':kind,'to':'b:q:t'} for kind in ('depends_on','impacts')])
    log = tmp_path/'stream-events.jsonl'
    def select(jobs, completed):
        event = dict(snapshot='s',dispatch_authorized=False,selected=[j['id'] for j in jobs])
        if fault != 'no_log':
            with log.open('a') as f:
                f.write(json.dumps(event)+'\n')
        return event
    folder = tmp_path/'plans-s'
    if fault == 'no_log':
        with pytest.raises(ValueError, match='journaled'):
            project_checks(tmp_path, graph, select)
        assert not list(folder.iterdir())
        return
    for _ in range(2):
        project_checks(tmp_path, graph, select)
    assert audit_plans(tmp_path, graph)
    def refuse(*args):
        pytest.fail('replayed plan selection')
    assert project_checks(tmp_path, graph, refuse) is None
    row = folder/(sha256(b'a:p').hexdigest()+'.json')
    join = folder/'shared.json'
    events = log.read_text().splitlines(True)
    if fault == 'missing':
        row.unlink()
    elif fault == 'lost_join':
        join.unlink()
    elif fault == 'source':
        source.write_text('changed')
    elif fault == 'duplicate':
        log.write_text(events[0]+''.join(events))
    elif fault == 'order':
        log.write_text(''.join(reversed(events)))
    elif fault == 'unselected':
        log.write_text(events[0])
    elif fault == 'indirect':
        (tmp_path/'alias').hardlink_to(row)
    elif fault == 'extra':
        (folder/'other.json').write_text('{}')
    elif fault == 'torn':
        log.write_text(''.join(events).rstrip())
    else:
        path = row if fault in ('edge','grant') else join
        doc = json.loads(path.read_bytes())
        if fault == 'edge':
            doc['needs']['a:p:t'] = []
        elif fault == 'grant':
            doc['dispatch_authorized'] = 0
        elif fault == 'unknown':
            doc['unknown'] = {}
        else:
            doc['impacts'] = []
        path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        audit_plans(tmp_path, graph)
    with pytest.raises(ValueError):
        project_checks(tmp_path, graph, refuse)
