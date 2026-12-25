"""Read two local Linux interface counters, with explicit graph identity and no exporter."""
import argparse
import json
from pathlib import Path
import time
from uuid import uuid4

from .core.ozmaspan import SCHEMA, identifier, identity
from .core.ozmaspan_hardware import SCHEMA as HARDWARE, measure, sample


def capture(interface, *, graph, edge, device, pool, flow, interval_ms, root=Path('/sys/class/net')):
    port = root / identifier(interface)
    if flow not in ('transmit', 'receive') or type(interval_ms) is not int or not 10 <= interval_ms <= 60000:
        raise ValueError('Invalid flow or interval')
    counter = port / 'statistics' / ('rx_bytes' if flow == 'receive' else 'tx_bytes')
    epoch = uuid4().hex
    result = []
    for i in (1, 2):
        if i == 2:
            time.sleep(interval_ms / 1000)
        def generation():
            if (port / 'operstate').read_text().strip() != 'up':
                raise ValueError('Link unavailable')
            return ':'.join((port / field).read_text().strip() for field in ('ifindex', 'carrier_changes'))
        current = generation()
        start = time.monotonic_ns()
        value = counter.read_text().strip()
        end = time.monotonic_ns()
        now = str(time.time_ns())
        if current != generation():
            raise ValueError('Interface changed during read')
        event = dict(schema=SCHEMA, source='linux-netdev', epoch=epoch, id=f'r{i}', occurrence=epoch,
                     attempt='window1', graph=graph, edge=edge, actor='device', direction='forward',
                     purpose='transport', phase='completed', basis='observed', coverage='complete',
                     time_ns=now, observed_ns=now, predecessors=[identity(result[0]['observation'])] if result else [])
        result.append(sample(dict(schema=HARDWARE, observation=event, device=device, port=interface,
                                  pool=pool, layer='linux.netdev', flow=flow, clock='linux.monotonic',
                                  counter_epoch=current, monotonic_ns=str((start + end) // 2),
                                  uncertainty_ns=str((end - start + 1) // 2), bytes=value, capacity_bps=None)))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('interface', 'device', 'pool', 'owner', 'graph', 'revision', 'edge'):
        parser.add_argument('--' + key, required=True, type=identifier)
    parser.add_argument('--flow', choices=('transmit', 'receive'), required=True)
    parser.add_argument('--interval-ms', type=int, default=1000)
    parser.add_argument('--capture', type=Path)
    args = parser.parse_args(argv)
    try:
        rows = capture(args.interface, graph=dict(owner=args.owner, id=args.graph, revision=args.revision),
                       edge=args.edge, device=args.device, pool=args.pool, flow=args.flow, interval_ms=args.interval_ms)
        reading = measure(*rows, max_interval_ns=args.interval_ms * 2000000)
        if args.capture:
            with open(args.capture, 'x', opener=private) as stream:
                json.dump(rows, stream)
        print(json.dumps(reading, default=float))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


def private(path, flags):
    import os
    return os.open(path, flags, 0o600)


if __name__ == '__main__':
    main()
