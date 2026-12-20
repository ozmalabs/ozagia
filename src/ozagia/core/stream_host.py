"""Local resource accounting for trusted offline callbacks under the shared writer lock."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time

from ozagia.core.round_loop import save

LIGHT_SLOTS = 4


def inspect_plan(member, plan, graph):
    root = Path(member['root']).resolve()
    path = Path(plan['path']).resolve()
    if not path.is_relative_to(root) or sha256(path.read_bytes()).hexdigest()!=plan['digest']:
        raise ValueError('plan source changed')
    rows = {t['id']:t for t in graph['tasks'] if t['project']==member['id'] and t['plan']==plan['id']}
    if len(rows)!=plan['task_count']:
        raise ValueError('incomplete plan')
    edges = [e for e in graph['edges'] if e['from'] in rows]
    needs = {key:[] for key in rows}
    for edge in edges:
        if edge['kind']=='depends_on':
            needs[edge['from']].append(edge['to'])
    return dict(project=member['id'],plan=plan['id'],digest=plan['digest'],needs=needs,
                unknown={k:t['unknown_dependencies'] for k,t in rows.items() if t.get('unknown_dependencies')},
                impacts=[e for e in edges if e['kind']=='impacts'],approval=None,dispatch_authorized=False)


def job(identity, project, stream, needs, *, heavy=False, pools=()):
    return dict(id=identity,project=project,stream=stream,needs=sorted(set(needs)),running=False,
                pools=list(pools),demand={'slots':1,'heavy':1} if heavy else {'slots':1})


def schedule(state, binary, digest, snapshot, limits, jobs, completed, *, now_ms=None):
    if sha256(binary.read_bytes()).hexdigest()!=digest:
        raise ValueError('unreviewed scheduler')
    now = time.time_ns()//1_000_000 if now_ms is None else now_ms
    path = state/'stream-usage.json'
    usage = json.loads(path.read_bytes()) if path.exists() else {}
    policy = {k:dict(v,starts=usage.get(k,{}).get('starts',0),
                     next_ms=usage.get(k,{}).get('next_ms',0)) for k,v in limits.items()}
    request = dict(snapshot=snapshot,now_ms=now,limits=policy,jobs=jobs,completed=sorted(completed))
    result = json.loads(subprocess.check_output([binary],input=json.dumps(request).encode(),timeout=10))
    if result['snapshot']!=snapshot or result['dispatch_authorized'] is not False:
        raise ValueError('unbound schedule')
    by_id = {j['id']:j for j in jobs}
    for key in result['selected']:
        item = by_id[key]
        scopes = ['global','project/'+item['project'],'stream/'+item['project']+'/'+item['stream']]
        for scope in scopes+['pool/'+pool for pool in item['pools']]:
            usage[scope] = dict(starts=usage.get(scope,{}).get('starts',0)+1,
                                next_ms=now+limits[scope]['interval_ms'])
    # Conservatively debit starts before handing control to a callback, including on interruption.
    save(path,usage)
    event = dict(result,jobs=jobs,limits=policy,now_ms=now)
    save(state/'streams.json',event)
    with (state/'stream-events.jsonl').open('a') as log:
        log.write(json.dumps(dict(result,now_ms=now))+'\n')
        if result['selected']:
            log.flush()
            os.fsync(log.fileno())
    return result


def project_checks(state, graph, schedule_batch):
    """Independent read-only plan checks, then join their evidence for the shared DAG."""
    snapshot = graph['snapshot_digest']
    out = state/('plans-'+snapshot)
    out.mkdir(exist_ok=True)
    jobs, callbacks, completed = [], {}, set()
    for member in graph['members']:
        for plan in member['plans']:
            key = member['id']+':'+plan['id']
            path = out/(sha256(key.encode()).hexdigest()+'.json')
            if path.exists():
                saved = json.loads(path.read_bytes())
                if (saved['digest']!=plan['digest'] or saved['project']!=member['id']
                        or saved['plan']!=plan['id'] or saved['snapshot']!=snapshot):
                    raise ValueError('unbound plan history')
                completed.add(key)
                continue
            jobs.append(job(key,member['id'],'plan',[],pools=['inventory']))
            callbacks[key] = (member,plan,path)
    if not jobs:
        target = out/'shared.json'
        if target.exists():
            return None
        jobs.append(job('shared:join','ozagia','join',completed,pools=['inventory']))
        result = schedule_batch(jobs,completed)
        if result['selected']:
            rows = [json.loads((out/(sha256(key.encode()).hexdigest()+'.json')).read_bytes()) for key in sorted(completed)]
            needs = {k:v for row in rows for k,v in row['needs'].items()}
            if len(needs)!=len(graph['tasks']):
                raise ValueError('missing or ambiguous graph task')
            save(target,dict(snapshot=snapshot,plans=sorted(completed),needs=needs,
                unknown={k:v for row in rows for k,v in row['unknown'].items()},
                impacts=[e for row in rows for e in row['impacts']],dispatch_authorized=False))
        return result
    result = schedule_batch(jobs,completed)
    def check(key):
        member,plan,path = callbacks[key]
        save(path,dict(inspect_plan(member,plan,graph),snapshot=snapshot))
    with ThreadPoolExecutor(max_workers=LIGHT_SLOTS) as pool:
        list(pool.map(check,result['selected']))
    return result


def task_jobs(graph, queue, pending, *, cross_edges=()):
    """Lift explicit dependencies into shared scheduling. Impact links are advisory."""
    if graph['snapshot_digest']!=queue['snapshot_digest']:
        raise ValueError('queue changed')
    candidates = {row['id']:row for row in queue['candidates']}
    done = {row['id'] for row in queue['verified_done']}
    required = {key:set() for key in pending}
    for edge in graph['edges']:
        if edge['kind']=='depends_on' and edge['from'] in required:
            if edge.get('state','resolved') not in ('resolved','declared',''):
                raise ValueError('unresolved prerequisite')
            required[edge['from']].add(edge['to'])
    for source,target in cross_edges:
        if source in required:
            required[source].add(target)
    jobs = []
    for key in pending:
        row = candidates[key]
        if row['blockers'] or row['source_revision_state']!='current' or key in done:
            raise ValueError('ineligible candidate')
        jobs.append(job(key,row['project'],'suite',required[key],heavy=True,pools=['offline']))
    return jobs,done


def resource_limits(projects, *, weights=None, intervals=None):
    """Four concurrent slots with a separate ceiling of one heavy job."""
    weights = weights or {}
    intervals = intervals or {}
    def limit(key, slots, heavy):
        return dict(capacity=dict(slots=slots,heavy=heavy),weight=weights.get(key,1),
                    interval_ms=intervals.get(key,0))
    limits = {k:limit(k,n,h) for k,n,h in [('global',LIGHT_SLOTS,1),('pool/inventory',LIGHT_SLOTS,0),
              ('pool/offline',1,1),('pool/sdk',1,1)]}
    for project in projects:
        key = 'project/'+project
        limits[key] = limit(key,1,1)
        for stream in ('plan','join','suite','coverage','review'):
            key = f'stream/{project}/{stream}'
            limits[key] = limit(key,1,int(stream in ('suite','coverage')))
    if (set(weights)|set(intervals))-limits.keys():
        raise ValueError('unknown scope')
    return limits
