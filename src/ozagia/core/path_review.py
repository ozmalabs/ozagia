"""B1: describe structural path ties and uncertainty without changing eligibility."""
from graphlib import TopologicalSorter
from pathlib import Path

from ozagia.core.connected_fixture import HANDOVER, V76 as V76
from ozagia.core.work_generation import digest

KIND = 'portfolio-path-review-v1'
TASK = 'ozagia-bootstrap:ozma-bootstrap-01:B1'


def distances(order, parents):
    depth, ways = {}, {}
    for task in order:
        longest = max((depth[p] for p in parents[task]), default=0)
        depth[task] = longest + 1
        ways[task] = sum(ways[p] for p in parents[task] if depth[p] == longest) or 1
    return depth, ways


def build(graph, parity):
    if parity['verified'] is not True or parity['graph'] != digest(graph):
        raise ValueError('unverified portfolio path input')
    tasks = {row['id']: row for row in graph['tasks']}
    if not tasks or len(tasks) != len(graph['tasks']):
        raise ValueError('ambiguous path inventory')
    parents = {k: set() for k in tasks}
    children = {k: set() for k in tasks}
    advisory = []
    for edge in graph['edges']:
        if edge['kind'] == 'impacts':
            advisory.append(edge)
            continue
        node, parent = edge['from'], edge['to']
        if edge['kind'] != 'depends_on' or node not in tasks or parent not in tasks:
            raise ValueError('unknown portfolio dependency')
        parents[node].add(parent)
        children[parent].add(node)
    order = list(TopologicalSorter(parents).static_order())
    depth, prefixes = distances(order, parents)
    tail, suffixes = distances(reversed(order), children)
    length = max(depth.values())
    total = sum(prefixes[k] for k in tasks if depth[k] == length)
    through = {k: prefixes[k] * suffixes[k] for k in sorted(tasks) if depth[k] + tail[k] - 1 == length}
    direct = {row['task'] for row in graph['unresolved_dependencies']}
    if not direct <= tasks.keys():
        raise ValueError('unknown unresolved dependency source')
    affected = direct.copy()
    for node in order:
        if parents[node] & affected:
            affected.add(node)
    path = graph['critical_path']
    witness = path['tasks']
    if (len(witness) != length or path['length'] != length or not set(witness) <= through.keys()
            or any(a not in parents[b] for a, b in zip(witness, witness[1:]))
            or (direct and path['state'] != 'partial')):
        raise ValueError('unsupported portfolio path witness')
    return dict(task=TASK, graph=parity['graph'], state=path['state'], witness=witness, length=length,
                paths=total, through=through, shared=[k for k, n in through.items() if n == total],
                directly_unresolved=sorted(direct), downstream_only=sorted(affected - direct),
                affected_on_longest=sorted(affected.intersection(through)), advisory=advisory,
                scope='declared dependency depth only; duration unknown', acceptance=None, approval=None,
                dispatch_authorized=False, live_handover=False)


def scope(graph):
    return [digest(graph), digest(Path(__file__).read_text())]


def link(key, result):
    return dict(record=key, sha256=digest(result), **{k: result[k] for k in (
        'task', 'state', 'length', 'paths', 'shared', 'affected_on_longest', 'scope', 'acceptance',
        'approval', 'dispatch_authorized', 'live_handover')}, direct=len(result['directly_unresolved']),
        downstream_only=len(result['downstream_only']), on_longest=len(result['through']))


def register(work, graph, stages, parity):
    stages.pop('path_review', None)
    if work.snapshot not in HANDOVER or parity not in work.results:
        return
    key = work.add('ozagia-bootstrap', KIND, scope(graph), lambda: build(graph, work.results[parity]),
                   parents=[parity])
    if key in work.results:
        stages['path_review'] = link(key, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] not in HANDOVER:
        return
    ref = queue['external_reviews']['gates'][TASK]['evidence']['parity']
    parity = read(ref['record'], 'bootstrap-parity')
    expected = build(graph, parity['result'])
    key = queue['path_review']['record']
    row = read(key, KIND)
    if (ref['sha256'] != parity['digest'] or row['scope']['project'] != 'ozagia-bootstrap'
            or row['scope']['inputs'] != digest(scope(graph))
            or row['scope']['parents'] != {ref['record']: parity['digest']}
            or row['digest'] != digest(expected)
            or any(digest(doc.get('path_review')) != digest(link(key, expected)) for doc in (stages, queue))):
        raise ValueError('unbound portfolio path review')
