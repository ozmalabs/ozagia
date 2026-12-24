"""Measure read, decode and line indexing of one explicitly selected local UTF-8 file."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from time import perf_counter_ns, time_ns
from uuid import uuid4

from .core.journeys import Journey
from .core.ozmaspan import SCHEMA, identity
from .core.performance_inquiry import QUESTION, SCHEMA as INQUIRY, inquire
from .native_hardware import private
from .native_ozmaspan import unique


def graph():
    states = ['selected', 'loaded', 'decoded', 'indexed']
    return Journey(dict(type='user_journey.v1', id='open_text', title='Read and index local text', entry='selected',
        actors=[dict(id='reader', kind='service', role='Local text reader')],
        nodes=[dict(id=k, label=k, outcome='success' if k == 'indexed' else 'step') for k in states],
        edges=[dict(id=k, source=states[i], target=states[i+1], actor='reader', action=k, expected=states[i+1])
               for i, k in enumerate(('read', 'decode', 'index'))]))


def probe(path, environment):
    journey = graph()
    epoch = uuid4().hex
    at = time_ns()
    limit = 4 * 1024**2
    if not path.is_file() or path.is_symlink():
        raise ValueError('Expected a regular file')
    ticks = [perf_counter_ns()]
    with open(path, 'rb', opener=lambda p, f: os.open(p, f | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('Invalid file')
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    ticks.append(perf_counter_ns())
    if len(data) != info.st_size or info.st_mtime_ns != after.st_mtime_ns or info.st_ctime_ns != after.st_ctime_ns:
        raise ValueError('File changed during read')
    text = data.decode('utf-8')
    ticks.append(perf_counter_ns())
    text.splitlines()
    ticks.append(perf_counter_ns())
    events, intervals = [], []
    for i, edge in enumerate(('read', 'decode', 'index')):
        e = dict(schema=SCHEMA, graph=dict(owner='local', id=journey.id, revision=journey.revision),
                 edge=edge, actor='reader', direction='forward', purpose='execution', phase='completed',
                 basis='observed', coverage='complete', source='text-reader', epoch=epoch, id=edge,
                 occurrence=epoch, attempt='open', time_ns=str(at + ticks[i+1] - ticks[0]), observed_ns=str(time_ns()),
                 predecessors=[identity(events[-1])] if events else [])
        events.append(e)
        intervals.append(dict(key=identity(e), start_ns=ticks[i], end_ns=ticks[i+1], kind='io' if not i else 'other'))
    return dict(workload='text-' + sha256(data).hexdigest(), environment=environment, actor='reader', at_ns=at,
                pins={'reader': 'v1'}, finalized=True, events=events, intervals=intervals)


def capture(path, environment, history, *, target_ns=None):
    window = probe(path, environment)
    earlier = []
    if history is not None:
        if history.is_symlink() or not history.is_file() or history.stat().st_size > 1024**2:
            raise ValueError('Invalid history file')
        with history.open('rb') as f:
            raw = f.read(1024**2 + 1)
        if len(raw) > 1024**2:
            raise ValueError('Oversized history')
        previous = json.loads(raw.decode(), object_pairs_hook=unique)
        inquire(previous)
        earlier = [*previous['history'], previous['current']][-64:]
    request = dict(schema=INQUIRY, question=QUESTION, owner='local', journey=graph().document(), current=window,
                   history=earlier, changes=[], pressure=[], target_ns=target_ns, tolerance_pct=20)
    inquire(request)
    return request


def save(request, destination: Path):
    # Never overwrite an existing file, including input or prior evidence.
    with open(destination, 'x', opener=private) as stream:
        json.dump(request, stream)
