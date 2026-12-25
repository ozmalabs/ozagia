"""Compare explicitly linked observations under externally supplied clock bounds."""
from dataclasses import dataclass

from .ozmaspan import identifier, identity, validate


@dataclass(frozen=True)
class Calibration:
    source: str
    epoch: str
    reference: str
    at_ns: int
    offset_ns: int
    error_ns: int
    drift_ppb: int
    valid_ns: int

    def interval(self, event):
        for name in (self.source, self.epoch, self.reference):
            identifier(name)
        if (any(type(x) is not int or abs(x) >= 2**64 for x in (
                self.at_ns, self.offset_ns, self.error_ns, self.drift_ppb, self.valid_ns))
                or self.at_ns <= 0 or self.error_ns < 0 or not 0 <= self.drift_ppb < 10**9 or self.valid_ns <= 0):
            raise ValueError('Invalid clock calibration')
        if (self.source, self.epoch) != (event['source'], event['epoch']):
            return None
        local = int(event['time_ns'])
        age = local - self.at_ns
        if not 0 <= age <= self.valid_ns:
            return None
        # Offset is reference minus local. Round uncertainty outwards.
        error = self.error_ns + (age * self.drift_ppb + 10**9 - 1) // 10**9
        return local + self.offset_ns - error, local + self.offset_ns + error


def latency(start, end, first, last, *, deadline_ns):
    """Classify a single causal hop. A deadline result cannot certify an effect."""
    start, end = validate(start), validate(end)
    if type(deadline_ns) is not int or not 0 < deadline_ns < 2**64:
        raise ValueError('Invalid deadline')
    if (identity(start) not in end['predecessors'] or start['occurrence'] != end['occurrence']
            or identity(end) in start['predecessors']):
        raise ValueError('Expected direct causal precedence within one occurrence')
    if any(e['basis'] != 'observed' or e['coverage'] != 'complete' for e in (start, end)):
        return dict(status='unknown', reason='coverage')
    if first is None or last is None or first.reference != last.reference:
        return dict(status='unknown', reason='reference')
    a, b = first.interval(start), last.interval(end)
    if a is None or b is None:
        return dict(status='unknown', reason='calibration')
    low, high = b[0] - a[1], b[1] - a[0]
    if low < 0:
        return dict(status='unknown', reason='clock-order', lower_ns=low, upper_ns=high)
    status = 'met' if high <= deadline_ns else 'missed' if low > deadline_ns else 'unknown'
    return dict(status=status, lower_ns=low, upper_ns=high)
