"""Time a complete Qt board render and search round trip with synthetic rows."""
import json
import os
from time import perf_counter_ns

from ozagia.native_workspace import Workspace, run_native


def measure():
    if os.environ.get('OZAGIA_NATIVE_TEST') != '1' or os.environ.get('OZAGIA_NATIVE_TEST_PNG'):
        raise ValueError('enable Qt test mode without screenshot capture')
    rows = [dict(id=f'work:{i}', label=f'Task {i}', detail='Planning', group=str(i % 3)) for i in range(10000)]
    view = dict(rows=rows, title='Scale', layout='board', searchable=True)
    ws = Workspace({'projects': lambda: view}, 'Fixture')
    samples = {'first_board': [], 'board_and_search': [], 'search_callback_to_render': []}
    original = ws.search
    callback_at = None

    def timed_search(value):
        nonlocal callback_at
        callback_at = perf_counter_ns()
        return original(value)

    ws.search = timed_search
    for _ in range(100):
        for name in ('first_board', 'board_and_search'):
            start = perf_counter_ns()
            ws.browse('projects')
            search = name == 'board_and_search'
            keys = ['search:Task 9999', 'render'] if search else ['render']
            result = run_native(ws, keys=iter(keys))
            end = perf_counter_ns()
            if result['surface'] != 'qt' or result['generation'] != len(keys):
                raise RuntimeError('incomplete Qt transition')
            if search and [r['label'] for r in ws.current['rows']] != ['Task 9999']:
                raise RuntimeError('incorrect search result')
            samples[name].append(round((end - start) / 1000))
            if search:
                if not callback_at or callback_at < start:
                    raise RuntimeError('missing callback')
                samples['search_callback_to_render'].append(round((end - callback_at) / 1000))
            ws.home()
    return {name: dict(samples_us=times, p95_ms=sorted(times)[94] / 1000) for name, times in samples.items()}


if __name__ == '__main__':
    print(json.dumps(measure(), indent=2))
