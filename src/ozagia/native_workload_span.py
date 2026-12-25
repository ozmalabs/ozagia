"""Opt in to one fixed Linux process accounting fixture with an explicit graph pin."""
import argparse
import json
import os
from pathlib import Path
import time
from uuid import uuid4

from .core.ozmaspan import SCHEMA, identifier, identity, validate
from .core.ozmaspan_hardware import SCHEMA as HARDWARE, measure, sample
from .core.ozmaspan_resource import SCHEMA as RESOURCE, resource


def _wchar():
    # Reading procfs affects rchar, so only sample the write side.
    for line in Path('/proc/self/io').read_text(encoding='ascii').splitlines():
        if line.startswith('wchar:'):
            return line.partition(':')[2].strip()
    raise ValueError('Missing Linux process wchar counter')


def _work(fd):
    block = bytes(range(256)) * 256
    for _ in range(1024):
        if os.pwrite(fd, block, 0) != len(block):
            raise OSError('Short synthetic write')
    return len(block) * 1024


def capture(*, graph, edge):
    """Run in a dedicated process. All input is observation metadata."""
    epoch = uuid4().hex
    device = 'self.' + epoch

    def event(name, purpose, parents=()):
        now = str(time.time_ns())
        return validate(dict(schema=SCHEMA, source='linux-self', epoch=epoch, id=name,
                             occurrence=epoch, attempt='memfd1', graph=graph, edge=edge,
                             actor='synthetic-memfd', direction='forward', purpose=purpose,
                             phase='completed', basis='observed', coverage='complete',
                             time_ns=now, observed_ns=now, predecessors=list(parents)))

    def counter(name, parents=()):
        start = time.monotonic_ns()
        value = _wchar()
        end = time.monotonic_ns()
        return sample(dict(schema=HARDWARE, observation=event(name, 'transport', parents),
                           device=device, port='wchar', pool=device, layer='linux.process.io',
                           flow='transmit', clock='linux.monotonic', counter_epoch=epoch,
                           monotonic_ns=str((start + end) // 2), uncertainty_ns=str((end - start + 1) // 2),
                           bytes=value, capacity_bps=None))

    if not hasattr(os, 'memfd_create'):
        raise OSError('Linux memfd support required')
    first = counter('before')
    graph = first['observation']['graph']
    if len(os.listdir('/proc/self/task')) != 1:
        raise ValueError('Run in a dedicated single-threaded process')
    fd = os.memfd_create('ozmaspan')
    try:
        start = time.monotonic_ns()
        cpu_start = time.process_time_ns()
        expected = _work(fd)
        cpu = time.process_time_ns() - cpu_start
        elapsed = time.monotonic_ns() - start
    finally:
        os.close(fd)
    last = counter('after', [identity(first['observation'])])
    reading = measure(first, last, max_interval_ns=5_000_000_000)
    if (reading.get('bytes') != expected or elapsed <= 0 or cpu < 0
            or len(os.listdir('/proc/self/task')) != 1):
        raise ValueError('Unverified process accounting window')
    gauge = None
    if cpu <= elapsed:
        gauge = resource(dict(schema=RESOURCE, device=device, metric='cpu.busy', unit='%',
                              observation=event('cpu', 'observation', [identity(last['observation'])]),
                              value=f'{100 * cpu / elapsed:.9f}', window_ns=str(elapsed)))
    return dict(workload='memfd-overwrite-v1', cpu_ns=str(cpu), elapsed_ns=str(elapsed),
                wchar_delta=str(expected), hardware=[first, last], gauge=gauge)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--run-synthetic', action='store_true', required=True)
    for key in ('owner', 'graph', 'revision', 'edge'):
        parser.add_argument('--' + key, type=identifier, required=True)
    args = parser.parse_args(argv)
    try:
        result = capture(graph=dict(owner=args.owner, id=args.graph, revision=args.revision), edge=args.edge)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
