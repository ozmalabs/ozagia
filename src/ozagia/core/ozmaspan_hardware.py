"""Directional cumulative byte counters at one graph boundary. No implicit attribution."""
from fractions import Fraction
import re

from .ozmaspan import identifier, identity, validate

SCHEMA = 'org.ozma.span.hardware/1'
FIELDS = {'schema', 'observation', 'device', 'port', 'pool', 'layer', 'flow', 'clock',
          'counter_epoch', 'monotonic_ns', 'uncertainty_ns', 'bytes', 'capacity_bps'}


def number(value):
    if type(value) is not str or not re.fullmatch('0|[1-9][0-9]{0,19}', value) or int(value) >= 2**64:
        raise ValueError('Invalid unsigned counter')
    return int(value)


def sample(raw):
    if type(raw) is not dict or set(raw) != FIELDS or raw['schema'] != SCHEMA:
        raise ValueError('Invalid hardware observation shape')
    event = validate(raw['observation'])
    if (event['purpose'], event['basis'], event['phase']) != ('transport', 'observed', 'completed'):
        raise ValueError('Expected a completed hardware counter read')
    for field in ('device', 'port', 'pool', 'layer', 'clock', 'counter_epoch'):
        identifier(raw[field])
    if raw['flow'] not in ('receive', 'transmit'):
        raise ValueError('Invalid hardware direction')
    for field in ('monotonic_ns', 'uncertainty_ns', 'bytes'):
        number(raw[field])
    if raw['capacity_bps'] is not None and not number(raw['capacity_bps']):
        raise ValueError('Expected positive comparable capacity')
    return dict(raw, observation=event)


def measure(first, last, *, max_interval_ns):
    """Average rate and timing bounds. Unknown is never silently converted to idle."""
    a, b = sample(first), sample(last)
    before, after = a['observation'], b['observation']
    if type(max_interval_ns) is not int or max_interval_ns <= 0:
        raise ValueError('Invalid freshness interval')
    if (any(a[k] != b[k] for k in ('device', 'port', 'layer', 'flow', 'pool', 'clock'))
            or any(before[k] != after[k] for k in ('source', 'graph', 'edge', 'direction', 'actor',
                                                   'occurrence', 'attempt'))):
        raise ValueError('Different observation boundaries')
    if identity(before) not in after['predecessors']:
        raise ValueError('Unlinked samples')
    if a['counter_epoch'] != b['counter_epoch'] or before['epoch'] != after['epoch']:
        return {'status': 'unknown', 'reason': 'discontinuity'}
    if any(e['coverage'] != 'complete' for e in (before, after)):
        return {'status': 'unknown', 'reason': 'coverage'}
    elapsed = int(b['monotonic_ns']) - int(a['monotonic_ns'])
    error = int(a['uncertainty_ns']) + int(b['uncertainty_ns'])
    if elapsed <= error or elapsed + error > max_interval_ns:
        return {'status': 'unknown', 'reason': 'timing'}
    delta = int(b['bytes']) - int(a['bytes'])
    if delta < 0:
        return {'status': 'unknown', 'reason': 'reset-or-wrap'}
    scaled = delta * 8 * 10**9
    rate = Fraction(scaled, elapsed)
    capacity = a['capacity_bps'] if a['capacity_bps'] == b['capacity_bps'] else None
    low, high = Fraction(scaled, elapsed + error), Fraction(scaled, elapsed - error)
    utilization = None
    if capacity and high <= int(capacity):
        utilization = rate / int(capacity)
    return dict(status='measured', bytes=delta, elapsed_ns=elapsed, bps=rate,
                lower_bps=low, upper_bps=high, utilization=utilization)
