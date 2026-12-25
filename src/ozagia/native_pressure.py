"""Opt-in, system-wide Linux pressure stall measurements."""
from pathlib import Path
import time


_ROOT = Path('/proc/pressure')
_LIMIT = 4096


def _sample(resource):
    try:
        with (_ROOT / resource).open('rb') as stream:
            start = time.monotonic_ns()
            data = stream.read(_LIMIT + 1)
            timestamp = (start + time.monotonic_ns()) // 2
    except OSError:
        return None
    if len(data) > _LIMIT:
        raise ValueError(f'Oversized {resource} pressure sample')
    totals = {}
    for line in data.splitlines():
        fields = line.split()
        if not fields or fields[0] not in (b'some', b'full'):
            continue
        kind = fields[0].decode('ascii')
        if resource == 'cpu' and kind == 'full':
            continue  # Undefined system-wide; Linux prints a compatibility zero.
        values = [field[6:] for field in fields if field.startswith(b'total=')]
        if (kind in totals or len(values) != 1 or not values[0].isdigit()
                or len(values[0]) > 20 or int(values[0]) >= 2**64):
            raise ValueError(f'Invalid {resource} {kind} pressure counter')
        totals[kind] = int(values[0])
    return (timestamp, totals) if totals else None


def capture(interval_ms=1000) -> list[dict]:
    """Measure stall microseconds over two reads. Reject inconsistent windows."""
    if type(interval_ms) is not int or not 10 <= interval_ms <= 60000:
        raise ValueError('Pressure interval must be 10–60000 integer milliseconds')
    first = {r: sample for r in ('cpu', 'memory', 'io') if (sample := _sample(r))}
    if not first:
        return []
    time.sleep(interval_ms / 1000)
    rows = []
    for resource, (start, before) in first.items():
        second = _sample(resource)
        if second is None:
            continue
        end, after = second
        elapsed = (end - start) // 1000
        stalls = {}
        for kind in ('some', 'full'):
            if kind not in before or kind not in after:
                continue
            stall = after[kind] - before[kind]
            if elapsed <= 0 or not 0 <= stall <= elapsed:
                raise ValueError(f'Invalid {resource} {kind} pressure delta')
            stalls[kind] = stall
            rows.append(dict(resource=resource, kind=kind, stall_us=stall, elapsed_us=elapsed))
        if stalls.get('full', 0) > stalls.get('some', elapsed):
            raise ValueError(f'{resource} full pressure exceeds some pressure')
    return rows
