"""Project explicit portfolio inputs into a private, non-authoritative OzmaDelta ledger."""
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import intent_review
from ozagia.core.connected_fixture import TRACKING_SNAPSHOTS, V77, V78 as V78, V79 as V79, V80
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _unique
from ozagia.core.work_generation import digest

REV = 'b8502b415cd5081ec548b8209c84f60227849dab'
ARCHIVE = '857ef05f83d02bf3a93951fa1373cdc96d6d7537bd07bc508d743d66939ed605'
KIND = 'ozmadelta-project-v1'
WORKER = Path(__file__).with_name('delta_portfolio_worker.py')
LIMITS = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def require(ok):
    if not ok:
        raise ValueError('unbound OzmaDelta project')


def inputs(graph, proposal=None):
    require(graph['ok'] is True and not graph['cycles'] and not graph['rejected_rows']
            and not graph['rejected_links'] and not graph['counts']['ambiguous_task_ids'])
    members = {m['id']: m['revision'] for m in graph['members']}
    tasks = {}
    for row in graph['tasks']:
        key = row['id']
        require(key not in tasks and key.startswith(row['project'] + ':'))
        tasks[key] = dict(outcome=row['summary'], revision=members[row['project']], source=row['source'],
                          line=row['line'], requirement=digest(row), blockers=row['blockers'],
                          unresolved=row.get('unknown_dependencies', []), readiness=row['readiness'],
                          capability='design-only' if row['project'] == 'ozmastudio' else 'inspect')
    edges = sorted([e['from'], e['to']] for e in graph['edges'] if e['kind'] == 'depends_on')
    require(tasks and len(edges) == len(set(map(tuple, edges))) and all(
        child in tasks and parent in tasks and child != parent for child, parent in edges))
    amendment = None
    if proposal is not None:
        key = intent_review.TASK
        targets = [intent_review.PREFIX + x for x in ('I3', 'I4', 'I5')]
        require(proposal['task'] == key and proposal['product'] == intent_review.PRODUCT
                and proposal['targets'] == targets and proposal['status'] == 'review_required'
                and all(proposal[k] is v for k, v in LIMITS.items()) and key in tasks
                and 'I3–I5' in tasks[key]['unresolved'] and all(t in tasks for t in targets))
        amendment = dict(node=key, parents=targets, product=proposal['product'])
    return dict(snapshot=graph['snapshot_digest'], tasks=tasks, edges=edges, amendment=amendment)


def verify(data, report):
    tasks = data['tasks']
    require(report['snapshot'] == data['snapshot'] and report['sdk'] == REV
            and all(report[k] is v for k, v in LIMITS.items()) and not report['results']
            and report['requests'].keys() == tasks.keys() and report['contracts'].keys() == tasks.keys()
            and len(set(report['requests'].values())) == len(tasks)
            and report['relations'] == len(data['edges']))
    parents = {k: set() for k in tasks}
    for child, parent in data['edges']:
        parents[child].add(parent)
    schedule = report['schedule']
    seen = {}
    for key in schedule['order']:
        require(key not in seen and parents[key] <= seen.keys())
        start = max((seen[p] for p in parents[key]), default=0)
        seen[key] = start + 1
        require(schedule['dates'][key] == dict(start=start, end=start + 1))
    require(seen.keys() == tasks.keys() and schedule['duration'] == max(seen.values()))
    roots = sorted(k for k in tasks if not parents[k])
    require(sorted(schedule['ready']) == roots and sorted(schedule['blocked']) == sorted(set(tasks) - set(roots))
            and report['board']['columns'] == dict(ready=schedule['ready'], blocked=schedule['blocked'], satisfied=[])
            and report['holds'] == {k: t['blockers'] for k, t in tasks.items() if t['blockers']})
    change = report['proposal']
    if data['amendment'] is None:
        require(change is None)
    else:
        amendment = data['amendment']
        affected = {amendment['node']}
        for key in schedule['order']:
            if parents[key] & affected:
                affected.add(key)
        require(change['base'] == report['baseline'] and change['status'] == 'open' and change['votes'] == []
                and change['product'] == amendment['product'] and change['diff']
                and set(change['impact']['reconsider']) == affected
                and set(change['impact']['reverify']) == set(tasks) - affected)
    return report


def project(repo, graph, *, proposal=None, scratch=None):
    data = inputs(graph, proposal)
    archive = original(repo, 'archive', REV, '--', 'python/ozma_sdk')
    require(sha256(archive).hexdigest() == ARCHIVE)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            require(all(m.isfile() or m.isdir() for m in tar))
            tar.extractall(root, filter='data')
        cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
               '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--dev', '/dev',
               '--proc', '/proc', '--tmpfs', '/tmp', '--clearenv', '--chdir', '/tmp',
               '--ro-bind', root / 'python', '/sdk', '--ro-bind', WORKER, '/project.py',
               '/usr/bin/python3', '-IB', '/project.py']
        raw = subprocess.check_output(cmd, input=json.dumps(data, sort_keys=True, allow_nan=False).encode(), timeout=90)
    return verify(data, dict(json.loads(raw, object_pairs_hook=_unique), sdk=REV, **LIMITS))


def scope(data):
    return [REV, ARCHIVE, digest(data), digest(WORKER.read_text()), digest(Path(__file__).read_text())]


def summary(key, result):
    return dict(record=key, sha256=digest(result), sdk=REV, baseline=result['baseline'],
                requests=len(result['requests']), relations=result['relations'], holds=len(result['holds']),
                structural_depth=result['schedule']['duration'], amendment=result['proposal']['point'],
                reconsider=result['proposal']['impact']['reconsider'], scope=result['scope'], **LIMITS)


def register(work, graph, stages, member):
    if work.snapshot not in TRACKING_SNAPSHOTS | {V77} or 'intent_review' not in stages:
        return
    proposal = stages['intent_review']
    parent = proposal['verification']
    if parent not in work.results:
        return
    data = inputs(graph, proposal)
    key = work.add('ozagia', KIND, scope(data),
                   lambda: project(Path(member['root']), graph, proposal=proposal, scratch=work.state),
                   parents=[parent], heavy=True)
    if key in work.results:
        stages['delta_project'] = summary(key, verify(data, work.results[key]))


def audit_key(binding, recorded, data):
    if binding['snapshot'] == V80 and recorded == '3a4df2e4431535b23814d8306685c756d2aa65a1d1bc45865eb952e3fdcfa94b':
        prior = scope(data)
        prior[-1] = 'c4c05958e01a5345e5ee0dc0cb41a0dd52e908ff298d4722168c6a6287eec6c7'
        return digest(dict(binding, inputs=digest(prior)))
    return digest(binding)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] not in TRACKING_SNAPSHOTS | {V77}:
        require('delta_project' not in queue and 'delta_project' not in stages)
        return
    proposal = queue['intent_review']
    parent = proposal['verification']
    proof = read(parent, intent_review.CHECK)
    require(digest(proof['result']) == proof['digest'] and digest(proposal) == digest(dict(
        proof['result'], verification=parent, proposal=proposal['proposal'])))
    data = inputs(graph, proposal)
    binding = dict(project='ozagia', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(scope(data)),
                   parents={parent: proof['digest']})
    key = audit_key(binding, stages.get('delta_project', {}).get('record'), data)
    row = read(key, KIND)
    require(digest(row['scope']) == key and row['digest'] == digest(row['result'])
            and digest(summary(key, verify(data, row['result']))) == digest(stages['delta_project'])
            == digest(queue['delta_project']))
