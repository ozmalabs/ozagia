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


def schedule(state, binary, digest, snapshot, limits, jobs, completed, *, now_ms=None, serialized=False):
    from ozagia.core.renewal_review import _read, _unique
    from ozagia.core.schedule_review import verify, scopes, reconcile_usage
    if sha256(binary.read_bytes()).hexdigest()!=digest:
        raise ValueError('unreviewed scheduler')
    now = time.time_ns()//1_000_000 if now_ms is None else now_ms
    path = state/'stream-usage.json'
    usage = json.loads(_read(state,path.name),object_pairs_hook=_unique) if path.exists() else {}
    if serialized and jobs:
        if any(item['running'] for item in jobs):
            raise ValueError('serialized host has running allocations')
        reconcile_usage(state,limits,usage)
    policy = {k:dict(v,starts=usage.get(k,{}).get('starts',0),
                     next_ms=usage.get(k,{}).get('next_ms',0)) for k,v in limits.items()}
    request = dict(snapshot=snapshot,now_ms=now,limits=policy,jobs=jobs,completed=sorted(completed))
    result = json.loads(subprocess.check_output([binary],input=json.dumps(request).encode(),timeout=10),
                        object_pairs_hook=_unique)
    verify(request, result)
    by_id = {j['id']:j for j in jobs}
    for key in result['selected']:
        item = by_id[key]
        for scope in scopes(item):
            usage[scope] = dict(starts=usage.get(scope,{}).get('starts',0)+1,
                                next_ms=now+limits[scope]['interval_ms'])
    # Conservatively debit starts before handing control to a callback, including on interruption.
    if result['selected'] or not serialized:
        save(path,usage)
    event = dict(result,jobs=jobs,limits=policy,now_ms=now)
    save(state/'streams.json',event)
    with (state/'stream-events.jsonl').open('a') as log:
        log.write(json.dumps(dict(result,now_ms=now))+'\n')
        if result['selected']:
            log.flush()
            os.fsync(log.fileno())
    return result


def _plans(graph):
    plans = {}
    for member in graph['members']:
        for plan in member['plans']:
            key = member['id']+':'+plan['id']
            if key in plans or key == 'shared:join':
                raise ValueError('ambiguous plan identity')
            plans[key] = member, plan, sha256(key.encode()).hexdigest()+'.json'
    return plans


def _plan_starts(state, snapshot, plans):
    from ozagia.core.renewal_review import _unique
    starts = set()
    log = state/'stream-events.jsonl'
    if not log.exists():
        return starts
    if log.is_symlink() or log.stat().st_nlink != 1:
        raise ValueError('indirect plan history')
    with log.open('rb') as events:
        for line in events:
            if not line.endswith(b'\n'):
                raise ValueError('incomplete plan history')
            event = json.loads(line, object_pairs_hook=_unique)
            if event['snapshot'] != snapshot:
                continue
            ids = event['selected']
            if not isinstance(ids, list) or not all(isinstance(k, str) for k in ids):
                raise ValueError('invalid plan history')
            if not any(k in plans or k == 'shared:join' for k in ids):
                continue
            if (event['dispatch_authorized'] is not False or len(ids) > LIGHT_SLOTS
                    or len(set(ids)) != len(ids) or starts.intersection(ids)):
                raise ValueError('unbound plan selection')
            if 'shared:join' in ids:
                if ids != ['shared:join'] or starts != plans.keys():
                    raise ValueError('premature plan join')
            elif not set(ids) <= plans.keys() or len({plans[k][0]['id'] for k in ids}) != len(ids):
                raise ValueError('invalid plan batch')
            starts.update(ids)
    return starts


def _join(graph, rows):
    ordered = [rows[k] for k in sorted(rows)]
    needs = {k:v for row in ordered for k,v in row['needs'].items()}
    if (len(needs) != len(graph['tasks']) or sum(len(row['needs']) for row in ordered) != len(needs)
            or set(needs) != {t['id'] for t in graph['tasks']}):
        raise ValueError('missing or ambiguous graph task')
    return dict(snapshot=graph['snapshot_digest'],plans=sorted(rows),needs=needs,
                unknown={k:v for row in ordered for k,v in row['unknown'].items()},
                impacts=[e for row in ordered for e in row['impacts']],dispatch_authorized=False)


def _plan_history(state, graph, plans):
    from ozagia.core.renewal_review import _read, _unique
    from ozagia.core.work_generation import digest
    snapshot = graph['snapshot_digest']
    out = state/('plans-'+snapshot)
    starts = _plan_starts(state, snapshot, plans)
    expected = {plans[k][2] if k in plans else 'shared.json' for k in starts}
    if out.is_symlink() or {p.name for p in out.iterdir()} != expected:
        raise ValueError('reconcile plan selections and evidence before continuing')
    rows = {}
    for key in sorted(starts & plans.keys()):
        member, plan, name = plans[key]
        row = json.loads(_read(out, name), object_pairs_hook=_unique)
        if digest(row) != digest(dict(inspect_plan(member, plan, graph), snapshot=snapshot)):
            raise ValueError('changed plan evidence')
        rows[key] = row
    if 'shared:join' in starts:
        shared = json.loads(_read(out, 'shared.json'), object_pairs_hook=_unique)
        if digest(shared) != digest(_join(graph, rows)):
            raise ValueError('changed shared plan evidence')
    return starts, rows


def audit_plans(state, graph):
    from ozagia.core.work_generation import digest
    starts, rows = _plan_history(state, graph, _plans(graph))
    if 'shared:join' not in starts:
        raise ValueError('missing shared plan evidence')
    return digest([rows, _join(graph, rows)])


def project_checks(state, graph, schedule_batch):
    """Reconcile durable selections before scheduling a plan or joining the shared DAG."""
    snapshot = graph['snapshot_digest']
    out = state/('plans-'+snapshot)
    out.mkdir(exist_ok=True)
    plans = _plans(graph)
    starts, rows = _plan_history(state, graph, plans)
    if 'shared:join' in starts:
        return None
    jobs = [job(k, member['id'], 'plan', [], pools=['inventory'])
            for k, (member, _, _) in plans.items() if k not in starts]
    if not jobs:
        jobs.append(job('shared:join','ozagia','join',starts,pools=['inventory']))
    result = schedule_batch(jobs, set(starts))
    selected = result['selected']
    if (len(set(selected)) != len(selected) or not set(selected) <= {j['id'] for j in jobs}
            or _plan_starts(state, snapshot, plans) != starts.union(selected)):
        raise ValueError('plan selection was not durably journaled')
    if selected == ['shared:join']:
        save(out/'shared.json', _join(graph, rows))
        return result
    def check(key):
        member,plan,name = plans[key]
        save(out/name,dict(inspect_plan(member,plan,graph),snapshot=snapshot))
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
