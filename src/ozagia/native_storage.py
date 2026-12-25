"""Sample one Linux block device through sysfs, without issuing device I/O."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import time
from uuid import uuid4

from .core.ozmaspan import SCHEMA, identifier, identity
from .core.ozmaspan_hardware import SCHEMA as HARDWARE, measure, number, sample
from .native_hardware import private

SYSFS = Path('/sys/class/block')


def _generation(port):
    major, minor = (port / 'dev').read_text().strip().split(':')
    seq = number((port / 'diskseq').read_text().strip())
    if not seq:
        raise ValueError('Missing device generation')
    return f'{number(major)}:{number(minor)}:{seq}:{port.stat().st_ino}'


def _window(block, *, graph, edge, device, pool, flow, interval_ms, root=None):
    port = (SYSFS if root is None else root) / identifier(block)
    if flow not in ('read', 'write') or type(interval_ms) is not int or not 10 <= interval_ms <= 60000:
        raise ValueError('Invalid flow or interval')
    offset = 0 if flow == 'read' else 4
    epoch = uuid4().hex
    rows, stats = [], []
    for i in (1, 2):
        if i == 2:
            time.sleep(interval_ms / 1000)
        generation = _generation(port)
        start = time.monotonic_ns()
        raw = (port / 'stat').read_text()
        end = time.monotonic_ns()
        now = str(time.time_ns())
        if generation != _generation(port):
            raise ValueError('Block device changed during read')
        fields = tuple(map(number, raw.split()))
        if len(fields) not in (11, 15, 17):
            raise ValueError('Unsupported block stat layout')
        # A completion reset can reveal a discontinuity even if sectors caught up.
        if stats and fields[offset] < stats[0][offset]:
            generation += ':reset'
        event = dict(schema=SCHEMA, source='linux-block', epoch=epoch, id=f'r{i}', occurrence=epoch,
                     attempt='window1', graph=graph, edge=edge, actor='device', direction='forward',
                     purpose='transport', phase='completed', basis='observed', coverage='complete',
                     time_ns=now, observed_ns=now, predecessors=[identity(rows[0]['observation'])] if rows else [])
        rows.append(sample(dict(schema=HARDWARE, observation=event, device=device, port=block,
                                pool=pool, layer='linux.block', flow='receive' if offset == 0 else 'transmit',
                                clock='linux.monotonic', counter_epoch=generation,
                                monotonic_ns=str((start + end) // 2), uncertainty_ns=str((end - start + 1) // 2),
                                bytes=str(fields[offset + 2] * 512), capacity_bps=None)))
        stats.append(fields)
    return rows, stats, offset


def capture(block, **kwargs):
    """Return two linked hardware/1 samples, suitable for measure() or replay."""
    return _window(block, **kwargs)[0]


def _diagnostics(first, last, offset, elapsed_ns):
    operations = last[offset] - first[offset]
    duration = last[offset + 3] - first[offset + 3]
    weighted = last[10] - first[10]
    return dict(iops=Fraction(operations * 10**9, elapsed_ns),
                await_ms=Fraction(duration, operations) if operations and duration >= 0 else None,
                device_avg_queue_depth=Fraction(weighted * 10**6, elapsed_ns) if weighted >= 0 else None,
                device_in_flight=last[8])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('block', 'device', 'pool', 'owner', 'graph', 'revision', 'edge'):
        parser.add_argument('--' + key, required=True, type=identifier)
    parser.add_argument('--flow', choices=('read', 'write'), required=True)
    parser.add_argument('--interval-ms', type=int, default=1000)
    parser.add_argument('--diagnostics', action='store_true')
    parser.add_argument('--capture', type=Path)
    args = parser.parse_args(argv)
    try:
        rows, stats, offset = _window(args.block, graph=dict(owner=args.owner, id=args.graph, revision=args.revision),
                                      edge=args.edge, device=args.device, pool=args.pool, flow=args.flow,
                                      interval_ms=args.interval_ms)
        reading = measure(*rows, max_interval_ns=args.interval_ms * 2000000)
        if args.diagnostics and reading['status'] == 'measured':
            reading['diagnostics'] = _diagnostics(*stats, offset, reading['elapsed_ns'])
        if args.capture:
            with open(args.capture, 'x', opener=private) as stream:
                json.dump(rows, stream)
        print(json.dumps(reading, default=float))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
