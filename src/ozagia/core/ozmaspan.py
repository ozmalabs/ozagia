"""Bounded OzmaSpan draft observations. Callers own source authentication and scope."""
from collections import defaultdict
from heapq import heapify, heappop, heappush
import re


SCHEMA = 'org.ozma.span/1'
IDENTIFIER = r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}'
FIELDS = {'source', 'epoch', 'id', 'occurrence', 'attempt', 'edge', 'actor'}
ENUMS = dict(direction=('forward', 'reverse'), phase=('started', 'completed', 'failed'),
             basis=('observed', 'inferred', 'declared'), coverage=('complete', 'partial', 'unknown'),
             purpose=('inspection', 'search', 'planning', 'selection', 'execution', 'transport',
                      'interaction', 'transformation', 'verification', 'recovery', 'compensation',
                      'observation', 'replay'))
REQUIRED = FIELDS | ENUMS.keys() | {'graph', 'schema', 'time_ns', 'observed_ns', 'predecessors'}
CONTEXT = {'trace_id', 'span_id'}


def identifier(value):
    if type(value) is not str or not re.fullmatch(IDENTIFIER, value):
        raise ValueError('Invalid OzmaSpan identifier')
    return value


def identity(event):
    return '/'.join(event[k] for k in ('source', 'epoch', 'id'))


def validate(event):
    if (type(event) is not dict or set(event) not in (REQUIRED, REQUIRED | CONTEXT)
            or event['schema'] != SCHEMA):
        raise ValueError('Invalid OzmaSpan shape')
    graph = event['graph']
    if type(graph) is not dict or set(graph) != {'owner', 'id', 'revision'}:
        raise ValueError('Missing graph pin')
    for value in [*graph.values(), *(event[k] for k in FIELDS)]:
        identifier(value)
    for k, choices in ENUMS.items():
        if event[k] not in choices:
            raise ValueError('Invalid ' + k)
    for key in ('time_ns', 'observed_ns'):
        value = event[key]
        if type(value) is not str or not re.fullmatch('[1-9][0-9]{0,19}', value) or int(value) >= 2**64:
            raise ValueError('Invalid timestamp')
    for key, length in [('trace_id', 32), ('span_id', 16)]:
        if key in event:
            value = event[key]
            if (type(value) is not str or len(value) != length or not re.fullmatch('[a-f0-9]+', value)
                    or not int(value, 16)):
                raise ValueError('Invalid trace context')
    parents = event['predecessors']
    if type(parents) is not list or len(parents) > 128:
        raise ValueError('Invalid predecessor list')
    for key in parents:
        if type(key) is not str or len(key) > 386 or key.count('/') != 2 or key == identity(event):
            raise ValueError('Invalid predecessor')
        for part in key.split('/'):
            identifier(part)
    if len(set(parents)) != len(parents):
        raise ValueError('Duplicate predecessor')
    return dict(event, graph=graph.copy(), predecessors=sorted(parents))


class Traversal:
    """One authorized occurrence. Deterministic display order does not establish causality."""

    def __init__(self, events, *, finalized=False):
        if type(finalized) is not bool:
            raise ValueError('Expected explicit completeness')
        index = {}
        for i, raw in enumerate(events):
            if i >= 4096:
                raise ValueError('Observation limit exceeded')
            event = validate(raw)
            if index and event['occurrence'] != self.occurrence:
                raise ValueError('Mixed occurrences')
            self.occurrence = event['occurrence']
            key = identity(event)
            if index.setdefault(key, event) != event:
                raise ValueError('Conflicting observation')
        if not index:
            raise ValueError('Empty traversal')
        children = defaultdict(list)
        remaining, missing = {}, set()
        for key, event in index.items():
            remaining[key] = 0
            for parent in event['predecessors']:
                if parent in index:
                    children[parent].append(key)
                    remaining[key] += 1
                else:
                    missing.add(parent)
        ready = [k for k, count in remaining.items() if not count]
        heapify(ready)
        ordered = []
        self.concurrent = False
        while ready:
            self.concurrent |= len(ready) > 1
            key = heappop(ready)
            ordered.append(index[key])
            for target in children[key]:
                remaining[target] -= 1
                if not remaining[target]:
                    heappush(ready, target)
        if len(ordered) != len(index):
            raise ValueError('Causal cycle')
        self.events = tuple(ordered)
        self.missing = frozenset(missing)
        self.complete = finalized and not missing and all(e['coverage'] == 'complete' for e in ordered)

    def bind(self, owner, journey):
        pin = dict(owner=identifier(owner), id=journey.id, revision=journey.revision)
        for event in self.events:
            edge = journey.edges.get(event['edge'])
            if event['graph'] != pin or not edge or event['actor'] != edge['actor']:
                raise ValueError('Unknown edge, actor or graph revision')

    def route(self, owner, journey):
        """Strict sequential journey profile: one successful crossing per observation."""
        self.bind(owner, journey)
        if not self.complete or self.concurrent:
            raise ValueError('Incomplete or unordered route')
        for event in self.events:
            if (event['direction'], event['purpose'], event['phase'], event['basis']) != (
                    'forward', 'execution', 'completed', 'observed'):
                raise ValueError('Expected observed execution crossings')
        path = [e['edge'] for e in self.events]
        journey.coverage(journey.revision, [path])
        return path


def assess(objective, owner, journey, starts, finishes, traversals, *, complete):
    """Owner-supplied window, times and verdicts; telemetry only corroborates the path."""
    if type(complete) is not bool:
        raise ValueError('Expected owner completeness')
    records = {}
    for walk in traversals:
        if walk.occurrence in records:
            raise ValueError('Duplicate occurrence')
        records[walk.occurrence] = walk
    checked = []
    for finish in finishes:
        walk = records.pop(finish['attempt'], None)
        if walk is None or not walk.complete or walk.concurrent:
            complete = False
        elif finish['edges'] != walk.route(owner, journey):
            raise ValueError('Observation contradicts the owner route')
        checked.append(finish)
    if records:
        complete = False
    return objective.evaluate(journey, starts, checked, complete=complete)
