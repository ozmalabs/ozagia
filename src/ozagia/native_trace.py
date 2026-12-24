"""Atlas example: connected projections of requirements, source and test evidence."""
import ast
import json

from .core.journeys import Journey
from .core.traceability import Entity, Relation, Trace
from .native_delivery_check import TEST
from .core.ozmaspan import SCHEMA, Traversal
from .native_ozmaspan import Inspector


def atlas(delivery):
    work, _, _ = delivery._read()
    check = delivery.check
    observation = json.loads(check['evidence'])
    journey = Journey(dict(type='user_journey.v1', id='validate', title='Validate an identifier', entry='input',
        actors=[dict(id='client', kind='service', role='Import client')],
        nodes=[dict(id='input', label='Name supplied', outcome='step'),
               dict(id='ok', label='Name accepted', outcome='success'),
               dict(id='invalid', label='Name rejected', outcome='failure')],
        edges=[dict(id='valid', source='input', target='ok', actor='client', action='Submit a1', expected='True'),
               dict(id='invalid', source='input', target='invalid', actor='client', action='Submit 1a', expected='False')]))
    pins = dict(story=Entity('story', 'story', delivery.revision, work.title),
                journey=Entity('journey', 'journey', journey.revision, journey.title),
                symbol=Entity('symbol', 'symbol', delivery.head, 'parser.py::identifier'),
                test=Entity('test', 'test', delivery.head, 'test_parser.py::test_name'),
                proof=Entity('proof', 'evidence', check['point'], 'Passing check · a1'),
                delta=Entity('delta', 'delta', delivery.head, 'Proposed parser change'))
    edges = []

    def add(a, kind, b, basis='declared', ref='Atlas fixture specification'):
        edges.append(Relation(pins[a], kind, pins[b], basis, ref))

    add('story', 'requires', 'journey')
    for key, edge in journey.edges.items():
        pins[key] = Entity(key, 'transition', journey.revision, f"Service: {edge['action']} → {edge['expected']}")
        add('journey', 'includes', key)
        add(key, 'realized_by', 'symbol')
    add('valid', 'exercised_by', 'test')
    if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'identifier'
           for n in ast.walk(ast.parse(TEST))):
        add('test', 'references', 'symbol', 'inferred', 'Python syntax · ' + observation['test_sha256'])
    add('delta', 'changes', 'symbol', 'inferred', 'Single-definition parser diff · ' + delivery.base)
    if (not check['passed'] or observation['generation'] != delivery.head or observation['case'] != 'a1'
            or observation['observed_call'] != pins['symbol'].label or observation['result'] != 'PASS test_parser.py::test_name'):
        raise ValueError('Unverified observation')
    add('test', 'passed', 'proof', 'observed', check['point'])
    add('proof', 'executed', 'symbol', 'observed', observation['harness_sha256'])
    return Trace(pins.values(), edges)


def check_traversal(delivery, graph):
    delivery._read()
    record = json.loads(delivery.check['evidence'])
    if graph.nodes['proof'].revision != delivery.check['point'] or record['generation'] != delivery.head:
        raise ValueError('Mismatched evidence')
    if 'observation_id' not in record and 'checked_ns' not in record:
        return None  # Older check receipts have no capture identity or timestamp.
    return Traversal([dict(schema=SCHEMA, source='atlas-check', epoch=record['harness_sha256'],
                           id=record['observation_id'], occurrence=delivery.change, attempt=record['observation_id'],
                           graph=dict(owner='atlas', id='validate', revision=graph.nodes['journey'].revision),
                           edge='valid', actor='client', direction='forward', purpose='verification', phase='completed',
                           basis='observed', coverage='partial', predecessors=[],
                           time_ns=record['checked_ns'], observed_ns=record['checked_ns'])])


class TraceView:
    def __init__(self, graph):
        self.graph = graph
        self.stack = ['story']
        self.walk = self.inspector = None

    @classmethod
    def for_delivery(cls, delivery):
        result = cls(atlas(delivery))
        result.walk = check_traversal(delivery, result.graph)
        return result

    def view(self):
        if self.inspector:
            return self.inspector.view()
        g, key = self.graph, self.stack[-1]
        rows = []
        if key == 'graph':
            levels = {'story': 0, 'journey': 1, 'transition': 2, 'test': 3, 'evidence': 4, 'symbol': 5, 'delta': 4}
            for name, node in sorted(g.nodes.items(), key=lambda pair: levels[pair[1].kind]):
                links = g.out[name]
                rows.append(dict(id='go:' + name, label=node.label, level=levels[node.kind],
                                 links=['go:' + e.target.key for e in links],
                                 detail='\n'.join(f'{e.basis} · {e.kind.replace("_", " ")} → {e.target.label}'
                                                  for e in links) or node.revision))
            return dict(title='Atlas · Behavior and evidence', layout='graph', rows=rows, show_details=True)
        if key == 'impact':
            for target, path in g.impacted('delta').items():
                rows.append(dict(id='go:' + target, label=g.nodes[target].label,
                                 detail='Possible impact · ' + ' → '.join(e.basis + ' ' + e.kind for e in path)))
            title = 'Change impact · review for requalification'
        elif key == 'gaps':
            missing, orphan = g.gaps()
            for target in missing + orphan:
                rows.append(dict(id='go:' + target, label=g.nodes[target].label,
                                 detail='No passing test linked' if target in missing else 'No story linked'))
            title = f'Visible gaps · transitions without passing tests: {len(missing)} · unlinked symbols: {len(orphan)}'
        else:
            node = g.nodes[key]
            title = f'{node.kind.title()} · {node.label}'
            for reverse, links in [(False, g.out[key]), (True, g.inc[key])]:
                for edge in links:
                    target = edge.source if reverse else edge.target
                    rows.append(dict(id='go:' + target.key, label=('← ' if reverse else '→ ') + target.label,
                                     detail=f'{edge.basis} · {edge.kind.replace("_", " ")} · {edge.reference}\nRevision: {target.revision}'))
            rows.extend([dict(id='graph', label='Explore connected graph', detail='Navigate forward and backward from each entity'),
                         dict(id='impact', label='Review change impact', detail='Potentially affected journeys and stories'),
                         dict(id='gaps', label='Find verification gaps', detail='Visible scope only · test success is case-specific')])
        if self.walk and key in ('story', 'proof', 'test'):
            rows.append(dict(id='span', label='Inspect OzmaSpan', detail='One verification observation · partial journey'))
        return dict(title=title, show_details=True, rows=rows)

    def open(self, key):
        if self.inspector:
            return self.inspector.open(key)
        if key not in {row['id'] for row in self.view()['rows']}:
            raise ValueError('Unknown trace destination')
        if key == 'span':
            self.inspector = Inspector(self.walk)
            return self.view()
        self.stack.append(key.removeprefix('go:'))
        return self.view()

    def back(self):
        if self.inspector:
            page = self.inspector.back()
            if page is not None:
                return page
            self.inspector = None
            return dict(self.view(), focus='span')
        self.stack.pop()
        if self.stack:
            return self.view()
