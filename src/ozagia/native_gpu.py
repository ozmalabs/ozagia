"""Observe one explicitly selected local NVIDIA GPU once, without generating load."""
import argparse
import json
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from .core.ozmaspan import SCHEMA, identifier, validate
from .core.ozmaspan_resource import SCHEMA as RESOURCE, resource
from .native_hardware import private


SENSORS = (
    ('utilization.gpu', 'gpu.busy', '%'),
    ('utilization.memory', 'gpu.memory_busy', '%'),
    ('power.draw', 'power.draw', 'W'),
    ('temperature.gpu', 'temperature', 'Cel'),
)


def read(index, event):
    """Return available readings under the capture-local alias gpu0."""
    if type(index) is not int or not 0 <= index < 2**31:
        raise ValueError('Expected a nonnegative GPU index')
    event = validate(event)
    if (event['purpose'], event['phase'], event['basis']) != ('observation', 'completed', 'observed'):
        raise ValueError('Expected a completed sensor observation')
    fields = ','.join(field for field, _, _ in SENSORS)
    try:
        result = subprocess.run(
            ['nvidia-smi', f'--id={index}', '--query-gpu=' + fields, '--format=csv,noheader,nounits'],
            check=True, timeout=5, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='ascii',
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError('GPU sensor query unavailable') from None
    now = str(time.time_ns())
    lines = result.stdout.splitlines()
    if len(lines) != 1 or lines[0].count(',') != len(SENSORS) - 1:
        raise ValueError('Expected one GPU sensor row')
    rows = []
    for (_, metric, unit), field in zip(SENSORS, lines[0].split(','), strict=True):
        value = field.strip()
        if value.strip('[]').lower() in ('', 'n/a', 'not supported', 'not available', 'unknown error'):
            continue
        observation = dict(event, id=event['id'] + '.' + metric, time_ns=now, observed_ns=now)
        rows.append(resource(dict(schema=RESOURCE, observation=observation,
                                  device='gpu0', metric=metric, value=value, unit=unit, window_ns=None)))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('owner', 'graph', 'revision', 'edge'):
        parser.add_argument('--' + key, required=True, type=identifier)
    parser.add_argument('--index', '--device-index', required=True, type=int)
    parser.add_argument('--capture', type=Path, help='new private JSON file')
    args = parser.parse_args(argv)
    epoch = uuid4().hex
    now = str(time.time_ns())
    event = dict(schema=SCHEMA, source='nvidia-smi', epoch=epoch, id='read', occurrence=epoch,
                 attempt='sample1', graph=dict(owner=args.owner, id=args.graph, revision=args.revision),
                 edge=args.edge, actor='device', direction='forward', purpose='observation',
                 phase='completed', basis='observed', coverage='partial', time_ns=now, observed_ns=now,
                 predecessors=[])
    try:
        rows = read(args.index, event)
        if not rows:
            parser.error('no GPU sensors available')
        if args.capture:
            with open(args.capture, 'x', opener=private) as stream:
                json.dump(rows, stream)
        print(json.dumps({row['metric']: [row['value'], row['unit']] for row in rows}))
    except (ValueError, OSError):
        parser.error('could not read GPU sensors or create private capture')


if __name__ == '__main__':
    main()
