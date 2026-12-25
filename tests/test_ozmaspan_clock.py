from dataclasses import replace

import pytest

from ozagia.core.ozmaspan_clock import Calibration, latency
from scripts.ozmaspan_example import events


def test_clock_uncertainty():
    start, end = events()[:2]
    start['time_ns'] = '1001'
    end.update(source='receiver', time_ns='951')
    a = Calibration('demo', 'run1', 'lab', 1000, 0, 2, 1, 10)
    b = Calibration('receiver', 'run1', 'lab', 950, 150, 2, 0, 10)
    def check(last, limit=100):
        return latency(start, end, a, last, deadline_ns=limit)
    assert check(b) == dict(status='unknown', lower_ns=95, upper_ns=105)
    assert check(b, 105)['status'] == 'met'
    assert check(b, 94)['status'] == 'missed'
    assert check(b, 95)['status'] == 'unknown'
    for cal in [None, replace(b, epoch='other'), replace(b, at_ns=1), replace(b, reference='other'),
                replace(b, offset_ns=0), replace(b, at_ns=952)]:
        assert check(cal)['status'] == 'unknown'
    with pytest.raises(ValueError):
        check(replace(b, error_ns=-1))
    end['predecessors'] = []
    with pytest.raises(ValueError):
        check(b)
