"""Read-only B1 comparison of the pinned UI plan with its supervised delivery."""
from collections import Counter
from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path

from ozagia.core import plan_delivery as plan
from ozagia.core.connected_fixture import HANDOVER
from ozagia.core.work_generation import digest

KIND = 'ui-plan-depth-v1'
PREFIX = plan.PLAN + ':'
GATE = PREFIX + 'G2'


def ancestry(ids, edges):
    deps = {key: set() for key in ids}
    for task, parent in edges:
        if task not in deps or parent not in deps or parent in deps[task]:
            raise ValueError('ambiguous UI dependency')
        deps[task].add(parent)
    depth, ancestors = {}, {}
    for task in TopologicalSorter(deps).static_order():
        depth[task] = 1 + max((depth[p] for p in deps[task]), default=0)
        ancestors[task] = set().union(*(ancestors[p] | {p} for p in deps[task]))
    return depth, ancestors


def compare(graph, imported, delivered, rows):
    tasks = [t for t in graph['tasks'] if t['id'].startswith(PREFIX)]
    ids = {t['id'] for t in tasks}
    before = plan.edges(tasks)
    after = plan.edges(rows)
    added = [tuple(edge) for edge in imported['added_edges']]
    unresolved = Counter((r['task'], r['token']) for r in graph['unresolved_dependencies'] if r['task'] in ids)
    removed = Counter(map(tuple, imported['removed_ranges']))
    remaining = Counter((t['id'], name) for t in rows for name in t['needs'] if PREFIX + name not in ids)
    if (imported['verified'] is not True or imported['applied'] is not False or delivered['verified'] is not True
            or delivered['commit'] != plan.COMMIT or delivered['acceptance'] is not None
            or delivered['approval'] is not None or delivered['dispatch_authorized'] is not False
            or delivered['live_handover'] is not False or ids != {t['id'] for t in rows}
            or len(ids) != imported['tasks'] or len(ids) != delivered['tasks'] or GATE not in ids
            or len(after) != delivered['edges'] or len(added) != delivered['added']
            or not before <= after or len(set(added)) != len(added) or set(added) != after - before
            or unresolved != remaining + removed):
        raise ValueError('unbound UI plan delta')
    old, prior = ancestry(ids, before)
    new, current = ancestry(ids, after)
    changes = {k: dict(before=old[k], after=new[k], new_ancestors=sorted(current[k] - prior[k]))
               for k in sorted(ids) if prior[k] != current[k] or old[k] != new[k]}
    return dict(plan=plan.PLAN, commit=plan.COMMIT, tasks=len(ids), edges=[len(before), len(after)],
                depth=[max(old.values()), max(new.values())], changes=changes,
                ancestor_pairs=[sum(map(len, prior.values())), sum(map(len, current.values()))],
                unresolved=[unresolved.total(), remaining.total()], gate=GATE,
                gate_before=sorted(prior[GATE]), gate_after=sorted(current[GATE]),
                scope='supervised UI plan comparison only', applied=False, approval=None,
                acceptance=None, dispatch_authorized=False, live_handover=False)


def build(graph, imported, delivered):
    member, = [m for m in graph['members'] if m['id'] == 'ozagia']
    raw = plan.original(Path(member['root']), 'show', plan.COMMIT + ':' + plan.DOC)
    rows, rejected = plan.parse(raw.decode())
    if rejected or sha256(raw).hexdigest() != delivered['content']:
        raise ValueError('changed UI delivery')
    return compare(graph, imported, delivered, rows)


def scope(graph):
    return [digest(graph), plan.COMMIT, digest(Path(__file__).read_text())]


def link(key, result):
    return dict(record=key, sha256=digest(result), affected=len(result['changes']),
                **{k: v for k, v in result.items() if k != 'changes'})


def register(work, graph, stages, reimport):
    stages.pop('plan_depth', None)
    delivery = stages.get('plan_delivery', {}).get('record')
    if work.snapshot not in HANDOVER or reimport not in work.results or delivery not in work.results:
        return
    key = work.add('ozagia-bootstrap', KIND, scope(graph),
                   lambda: build(graph, work.results[reimport], work.results[delivery]), parents=[reimport, delivery])
    if key in work.results:
        stages['plan_depth'] = link(key, work.results[key])


def audit(graph, stages, queue, read):
    from ozagia.core.path_review import TASK
    ref = queue['external_reviews']['gates'][TASK]['evidence']['reimport']
    delivery = queue['plan_delivery']['record']
    imported = read(ref['record'], 'bootstrap-reimport')
    delivered = read(delivery, plan.KIND)
    key = queue['plan_depth']['record']
    row = read(key, KIND)
    expected = build(graph, imported['result'], delivered['result'])
    if (ref['sha256'] != imported['digest'] or row['scope']['project'] != 'ozagia-bootstrap'
            or row['scope']['inputs'] != digest(scope(graph))
            or row['scope']['parents'] != {ref['record']: imported['digest'], delivery: delivered['digest']}
            or row['digest'] != digest(expected)
            or any(digest(doc.get('plan_depth')) != digest(link(key, expected)) for doc in (stages, queue))):
        raise ValueError('changed UI depth evidence')
