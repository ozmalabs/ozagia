"""Read-only traversal of a single authorized, revision-pinned project projection."""
from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Entity:
    key: str
    kind: str
    revision: str
    label: str


@dataclass(frozen=True)
class Relation:
    source: Entity
    kind: str
    target: Entity
    basis: str
    reference: str


SHAPES = {
    'requires': ('story', 'journey'), 'includes': ('journey', 'transition'),
    'realized_by': ('transition', 'symbol'), 'depends_on': ('symbol', 'symbol'),
    'exercised_by': ('transition', 'test'), 'references': ('test', 'symbol'),
    'passed': ('test', 'evidence'), 'executed': ('evidence', 'symbol'),
    'crashed_at': ('crash', 'symbol'), 'changes': ('delta', 'symbol'),
}
BEHAVIOR = {'requires', 'includes', 'realized_by', 'depends_on'}
BASES = frozenset(('observed', 'declared', 'inferred'))


class Trace:
    def __init__(self, nodes, links):
        self.nodes = {}
        self.out, self.inc = defaultdict(list), defaultdict(list)
        for n in nodes:
            if not n.revision or not n.key or n.key in self.nodes:
                raise ValueError('Missing pin or ambiguous identity')
            self.nodes[n.key] = n
        for link in links:
            a, b = link.source, link.target
            if (self.nodes.get(a.key) != a or self.nodes.get(b.key) != b
                    or SHAPES.get(link.kind) != (a.kind, b.kind)
                    or link.basis not in BASES or not link.reference
                    or (link.kind in ('passed', 'executed', 'crashed_at') and link.basis != 'observed')):
                raise ValueError('Invalid or stale relation')
            self.out[a.key].append(link)
            self.inc[b.key].append(link)

    def paths(self, key, *, reverse=False, kinds=None, bases=BASES):
        """One shortest explanation per reachable entity; preserve each edge's basis."""
        if key not in self.nodes:
            raise ValueError('Unknown starting point')
        paths = {key: ()}
        queue = deque([key])
        while queue:
            at = queue.popleft()
            for edge in (self.inc if reverse else self.out).get(at, ()):
                if edge.basis not in bases or (kinds is not None and edge.kind not in kinds):
                    continue
                target = (edge.source if reverse else edge.target).key
                if target not in paths:
                    paths[target] = (*paths[at], edge)
                    queue.append(target)
        del paths[key]
        return paths

    def impacted(self, key):
        """Reverse dependency reachability is potential impact, never proof of failure."""
        if self.nodes[key].kind not in ('crash', 'delta', 'symbol'):
            raise ValueError('Expected a change, crash or symbol')
        starts = [(key, ())] if self.nodes[key].kind == 'symbol' else [
            (e.target.key, (e,)) for e in self.out[key]]
        result = {}
        for symbol, prefix in starts:
            for name, path in self.paths(symbol, reverse=True, kinds=BEHAVIOR).items():
                if self.nodes[name].kind in ('journey', 'story'):
                    result.setdefault(name, prefix + path)
        return result

    def gaps(self):
        """Look for missing evidence on each implemented transition, not just its story."""
        missing, orphan = [], []
        for key, node in self.nodes.items():
            if node.kind == 'symbol':
                parents = self.paths(key, reverse=True, kinds=BEHAVIOR)
                if not any(self.nodes[p].kind == 'story' for p in parents):
                    orphan.append(key)
            if node.kind == 'transition' and any(e.kind == 'realized_by' for e in self.out[key]):
                tests = [e.target.key for e in self.out[key] if e.kind == 'exercised_by' and e.basis == 'declared']
                if not any(e.kind == 'passed' for test in tests for e in self.out[test]):
                    missing.append(key)
        return missing, orphan

    def requalification(self, changed):
        """Query a prior snapshot using changed symbols pinned to their old revisions."""
        affected = set()
        for symbol in changed:
            if symbol.kind != 'symbol' or self.nodes.get(symbol.key) != symbol:
                raise ValueError('Change does not address the baseline')
            affected.update(self.impacted(symbol.key))
        results = {}
        for key in sorted(affected):
            if self.nodes[key].kind != 'journey':
                continue
            steps = {e.target.key for e in self.out[key] if e.kind == 'includes'}
            tested = {e.source.key for step in steps for e in self.out[step]
                      if e.kind == 'exercised_by' and e.basis == 'declared'
                      and any(p.kind == 'passed' for p in self.out[e.target.key])}
            results[key] = dict(previously_tested=sorted(tested), missing=sorted(steps - tested))
        return results
