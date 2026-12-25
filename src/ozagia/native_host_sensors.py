"""Explicit local aggregate CPU occupancy and available memory; no process data."""
import argparse
import json
from pathlib import Path
import time
from uuid import uuid4

from .core.ozmaspan import SCHEMA, identifier
from .core.ozmaspan_resource import SCHEMA as GAUGE, resource
from .native_hardware import private


def ticks(root):
    with (root / 'stat').open() as f:
        fields = f.readline().split()
    if len(fields) < 9 or fields[0] != 'cpu':
        raise ValueError('Missing aggregate CPU')
    values = tuple(map(int, fields[1:9]))
    if min(values) < 0:
        raise ValueError('Invalid CPU counters')
    return values


def capture(device, graph, edge, interval_ms, *, root=Path('/proc')):
    if type(interval_ms) is not int or not 100 <= interval_ms <= 60000:
        raise ValueError('Invalid sampling interval')
    epoch = uuid4().hex
    before = ticks(root)
    start = time.monotonic_ns()
    time.sleep(interval_ms / 1000)
    after = ticks(root)
    elapsed = time.monotonic_ns() - start
    delta = [b - a for a, b in zip(before, after)]
    total = sum(delta)
    if min(delta) < 0 or not total or not 0 < elapsed <= interval_ms * 2000000:
        raise ValueError('Discontinuous or stale CPU window')
    rows = []

    def add(metric, value, unit, window=None):
        now = str(time.time_ns())
        event = dict(schema=SCHEMA, graph=graph, edge=edge, source='linux-host', epoch=epoch,
                     occurrence=epoch, attempt='read', id=metric, actor='device', direction='forward',
                     purpose='observation', phase='completed', basis='observed', coverage='complete',
                     time_ns=now, observed_ns=now, predecessors=[])
        rows.append(resource(dict(schema=GAUGE, device=device, metric=metric, value=value,
                                  unit=unit, window_ns=window, observation=event)))

    # Guest ticks are included in user/nice already. Exclude idle, iowait and stolen time.
    busy = total - delta[3] - delta[4] - delta[7]
    add('cpu.busy', f'{100 * busy / total:.6f}', '%', str(elapsed))
    with (root / 'meminfo').open() as f:
        for line in f:
            if line.startswith('MemAvailable:'):
                _, value, unit = line.split()
                if unit != 'kB':
                    raise ValueError('Unknown memory unit')
                add('memory.available', str(int(value) * 1024), 'By')
                break
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('device', 'owner', 'graph', 'revision', 'edge'):
        parser.add_argument('--' + name, required=True, type=identifier)
    parser.add_argument('--interval-ms', type=int, default=1000)
    parser.add_argument('--capture', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        rows = capture(args.device, dict(owner=args.owner, id=args.graph, revision=args.revision),
                       args.edge, args.interval_ms)
        with open(args.capture, 'x', opener=private) as stream:
            json.dump(rows, stream)
        for row in rows:
            print(row['metric'], row['value'], row['unit'])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
