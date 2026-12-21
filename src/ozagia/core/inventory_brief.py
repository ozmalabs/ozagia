"""Prepare a local B0 evidence packet without making any ownership decision."""
from ozagia.core.work_generation import digest

TASK = 'ozagia-bootstrap:ozma-bootstrap-01:B0'
KIND = 'inventory-brief-v1'
LABELS = ('inventory', 'parity', 'portfolio', 'writers')


def review_subject(brief, link, packet, check, pins):
    """Group identical inventory content; keep all run-specific evidence mandatory."""
    if (brief['task'] != TASK or brief['packet'] != packet or digest(brief) != link['sha256']
            or set(brief['evidence']) != set(LABELS) or brief['owner'] is not None
            or brief['approval'] is not None or brief['acceptance'] is not None
            or brief['dispatch_authorized'] is not False or brief['live_handover'] is not False
            or brief['inventory']['writer_evidence']['project_journal']['authority'] is not None):
        raise ValueError('unbound B0 review subject')
    content = {k: v for k, v in brief.items() if k not in ('packet', 'evidence')}
    evidence = dict(brief=link, packet=packet, packet_check=check, pins=pins, observations=brief['evidence'])
    return dict(task=TASK, subject=digest(content), run=digest(evidence), evidence=evidence,
                snapshot=brief['snapshot'], revision=brief['inventory']['revision'],
                boundaries=sorted(brief['inventory']['writer_evidence']['boundaries']),
                review_required=['designate accountable writer', 'independently review this inventory and run'],
                scope='inventory comparison only; no decision carries across runs',
                owner=None, acceptance=None, approval=None, dispatch_authorized=False, live_handover=False)


def build(graph, packet, gate, results):
    refs = gate['evidence']
    if (set(refs) != set(LABELS) or gate['owner'] != 'unknown' or gate['acceptance'] is not None
            or len({ref['record'] for ref in refs.values()}) != len(LABELS)):
        raise ValueError('unexpected inventory review scope')
    records = {}
    for label, ref in refs.items():
        value = results[ref['record']]
        if (digest(value) != ref['sha256'] or value.get('approval') is not None
                or value.get('dispatch_authorized', False) is not False
                or value.get('live_handover', False) is not False or value.get('acceptance') is not None
                or (label != 'inventory' and value['verified'] is not True)):
            raise ValueError('changed inventory observation')
        records[label] = value
    inventory = records['inventory']
    parity = records['parity']
    task, = [t for t in graph['tasks'] if t['id'] == TASK]
    if (task['source'] != gate['source'] or task['line'] != gate['line']
            or task['summary'] != gate['requirement'] or task['owner'] != gate['owner']
            or parity['graph'] != digest(graph) or digest(parity['counts']) != digest(graph['counts'])
            or inventory['writer_evidence']['project_journal']['authority'] is not None):
        raise ValueError('inventory review source mismatch')
    return dict(snapshot=graph['snapshot_digest'], manifest_digest=graph['manifest_digest'], packet=packet,
                task=TASK, source=task['source'], line=task['line'], requirement=task['summary'],
                evidence=refs, inventory=inventory, comparison=parity,
                tests={label: records[label]['tests'] for label in ('portfolio', 'writers')},
                unresolved_dependencies=graph['unresolved_dependencies'], rejected_rows=graph['rejected_rows'],
                unresolved_links=[e for e in graph['edges'] if e.get('state') == 'unresolved'],
                scope='offline inventory for independent review only', owner=None, acceptance=None,
                approval=None, dispatch_authorized=False, live_handover=False)


def scope(graph, packet, check):
    return [TASK, packet, check, digest(graph)]


def register(work, graph, packet, check):
    gate = work.results[packet]['gates'][TASK]
    parents = [packet, check, *(gate['evidence'][k]['record'] for k in LABELS)]
    key = work.add('ozagia-bootstrap', KIND, scope(graph, packet, check),
                   lambda: build(graph, packet, gate, work.results), parents=parents)
    if key in work.results:
        return dict(record=key, sha256=digest(work.results[key]))
    return None


def audit(graph, queue, packet, check, gates, proof, read):
    link = queue.get('inventory_brief')
    if not isinstance(link, dict):
        raise ValueError('missing inventory review packet')
    gate = gates['result']['gates'][TASK]
    results = {}
    parents = {packet: gates['digest'], check: proof['digest']}
    for label in LABELS:
        key = gate['evidence'][label]['record']
        row = read(key, 'bootstrap-' + label)
        parents[key] = row['digest']
        results[key] = row['result']
    expected = build(graph, packet, gate, results)
    key = link['record']
    brief = read(key, KIND)
    if (brief['scope']['project'] != 'ozagia-bootstrap' or brief['scope']['parents'] != parents
            or brief['scope']['inputs'] != digest(scope(graph, packet, check))
            or brief['digest'] != digest(expected)
            or digest(link) != digest(dict(record=key, sha256=brief['digest']))):
        raise ValueError('unbound inventory review packet')
    return link
