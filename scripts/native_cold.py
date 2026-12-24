"""Fresh Python to first active Qt render. Run under xvfb-run on Linux."""
import json
import os
import platform
import subprocess
import sys
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

CASES = {
    'registry': ('--root', '.'),
    'local_board': ('--root', '.', '--project', 'atlas', '--section', 'projects'),
    'demo_board': ('--demo', '--section', 'projects'),
}

# Keep parent-only dependencies and fixture construction out of interpreter startup.
WORKER = '''
import resource, time
from ozagia import native_workspace as app
render = app.run_native
def first_frame(ws):
    result = render(ws, keys=iter(['render']))
    end = time.perf_counter_ns()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if result['surface'] != 'qt' or result['generation'] != 1 or not result['focus']:
        raise RuntimeError('missing first Qt frame')
    page = ws.current
    labels = [r['label'] for r in page['rows']]
    if page.get('layout') == 'board':
        case = 'local_board' if 'Prepare handbook' in labels else 'demo_board'
        if case == 'demo_board' and 'Review installation instructions' not in labels:
            raise RuntimeError('missing demo tasks')
    elif labels == ['Atlas · atlas']:
        case = 'registry'
    else:
        raise RuntimeError('unexpected registry')
    print(case, end, peak)
app.run_native = first_frame
app.main()
'''


def seed(root):
    from ozagia.core.outcomes import OutcomeStore
    from ozagia.core.project_registry import add_project

    project = root / 'atlas'
    project.mkdir()
    add_project(root, 'atlas', 'Atlas', project)
    store = OutcomeStore(project)
    store.submit_intent('Publish handbook', intent_id='goal')
    store.link_project('goal', 'atlas', link_id='local')
    store.add_work('goal', 'Prepare handbook', work_id='prepare', project_ref='atlas',
                   project_link_id='local')


def launch(root, case):
    env = dict(os.environ, OZAGIA_NATIVE_TEST='1', QT_QPA_PLATFORM='xcb', PYTHONHASHSEED='0')
    env.pop('OZAGIA_NATIVE_TEST_PNG', None)
    command = [sys.executable, '-c', WORKER, *CASES[case]]
    start = perf_counter_ns()
    child = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=30)
    if child.returncode:
        raise RuntimeError(f'{case} failed with status {child.returncode}: {child.stderr}')
    observed, end, peak = child.stdout.split()
    elapsed = int(end) - start
    if observed != case or elapsed <= 0 or int(peak) <= 0:
        raise RuntimeError('invalid startup measurement')
    return {'elapsed_ns': elapsed, 'peak_rss_kib': int(peak)}


def summarize(samples):
    times = sorted(s['elapsed_ns'] for s in samples)
    peaks = sorted(s['peak_rss_kib'] for s in samples)
    rank = ceil(.95 * len(samples)) - 1
    return dict(p95_ms=round(times[rank] / 1e6, 3), p95_peak_rss_kib=peaks[rank],
                max_peak_rss_kib=peaks[-1], samples=samples)


def measure(repeats, *, case=None):
    if any(os.getenv(key) for key in ('OZAGIA_STATE_DIR', 'OZAGIA_ROOT', 'OZAGIA_CONFIG')):
        raise ValueError('unset Ozagia project and state overrides before creating fixtures')
    from ozagia.native_host import SDK

    samples = {key: [] for key in (CASES if case is None else (case,))}
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        if case != 'demo_board':
            seed(root)
        for _ in range(repeats):
            for key in samples:
                samples[key].append(launch(root, key))
    return dict(repeats=repeats, python=platform.python_version(), machine=platform.machine(),
                sdk=SDK, cases={key: summarize(rows) for key, rows in samples.items()})


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats', type=int, default=100)
    parser.add_argument('--case', choices=CASES, help='measure only this case')
    args = parser.parse_args()
    if args.repeats < 1 or sys.platform != 'linux' or not os.getenv('DISPLAY'):
        parser.error('requires positive repeats and a Linux X display (use xvfb-run -a)')
    print(json.dumps(measure(args.repeats, case=args.case), indent=2))
