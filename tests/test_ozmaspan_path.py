import pytest

from ozagia.core.ozmaspan import Traversal, identity
from ozagia.core.ozmaspan_path import analyze
from scripts.ozmaspan_example import events


def interval(event, start, end, kind='cpu'):
    return dict(key=identity(event), start_ns=start, end_ns=end, kind=kind)


def test_fork_join_and_tie_below_root():
    a, b, c, d, e = events()
    c['predecessors'] = [identity(a)]
    d['predecessors'] = [identity(c), identity(b)]
    walk = Traversal([e, d, c, b, a], finalized=True)
    rows = [interval(a, 0, 2), interval(b, 3, 9, 'io'), interval(c, 2, 10, 'gpu'),
            interval(d, 12, 13, 'lock'), interval(e, 13, 14)]
    assert analyze(walk, rows[::-1]) == dict(
        path=list(map(identity, (a, c, d, e))), elapsed_ns=14, accounted_ns=12, gap_ns=2,
        by_kind=dict(cpu=3, gpu=8, lock=1), ambiguous=False)
    rows[1]['end_ns'] = 11
    assert analyze(walk, rows) == dict(
        path=list(map(identity, (a, b, d, e))), elapsed_ns=14, accounted_ns=12, gap_ns=2,
        by_kind=dict(cpu=3, io=8, lock=1), ambiguous=True)


def test_disconnected_roots_and_losing_tie():
    a, b, c = events()[:3]
    b['predecessors'] = c['predecessors'] = []
    walk = Traversal([c, b, a], finalized=True)
    rows = [interval(a, 1, 3), interval(b, 5, 7), interval(c, 10, 13)]
    assert analyze(walk, rows) == dict(path=[identity(c)], elapsed_ns=12, accounted_ns=3,
                                       gap_ns=9, by_kind={'cpu': 3}, ambiguous=False)
    rows[2]['end_ns'] = 12
    assert analyze(walk, rows)['ambiguous']
    assert analyze(walk, rows)['path'] == [identity(a)]


@pytest.mark.parametrize('change', [dict(extra=1), dict(key=[]), dict(key='unknown'), dict(kind='wait'),
                                    dict(kind=[]), dict(start_ns=True), dict(end_ns=3.0), dict(start_ns=-1),
                                    dict(end_ns=2**64), dict(end_ns=1), dict(end_ns=0)])
def test_bad_interval(change):
    a = events()[0]
    with pytest.raises(ValueError):
        analyze(Traversal([a], finalized=True), [interval(a, 1, 3) | change])


def test_bad_coverage_and_precedence():
    a, b = events()[:2]
    walk = Traversal([a, b], finalized=True)
    x, y = interval(a, 2, 5), interval(b, 5, 8)
    for rows in [(x, y), [x], [x, y, y], [x, x], [x, {}], [x, interval(b, 4, 7)],
                 [x, interval(b, 0, 1)]]:
        with pytest.raises(ValueError):
            analyze(walk, rows)
    with pytest.raises(ValueError):
        analyze(Traversal([a, b]), [x, y])
    with pytest.raises(ValueError):
        analyze(Traversal([b], finalized=True), [y])


@pytest.mark.parametrize('change', [dict(direction='reverse'), dict(purpose='inspection'),
                                    dict(basis='declared'), dict(phase='failed'), dict(phase='started'),
                                    dict(coverage='partial')])
def test_bad_event(change):
    a = events()[0] | change
    with pytest.raises(ValueError):
        analyze(Traversal([a], finalized=True), [interval(a, 0, 1)])


def test_exponentially_many_paths_at_traversal_limit():
    template = events()[0]
    records, rows, parents = [], [], []
    for i in range(2048):
        pair = [dict(template, id=f'{i}{suffix}', predecessors=parents) for suffix in 'ab']
        parents = list(map(identity, pair))
        records.extend(pair)
        rows.extend(interval(event, i, i + 1) for event in pair)
    result = analyze(Traversal(records, finalized=True), rows)
    assert result['ambiguous'] and result['accounted_ns'] == 2048
    assert result['path'] == list(map(identity, records[::2]))
