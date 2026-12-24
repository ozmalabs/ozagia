"""Synthetic scale probes for workspace paging, selected-file traversal and Pack comparisons."""
import json
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from ozagia.native_changes import Browser, Package
from ozagia.native_code import Snapshot, View, _walk
from ozagia.native_navigation import Workspace, MAX_FRAME_ROWS


def time_runs(operation, n=100):
    samples = []
    for _ in range(n):
        start = perf_counter_ns()
        operation()
        samples.append((perf_counter_ns() - start) / 1e6)
    return {'runs': n, 'p95_ms': round(sorted(samples)[ceil(.95 * n) - 1], 3)}


def board():
    rows = [dict(id=f'work:{i}', label=f'Task {i}', detail='Planning', group=str(i % 3)) for i in range(10000)]
    view = dict(rows=rows, title='Scale', layout='board', searchable=True)
    ws = Workspace({'projects': lambda: view}, 'Fixture')

    def probe():
        page = ws.browse('projects')
        if len(page['rows']) > MAX_FRAME_ROWS + 1:
            raise RuntimeError('unbounded board')
        result = ws.search('task 9999')
        if [r['label'] for r in result['rows']] != ['Task 9999']:
            raise RuntimeError('filtered row missing')
        ws.home()
    return time_runs(probe)


def graph():
    names = [f'module.py::item{i}' for i in range(10000)]
    index = dict(nodes={key: dict(file='module.py', line=i+1, qualname=key, kind_detail='function')
                        for i, key in enumerate(names)},
                 edges=[dict(src=key, tgt=names[(i * 10 + d) % len(names)], resolution='synthetic',
                             confidence=1, count=1)
                        for i, key in enumerate(names) for d in range(1, 11)])
    snapshot = Snapshot({}, lambda _: None)
    request = View('fixture', 'graph', names[0], budget=100, direction='dependencies')

    def probe():
        result = _walk(request, index, snapshot)
        if not result['limited'] or len(result['tree']) != 100 or len(result['links']) > 200:
            raise RuntimeError('graph exceeded bound or lost coverage status')
    return time_runs(probe)


def changes(tmp):
    path = tmp / 'scale.ozma'
    with Package.create(path) as pack:
        with pack.workspace(expected=pack.head) as batch:
            for n in range(1000):
                batch.put(f'file:{n:04}.txt', b'first\n')
        base = pack.head
        with pack.workspace(expected=base) as batch:
            for n in range(1000):
                batch.put(f'file:{n:04}.txt', b'second\n')
        repo = Browser.pin(pack)

        def probe():
            rows = list(repo.compare(base, limit=30))
            if len(rows) != 30 or any('+second\n' not in r['unified'] for r in rows):
                raise RuntimeError('comparison mismatch')
        tail = list(repo.compare(base, offset=990, limit=30))
        if len(tail) != 10 or tail[-1]['resource_id'] != 'file:0999.txt':
            raise RuntimeError('tail mismatch')
        return time_runs(probe)


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        print(json.dumps(dict(board_10000=board(), edges_100000=graph(), changes_1000=changes(Path(tmp))), indent=2))
