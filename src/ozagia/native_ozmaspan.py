"""Inspect one trusted, locally exported OzmaSpan occurrence without network access."""
import argparse
import json
from pathlib import Path

from .core.ozmaspan import Traversal, identity, identifier
from .native_navigation import Workspace
from .native_workspace import run_native, run_terminal


def project(walk, owner, journey, *, source, aperture, scope, generation, revision, version=1):
    """Project an already owner-filtered, fully disclosable journey into Studio v1."""
    walk.bind(owner, journey)
    if type(version) is not int or version not in (1, 2):
        raise ValueError('Unsupported traversal version')
    if version == 1 and not walk.complete:
        raise ValueError('Studio v1 requires a finalized complete traversal')
    for value in (source, aperture, scope):
        identifier(value)
    if any(type(v) is not int or not 0 <= v < 2**53 for v in (generation, revision)):
        raise ValueError('Invalid Studio counters')
    ids = {key: f'n{i}' for i, key in enumerate(sorted(journey.nodes), 1)}
    nodes = [dict(id=value, kind='state', label=f'State {i}') for i, value in enumerate(ids.values(), 1)]
    edges = {k: dict(source=ids[e['source']], target=ids[e['target']], kind='transition')
             for k, e in sorted(journey.edges.items())}
    positions = {key: i for i, key in enumerate(edges)}
    if version == 1 and len({(e['source'], e['target']) for e in edges.values()}) != len(edges):
        raise ValueError('Parallel edges cannot be represented by this Studio projection')
    snapshot = dict(source=source, revision=revision, aperture=dict(id=aperture, scope=scope,
                    generation=generation, omittedNodes=0, omittedEdges=0, stale=False),
                    graph=dict(nodes=nodes, edges=list(edges.values())))
    keys = {identity(e): f'v{i}' for i, e in enumerate(walk.events, 1)}
    visits = []
    for event in walk.events:
        if event['direction'] != 'forward' or event['purpose'] != 'execution':
            raise ValueError('Studio v1 view requires forward execution observations')
        visits.append(dict(edges[event['edge']], id=keys[identity(event)], phase=event['phase'],
                           basis=event['basis'], predecessors=[keys[k] for k in event['predecessors'] if k in keys]))
        if version == 2:
            visits[-1].update(edgeIndex=positions[event['edge']],
                              missingPredecessors=any(k not in keys for k in event['predecessors']))
    overlay = dict(schema=f'ozma.traversal/v{version}', source=source, apertureId=aperture, scope=scope,
                   generation=generation, revision=revision, visits=visits, complete=walk.complete)
    return snapshot, overlay


