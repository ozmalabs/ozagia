"""Duration-weighted causal paths for one observed OzmaSpan occurrence."""

from .ozmaspan import Traversal, identity


_KINDS = frozenset(('cpu', 'io', 'gpu', 'lock', 'network', 'scheduler', 'dependency',
                    'backoff', 'presentation', 'other'))


def _index(intervals, count):
    if type(intervals) is not list or len(intervals) != count:
        raise ValueError('Expected one interval per observation')
    index = {}
    for row in intervals:
        if type(row) is not dict or row.keys() != {'key', 'start_ns', 'end_ns', 'kind'}:
            raise ValueError('Invalid interval shape')
        key, kind = row['key'], row['kind']
        start, end = row['start_ns'], row['end_ns']
        if (type(key) is not str or len(key) > 386 or key in index
                or type(kind) is not str or kind not in _KINDS
                or type(start) is not int or type(end) is not int or not 0 <= start < end < 2**64):
            raise ValueError('Invalid or duplicate interval')
        index[key] = row
    return index


def analyze(walk, intervals):
    """Return one maximum-duration path and whether another ties in the same clock domain."""
    if not isinstance(walk, Traversal) or not walk.complete:
        raise ValueError('Expected a complete traversal')
    # Traversal exposes mutable event dictionaries. Recheck the DAG before scoring.
    checked = Traversal(walk.events, finalized=True)
    if not checked.complete or len(checked.events) != len(walk.events):
        raise ValueError('Invalid traversal coverage')
    rows = _index(intervals, len(checked.events))
    children = {identity(event): [] for event in checked.events}
    if rows.keys() != children.keys():
        raise ValueError('Intervals do not match observations')
    roots = []
    for event in checked.events:
        if (event['direction'], event['purpose'], event['phase'], event['basis']) != (
                'forward', 'execution', 'completed', 'observed'):
            raise ValueError('Expected completed observed execution')
        key = identity(event)
        if not event['predecessors']:
            roots.append(key)
        for parent in event['predecessors']:
            if rows[parent]['end_ns'] > rows[key]['start_ns']:
                raise ValueError('Predecessor ends after successor starts')
            children[parent].append(key)

    # Keep a single successor and a tie flag per suffix, even for exponential fan-out.
    score, tied, successor = {}, {}, {}

    def best(keys):
        weight = max(score[k] for k in keys)
        winners = [k for k in keys if score[k] == weight]
        first = min(winners)
        return first, weight, len(winners) > 1 or tied[first]

    for key in reversed(children):
        following, weight, tie = best(children[key]) if children[key] else (None, 0, False)
        successor[key] = following
        score[key] = rows[key]['end_ns'] - rows[key]['start_ns'] + weight
        tied[key] = tie

    key, accounted, ambiguous = best(roots)
    path, by_kind = [], {}
    while key is not None:
        path.append(key)
        row = rows[key]
        kind = row['kind']
        by_kind[kind] = by_kind.get(kind, 0) + row['end_ns'] - row['start_ns']
        key = successor[key]
    elapsed = max(r['end_ns'] for r in intervals) - min(r['start_ns'] for r in intervals)
    return dict(path=path, elapsed_ns=elapsed, accounted_ns=accounted, gap_ns=elapsed - accounted,
                by_kind=by_kind, ambiguous=ambiguous)
