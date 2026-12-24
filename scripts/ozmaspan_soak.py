"""Bounded multi-process replay test over synthetic hardware windows, no external I/O."""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import sqlite3

from ozagia.core.ozmaspan_hardware import SCHEMA, measure
from ozagia.core.ozmaspan_journal import Journal
from ozagia.core.ozmaspan import SCHEMA as BASE, identity


def window(producer, index):
    result = []
    for i in range(2):
        counter = index * 2 + i
        time = str(1800000000000000000 + counter * 1000000000)
        event = dict(schema=BASE, graph=dict(owner='lab', id='hardware', revision='r1'),
                     edge='link', source=f'producer{producer}', actor='device', epoch='boot',
                     id=f'e{counter}', occurrence=f'w{producer}.{index}', attempt='read',
                     direction='forward', purpose='transport', phase='completed', basis='observed',
                     time_ns=time, observed_ns=time, coverage='complete',
                     predecessors=[identity(result[0]['observation'])] if i else [])
        result.append(dict(schema=SCHEMA, device=f'device{producer}', port='eth', pool='shared',
                           flow='receive', layer='payload', clock='mono', counter_epoch='run',
                           bytes=str(counter * 125000), capacity_bps='1000000000',
                           monotonic_ns=str(counter * 1000000000), uncertainty_ns='5', observation=event))
    return result


def write(path, producer):
    journal = Journal(path)
    durations = []
    busy = 0

    def commit(batch):
        nonlocal busy
        for attempt in range(4):
            try:
                return journal.append_many('lab', 'owner', batch)
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or attempt == 3:
                    raise
                busy += 1
    for start in range(0, 512, 16):
        batch = [r for i in range(start, start + 16) for r in reversed(window(producer, i))]
        before = perf_counter()
        revisions = commit(batch)
        durations.append(perf_counter() - before)
        if commit(batch) != revisions:
            raise RuntimeError('Retry changed an arrival revision')
    return durations, busy


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / 'load.db'
        Journal.create(path, {'lab': 'owner'})
        start = perf_counter()
        with ProcessPoolExecutor(4, mp_context=get_context('spawn')) as pool:
            results = list(pool.map(write, [path] * 4, range(4)))
            durations = sorted(d for times, _ in results for d in times)
        elapsed = perf_counter() - start
        reopened = Journal(path)
        for producer in range(4):
            for i in range(512):
                records = reopened.records('lab', 'owner', f'w{producer}.{i}')
                if records != window(producer, i) or measure(*records, max_interval_ns=2000000000)['bps'] != 1000000:
                    raise RuntimeError('Lost sample or inconsistent reconstruction')
        try:
            reopened.append_many('lab', 'owner', window(4, 0))
        except ValueError as error:
            if 'limit' not in str(error):
                raise
        else:
            raise RuntimeError('Missing backpressure')
        print(json.dumps(dict(writers=4, observations=4096, retries=4096, windows=2048,
                              elapsed_s=elapsed, unique_per_s=4096 / elapsed, p95_batch_ms=1000 * durations[121],
                              busy_retries=sum(n for _, n in results), file_bytes=path.stat().st_size)))


if __name__ == '__main__':
    main()
