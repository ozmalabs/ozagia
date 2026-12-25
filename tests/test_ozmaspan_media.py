import pytest

from ozagia.core.ozmaspan import SCHEMA, identity
from ozagia.core.ozmaspan_media import measure, sample


def frame(key, sequence, tick, previous=None):
    event = dict(schema=SCHEMA, source='probe', epoch='boot1', id=key, occurrence='session',
                 attempt='run1', graph=dict(owner='lab', id='pipeline', revision='r1'),
                 edge='output', actor='monitor', direction='forward', purpose='observation',
                 phase='completed', basis='observed', coverage='complete', time_ns='100',
                 observed_ns='200', predecessors=[identity(previous['observation'])] if previous else [])
    return dict(observation=event, stream='synthetic', source_epoch='segment1', sequence=str(sequence),
                clock='local', monotonic_ns=str(tick), uncertainty_ns='2', deadline_ns=None,
                deadline_uncertainty_ns=None)


@pytest.fixture
def pair():
    first = frame('a', 10, 100)
    return first, frame('b', 11, 120, first)


def test_synthetic_run(pair):
    a, b = pair
    c = frame('c', 14, 187, b)
    d = frame('d', 14, 198, c)
    e = frame('e', 15, 213, d)
    for first, last, status, count, bounds in [
        (a, b, 'adjacent', 0, (-4, 4)), (b, c, 'gap', 2, (3, 11)),
        (c, d, 'duplicate', 0, None), (d, e, 'adjacent', 0, (-9, -1)),
    ]:
        assert measure(first, last, period_ns=20) == dict(
            status=status, gap_count=count, jitter_ns=bounds, observation_deadline='unknown',
            delivery='unknown')


@pytest.mark.parametrize('deadline,expected', [(125, 'on_time'), (124, 'indeterminate'),
                                                (115, 'indeterminate'), (114, 'late')])
def test_deadline(pair, deadline, expected):
    pair[1].update(deadline_ns=str(deadline), deadline_uncertainty_ns='3')
    result = measure(*pair, period_ns=20)
    assert result['observation_deadline'] == expected
    assert result['delivery'] == 'unknown'


@pytest.mark.parametrize('field,value,reason', [
    ('source_epoch', 'segment2', 'discontinuity'), ('clock', 'other', 'discontinuity'),
    ('epoch', 'boot2', 'discontinuity'), ('source', 'replacement', 'discontinuity'),
    ('coverage', 'partial', 'coverage'), ('sequence', '0', 'reorder-reset-or-wrap'),
    ('monotonic_ns', '104', 'timing'), ('monotonic_ns', '90', 'timing'),
])
def test_unknown(pair, field, value, reason):
    last = pair[1]
    target = last if field in last else last['observation']
    target[field] = value
    assert measure(*pair, period_ns=20) == dict(status='unknown', reason=reason)


@pytest.mark.parametrize('field,value', [
    ('edge', 'input'), ('actor', 'sender'), ('attempt', 'retry'), ('occurrence', 'other'),
    ('direction', 'reverse'), ('basis', 'inferred'), ('phase', 'started'), ('purpose', 'transport'),
    ('predecessors', []), ('predecessors', ['probe/boot1/a', 'probe/boot1/c']),
    ('graph', dict(owner='lab', id='pipeline', revision='r2')),
])
def test_invalid_observation_pair(pair, field, value):
    pair[1]['observation'][field] = value
    with pytest.raises(ValueError):
        measure(*pair, period_ns=20)


@pytest.mark.parametrize('changes', [dict(sequence='01'), dict(sequence=str(2**64)),
                                     dict(uncertainty_ns='-1'), dict(deadline_ns='120'),
                                     dict(content='unexpected'), dict(clock='')])
def test_invalid_metadata(pair, changes):
    with pytest.raises(ValueError):
        sample(dict(pair[0], **changes))


def test_invalid_comparisons(pair):
    a, b = pair
    for period in (True, 0, -1, 1.5):
        with pytest.raises(ValueError):
            measure(a, b, period_ns=period)
    with pytest.raises(ValueError):
        measure(a, dict(b, stream='different'), period_ns=20)
    with pytest.raises(ValueError):
        measure(a, a, period_ns=20)
    a['observation']['predecessors'] = [identity(b['observation'])]
    with pytest.raises(ValueError):
        measure(a, b, period_ns=20)
