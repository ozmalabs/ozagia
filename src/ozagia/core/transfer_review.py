"""Describe missing B6 evidence. Never release, claim or accept a scope."""
from hashlib import sha256
from pathlib import Path

from ozagia.core import connected_fixture as fixture, inventory_brief
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest

KIND = 'transfer-review-v1'
TASK = 'ozagia-bootstrap:ozma-bootstrap-01:B6'
DOC = 'docs/plans/2026-12-17_ozma_bootstrap.md'
PIN = '0c426c774383e654b7237867a054c4589541259fc156d076e2aeb06d89e0230e'
LANES = ('bounded SDK task', 'one consumer', 'media', 'controller', 'OS', 'Ozagia self-maintenance')
ARTIFACTS = ('producer', 'consumer', 'rollback', 'controls')


def scope(graph):
    return [digest(graph), PIN, digest(Path(__file__).read_text())]


def sources(packet, check, brief, connected):
    return {packet: 'gate-packet-v1', check: 'gate-packet-check-v1', brief['record']: inventory_brief.KIND,
            **{connected[name]: 'connected-' + name + '-v1' for name in ARTIFACTS}}


def build(graph, packet, check, brief, connected, results):
    member, = [m for m in graph['members'] if m['id'] == 'ozagia-bootstrap']
    plan, = [p for p in member['plans'] if p['id'] == 'ozma-bootstrap-01']
    task, = [t for t in graph['tasks'] if t['id'] == TASK]
    raw = original(Path(member['root']), 'show', member['revision'] + ':' + DOC)
    gate = results[packet]['gates'][TASK]
    inventory = results[brief['record']]
    refs = sources(packet, check, brief, connected)
    if (graph['snapshot_digest'] not in fixture.HANDOVER or sha256(raw).hexdigest() != PIN or plan['digest'] != PIN
            or task['source'] != DOC or task['line'] != 108 or task['summary'] not in raw.decode().splitlines()[107]
            or gate['requirement'] != task['summary'] or gate['owner'] != 'unknown' or gate['acceptance'] is not None
            or gate['evidence'] != {} or gate['needs'] != ['B5', 'operator-approved live pilot']
            or results[check]['packet'] != packet or results[check]['verified'] is not True
            or inventory['packet'] != packet or inventory['owner'] is not None or inventory['acceptance'] is not None
            or digest(inventory) != brief['sha256'] or len(refs) != 7 or connected['scope'] != fixture.LABEL):
        raise ValueError('unbound B6 prerequisites')
    for name in ARTIFACTS:
        row = results[connected[name]]
        if name == 'consumer':
            expected = fixture.consumer_result(connected['producer'], results[connected['producer']])
            if digest(row) != digest(expected):
                raise ValueError('changed B6 consumer projection')
        projection = row['projection'] if name == 'consumer' else row
        if (projection['scope'] != fixture.LABEL or row.get('acceptance') is not None or row['approval'] is not None
                or row['dispatch_authorized'] is not False or row['live_handover'] is not False):
            raise ValueError('unexpected live credit in B6 review')
    return dict(task=TASK, source=DOC, revision=member['revision'], plan_digest=PIN, lines=[108, 497, 514, 515, 516, 517],
                first_gate=inventory_brief.TASK, accountable_writer=None, inventory_acceptance=None,
                prerequisites=gate['needs'], historical_fixture=connected, live_evidence=[],
                lanes=[dict(lane=lane, after=LANES[i-1] if i else None, status='held', scope=None,
                            incumbent=None, successor=None, release=None, claim=None, rollback_drill=None,
                            independent_run=None) for i, lane in enumerate(LANES)],
                rollback=['stop new claims', 'reconcile outstanding effects', 'fence old owner',
                          'export last verified brief', 'explicitly return ownership'],
                preserve=['previous executable', 'journal reader'], replace_running_supervisor=False,
                scope='offline review only', acceptance=None, approval=None, dispatch_authorized=False,
                live_handover=False)


def register(work, graph, packet, check, brief, connected):
    refs = sources(packet, check, brief, connected)
    key = work.add('ozagia-bootstrap', KIND, scope(graph),
                   lambda: build(graph, packet, check, brief, connected, work.results), parents=list(refs))
    if key in work.results:
        return dict(record=key, sha256=digest(work.results[key]), **work.results[key])
    return None


def validate(link, row, expected, binding):
    key = digest(binding)
    if (digest(row['scope']) != key or row['digest'] != digest(expected) or digest(row['result']) != row['digest']
            or digest(link) != digest(dict(record=key, sha256=row['digest'], **expected))):
        raise ValueError('changed B6 review')


def audit(graph, queue, packet, check, read):
    brief, connected = queue['inventory_brief'], queue['connected_fixture']
    refs = sources(packet, check, brief, connected)
    rows = {key: read(key, kind) for key, kind in refs.items()}
    expected = build(graph, packet, check, brief, connected, {k: row['result'] for k, row in rows.items()})
    binding = dict(project='ozagia-bootstrap', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(scope(graph)),
                   parents={k: v['digest'] for k, v in rows.items()})
    link = queue['transfer_review']
    validate(link, read(link['record'], KIND), expected, binding)
    return link
