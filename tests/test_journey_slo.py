from dataclasses import replace

import pytest

from ozagia.core.journey_slo import Objective
from ozagia.native_journeys import example


graph = example()
goal = Objective(graph.revision, 0, 1000, 100, 750000, frozenset({'published'}), frozenset({'withdrawn'}))


def start(i):
    return dict(attempt=str(i), revision=graph.revision, at_ms=999)


def finish(i, elapsed=100, route=None):
    return dict(start(i), at_ms=999 + elapsed, met_expectations=True,
                edges=route or ['submit', 'revise', 'submit', 'approve', 'index_ok'])


def test_retries_one_outcome_and_explicit_exclusions():
    starts = [start(i) for i in range(5)]
    ends = [finish(i) for i in range(3)] + [finish(3, 101), finish(4, route=['submit', 'withdraw'])]
    result = goal.evaluate(graph, starts, ends, complete=True)
    assert result == dict(status='met', eligible=4, good=3, failed=0, slow=1, excluded=1,
                          missing=0, good_fraction=.75, remaining_bad_events=0)
    ends[0]['met_expectations'] = False
    assert goal.evaluate(graph, starts, ends, complete=True)['remaining_bad_events'] == -1
    assert goal.evaluate(graph, starts, ends, complete=True)['status'] == 'missed'


def test_unknown_window():
    for starts, ends, complete in [([], [], True), ([start(1)], [], True), ([start(1)], [finish(1)], False)]:
        result = goal.evaluate(graph, starts, ends, complete=complete)
        assert result['status'] == 'unknown' and result['good_fraction'] is None


def test_invalid_evidence():
    for ends in [[finish(1), finish(1)], [finish(2)], [finish(1, -1)], [finish(1, route=['submit'])],
                 [dict(finish(1), revision='stale')]]:
        with pytest.raises(ValueError):
            goal.evaluate(graph, [start(1)], ends, complete=True)
    with pytest.raises(ValueError):
        replace(goal, revision='new').evaluate(graph, [], [], complete=True)
