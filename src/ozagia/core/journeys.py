"""Directed project requirement graphs. A route is not proof of acceptance."""
from collections import deque
from hashlib import sha256
import json
import re


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', value):
        raise ValueError('Use a short lowercase identifier starting with a letter')
    return value


def _text(value):
    if not isinstance(value, str) or not value.isprintable() or not 1 <= len(value) <= 120 or value != value.strip():
        raise ValueError('Use 1–120 printable characters without outer spaces')
    return value


def _fields(obj, names):
    if type(obj) is not dict or set(obj) != set(names.split()):
        raise ValueError('Unexpected journey fields')


def _distances(start, links):
    distance = dict.fromkeys(start, 0)
    pending = deque(distance)
    while pending:
        key = pending.popleft()
        for target in links[key]:
            if target not in distance:
                distance[target] = distance[key] + 1
                pending.append(target)
    return distance


class Journey:
    def __init__(self, graph):
        _fields(graph, 'type id title entry actors nodes edges')
        if graph['type'] != 'user_journey.v1':
            raise ValueError('Unknown requirement type')
        self.id, self.title, self.entry = _id(graph['id']), _text(graph['title']), _id(graph['entry'])
        self.actors, self.nodes, self.edges = {}, {}, {}
        for field, limit in [('actors', 32), ('nodes', 64), ('edges', 128)]:
            if type(graph[field]) is not list or not 1 <= len(graph[field]) <= limit:
                raise ValueError(f'Expected 1–{limit} {field}')
        for actor in graph['actors']:
            _fields(actor, 'id kind role')
            key = _id(actor['id'])
            if key in self.actors:
                raise ValueError('Duplicate actor')
            self.actors[key] = dict(id=key, kind=_id(actor['kind']), role=_text(actor['role']))
        for node in graph['nodes']:
            _fields(node, 'id label outcome')
            key = _id(node['id'])
            if key in self.nodes or node['outcome'] not in ('step', 'success', 'failure', 'cancel'):
                raise ValueError('Duplicate node or invalid outcome')
            self.nodes[key] = dict(node, label=_text(node['label']))
        if self.entry not in self.nodes or self.nodes[self.entry]['outcome'] != 'step':
            raise ValueError('Entry must be a step')
        forward, reverse = ({k: [] for k in self.nodes} for _ in range(2))
        for edge in graph['edges']:
            _fields(edge, 'id source target actor action expected')
            key, src, dst = (_id(edge[f]) for f in ('id', 'source', 'target'))
            if key in self.edges or src not in self.nodes or dst not in self.nodes:
                raise ValueError('Duplicate edge or missing endpoint')
            if _id(edge['actor']) not in self.actors:
                raise ValueError('Unknown actor')
            for field in ('action', 'expected'):
                _text(edge[field])
            self.edges[key] = edge.copy()
            forward[src].append(dst)
            reverse[dst].append(src)
        ends = [k for k, n in self.nodes.items() if n['outcome'] != 'step']
        if not any(self.nodes[k]['outcome'] == 'success' for k in ends) or any(forward[k] for k in ends):
            raise ValueError('Require a success outcome and no transitions from terminal states')
        self.levels = _distances([self.entry], forward)
        if self.levels.keys() != self.nodes.keys() or _distances(ends, reverse).keys() != self.nodes.keys():
            raise ValueError('Every state must be reachable and have a route to an outcome')

    def document(self):
        return dict(type='user_journey.v1', id=self.id, title=self.title, entry=self.entry,
                    actors=[self.actors[k].copy() for k in sorted(self.actors)],
                    nodes=[self.nodes[k].copy() for k in sorted(self.nodes)],
                    edges=[self.edges[k].copy() for k in sorted(self.edges)])

    @property
    def revision(self):
        return sha256(json.dumps(self.document(), sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def coverage(self, revision, routes):
        if revision != self.revision or type(routes) is not list or len(routes) > 256:
            raise ValueError('Invalid or stale journey observations')
        visited, taken, ends = set(), set(), []
        for route in routes:
            if type(route) is not list or not 1 <= len(route) <= 256:
                raise ValueError('Expected a bounded route')
            current = self.entry
            visited.add(current)
            for key in route:
                edge = self.edges.get(_id(key))
                if not edge or edge['source'] != current:
                    raise ValueError('Disconnected trace')
                current = edge['target']
                taken.add(key)
                visited.add(current)
            if self.nodes[current]['outcome'] == 'step':
                raise ValueError('Incomplete trace')
            ends.append(current)
        return dict(nodes=sorted(visited), edges=sorted(taken), outcomes=ends,
                    missing_edges=sorted(self.edges.keys() - taken), missing_nodes=sorted(self.nodes.keys() - visited))
