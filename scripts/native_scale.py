"""Synthetic scale probes for workspace paging, selected-file traversal and Pack comparisons."""
import json
import platform
import subprocess
import sys
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from ozagia.native_changes import Browser, Package
from ozagia.native_code import Snapshot, View, _walk
from ozagia.native_navigation import Workspace, MAX_FRAME_ROWS


def peak_rss_kib():
    if sys.platform != 'linux':
        return None
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def time_runs(operation):
    setup_peak = peak_rss_kib()
    samples = []
    for _ in range(100):
        start = perf_counter_ns()
        operation()
        samples.append(round((perf_counter_ns() - start) / 1000))
    return dict(runs=len(samples), first_ms=samples[0] / 1000,
                p95_ms=sorted(samples)[ceil(.95 * len(samples)) - 1] / 1000,
                setup_peak_rss_kib=setup_peak, peak_rss_kib=peak_rss_kib(), samples_us=samples)


def board():
    rows = [dict(id=f'work:{i}', label=f'Task {i}', detail='Planning', group=str(i % 3)) for i in range(10000)]
    view = dict(rows=rows, title='Scale', layout='board', searchable=True)
    ws = Workspace({'projects': lambda: view}, 'Fixture')

    def probe():
        page = ws.browse('projects')
        if (len(page['rows']) != MAX_FRAME_ROWS + 1 or page['rows'][0]['label'] != 'Task 0'
                or page['rows'][-1]['label'] != 'Next page'):
            raise RuntimeError('invalid board page')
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
        if (not result['limited'] or len(result['tree']) != 100
                or not 99 <= len(result['links']) <= 200 or result['tree'][0]['label'] != names[0]):
            raise RuntimeError('graph exceeded bound or lost coverage status')
    return time_runs(probe)


def changes():
    with TemporaryDirectory() as tmp:
        return compare_pages(Path(tmp))


def compare_pages(tmp):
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
            if len(rows) != 30 or any(
                r['resource_id'] != f'file:{i:04}.txt' or '-first\n' not in r['unified']
                or '+second\n' not in r['unified'] for i, r in enumerate(rows)
            ):
                raise RuntimeError('comparison mismatch')
        result = time_runs(probe)
        tail = list(repo.compare(base, offset=990, limit=30))
        if len(tail) != 10 or tail[-1]['resource_id'] != 'file:0999.txt':
            raise RuntimeError('tail mismatch')
        return result


CASES = {'board_10000': board, 'edges_100000': graph, 'changes_1000': changes}


def benchmark():
    report = dict(python=platform.python_version(), system=platform.system(), arch=platform.machine())
    for case in CASES:
        worker = subprocess.run([sys.executable, __file__, case], check=True, text=True,
                                stdout=subprocess.PIPE, timeout=180)
        report[case] = json.loads(worker.stdout)
    return report


if __name__ == '__main__':
    if len(sys.argv) == 1:
        print(json.dumps(benchmark(), indent=2))
    elif len(sys.argv) == 2 and sys.argv[1] in CASES:
        print(json.dumps(CASES[sys.argv[1]]()))
    else:
        raise SystemExit(f'usage: native_scale.py [{"|".join(CASES)}]')