class Inspector:
    def __init__(self, walk, hardware=None, gauges=None):
        self.walk = walk
        self.hardware = hardware
        self.gauges = gauges or {}
        self.positions = {identity(e): i for i, e in enumerate(walk.events)}
        self.history = []

    def view(self):
        events = self.walk.events
        if not self.history:
            status = 'Finalized' if self.walk.complete else 'Incomplete or unconfirmed'
            order = 'partial order' if self.walk.concurrent else 'causal order'
            rows = [dict(id=f'visit:{i}', label=f"{i+1} · {e['edge']} · {e['phase']}",
                         detail=f"{e['purpose']} · {e['direction']} · {e['basis']} · {e['actor']} · {e['coverage']}")
                    for i, e in enumerate(events)]
            if self.hardware:
                rows.insert(0, dict(id='hardware', label='Hardware bandwidth', detail=self.hardware))
            for e, row in zip(events, rows) if self.gauges else ():
                gauge = self.gauges[identity(e)]
                row.update(label=f"{gauge['device']} · {gauge['metric']} · {gauge['value']} {gauge['unit']}",
                           detail=f"{e['edge']} · {e['coverage']} · window: " +
                           (gauge['window_ns'] + ' ns' if gauge['window_ns'] else 'unknown'))
            return dict(title=f'OzmaSpan · {status} · {order} · {len(self.walk.missing)} missing references',
                        rows=rows, show_details=True, searchable=True)
        index = self.history[-1]
        event = events[index]
        pin = event['graph']
        rows = [dict(id='return', label='Return', detail=f"{pin['owner']} / {pin['id']} · {pin['revision']}"),
                dict(id='identity', label='Observation', detail=identity(event)),
                dict(id='time', label='Event / observed · Unix ns', detail=event['time_ns'] + ' / ' + event['observed_ns']),
                dict(id='attempt', label='Occurrence / attempt', detail=event['occurrence'] + ' / ' + event['attempt'])]
        if 'trace_id' in event:
            rows.append(dict(id='trace', label='Trace / span', detail=event['trace_id'] + ' / ' + event['span_id']))
        for p, key in enumerate(event['predecessors']):
            previous = self.positions.get(key)
            if previous is None:
                rows.append(dict(id=f'gap:{p}', label='Missing predecessor', detail='Unresolved reference'))
            else:
                rows.append(dict(id=f'visit:{previous}', label=f'Predecessor {previous+1}', detail=events[previous]['edge']))
        return dict(title=f"Visit {index+1} · {event['edge']} · {event['basis']}", rows=rows, show_details=True)

    def open(self, key):
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('Unavailable observation')
        if key == 'return':
            return self.back()
        if key.startswith('visit:'):
            self.history.append(int(key[6:]))
        return self.view()

    def back(self):
        if self.history:
            prior = self.history.pop()
            return dict(self.view(), focus=f'visit:{prior}')


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('Duplicate JSON field')
    return dict(pairs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='trusted JSON array of observations or OTLP JSON logs')
    parser.add_argument('--terminal', action='store_true')
    args = parser.parse_args(argv)
    try:
        if not args.capture.is_file():
            raise ValueError('Expected regular file')
        with args.capture.open('rb') as stream:
            data = stream.read(8 * 1024**2 + 1)
        if len(data) > 8 * 1024**2:
            raise ValueError('Capture too large')
        events = json.loads(data.decode(), object_pairs_hook=unique)
        if isinstance(events, dict):
            from .ozmaspan_otel import decode_logs
            events = decode_logs(events)
        hardware = None
        gauges = {}
        if isinstance(events, list) and events and isinstance(events[0], dict) and events[0].get('schema') == 'org.ozma.span.resource/1':
            from .core.ozmaspan_resource import resource
            for raw in events:
                gauge = resource(raw)
                if gauges.setdefault(identity(gauge['observation']), gauge) != gauge:
                    raise ValueError('Conflicting gauge')
            events = [row['observation'] for row in events]
        if isinstance(events, list) and events and isinstance(events[0], dict) and events[0].get('schema') == 'org.ozma.span.hardware/1':
            from .core.ozmaspan_hardware import measure
            if len(events) != 2:
                raise ValueError('Expected a pair of hardware counters')
            reading = measure(*events, max_interval_ns=120_000_000_000)
            first = events[0]
            hardware = f"{first['device']} / {first['port']} · {first['layer']} · {first['flow']} · "
            if reading['status'] == 'unknown':
                hardware += 'Unknown: ' + reading['reason']
            else:
                hardware += f"{float(reading['bps']):,.2f} bit/s · {reading['bytes']} bytes"
                ratio = reading['utilization']
                hardware += ' · utilization unknown' if ratio is None else f' · {float(ratio):.2%} utilized'
            events = [row['observation'] for row in events]
        walk = Traversal(events)
    except (OSError, ValueError, KeyError, TypeError, ImportError, OverflowError, RecursionError):
        parser.error('invalid, unsupported or oversized capture; supply one occurrence')
    ws = Workspace({}, 'Local observation', factories={'code': lambda: Inspector(walk, hardware, gauges)})
    ws.browse('code')
    (run_terminal if args.terminal else run_native)(ws)


if __name__ == '__main__':
    main()
