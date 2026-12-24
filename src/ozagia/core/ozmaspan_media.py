"""Pairwise frame timing at one observed graph boundary. Metadata only."""
from .ozmaspan import identifier, identity, validate
from .ozmaspan_hardware import number


FIELDS = {'observation', 'stream', 'source_epoch', 'sequence', 'clock', 'monotonic_ns',
          'uncertainty_ns', 'deadline_ns', 'deadline_uncertainty_ns'}


def sample(raw):
    if type(raw) is not dict or set(raw) != FIELDS:
        raise ValueError('Invalid frame metadata')
    event = validate(raw['observation'])
    if (event['purpose'], event['basis'], event['phase']) != ('observation', 'observed', 'completed'):
        raise ValueError('Expected a completed frame observation')
    for field in ('stream', 'source_epoch', 'clock'):
        identifier(raw[field])
    for field in ('sequence', 'monotonic_ns', 'uncertainty_ns'):
        number(raw[field])
    if raw['deadline_ns'] is not None or raw['deadline_uncertainty_ns'] is not None:
        number(raw['deadline_ns'])
        number(raw['deadline_uncertainty_ns'])
    return dict(raw, observation=event)


def _deadline(frame):
    if frame['deadline_ns'] is None:
        return 'unknown'
    offset = int(frame['monotonic_ns']) - int(frame['deadline_ns'])
    error = int(frame['uncertainty_ns']) + int(frame['deadline_uncertainty_ns'])
    if offset + error <= 0:
        return 'on_time'
    if offset - error > 0:
        return 'late'
    return 'indeterminate'


def measure(first, last, *, period_ns):
    """Compare consecutive reads; period is exact and deadlines use the read clock."""
    if type(period_ns) is not int or not 0 < period_ns < 2**64:
        raise ValueError('Expected positive frame period')
    a, b = sample(first), sample(last)
    before, after = a['observation'], b['observation']
    if (a['stream'] != b['stream'] or any(before[k] != after[k] for k in
            ('graph', 'edge', 'actor', 'direction', 'occurrence', 'attempt'))):
        raise ValueError('Different frame observation boundaries')
    if after['predecessors'] != [identity(before)] or identity(after) in before['predecessors']:
        raise ValueError('Expected directly linked frame observations')
    if (a['source_epoch'] != b['source_epoch'] or a['clock'] != b['clock']
            or before['source'] != after['source'] or before['epoch'] != after['epoch']):
        return dict(status='unknown', reason='discontinuity')
    if any(event['coverage'] != 'complete' for event in (before, after)):
        return dict(status='unknown', reason='coverage')
    step = int(b['sequence']) - int(a['sequence'])
    if step < 0:
        return dict(status='unknown', reason='reorder-reset-or-wrap')
    elapsed = int(b['monotonic_ns']) - int(a['monotonic_ns'])
    error = int(a['uncertainty_ns']) + int(b['uncertainty_ns'])
    if elapsed <= error:
        return dict(status='unknown', reason='timing')
    result = dict(status='duplicate' if not step else 'gap' if step > 1 else 'adjacent',
                  gap_count=max(0, step - 1), observation_deadline=_deadline(b),
                  jitter_ns=None, delivery='unknown')
    if step:
        deviation = elapsed - step * period_ns
        result['jitter_ns'] = (deviation - error, deviation + error)
    return result
