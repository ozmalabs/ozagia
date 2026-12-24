"""Disposable OutcomeStore -> feed subprocess -> watched Qt window grab."""

import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack, chdir, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.native_workspace import local_workspace, run_native


@contextmanager
def producer(owner, socket):
    command = [sys.executable, '-m', 'ozagia.native_feed_server', '--root', str(owner),
               '--project', 'demo', '--socket', str(socket), '--interval', '0.1']
    with subprocess.Popen(command, stdout=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + 5
            while not socket.is_socket():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError('producer failed to start')
                time.sleep(0.01)
            yield
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
        if process.returncode or socket.exists():
            raise RuntimeError('producer shutdown failed')


def render(ws, revision, publish=None):
    def keys():
        nonlocal start, written, record
        if publish:
            start = time.monotonic_ns()
            record = publish()['record']
            written = time.monotonic_ns()
        yield 'wait-refresh'
        yield 'render'

    start = written = record = None
    result = run_native(ws, keys=keys())
    end = time.monotonic_ns()
    controller = ws.controllers['code'].controller
    activity = controller.activity
    if (result['surface'] != 'qt' or result['generation'] != 2 or controller.activity_refused
            or activity.revision != revision or f'through r{revision} ·' not in ws.current['title']
            or 'private' in str(ws.current)):
        raise RuntimeError(f'incorrect Qt timeline at r{revision}: {ws.current["title"]}')
    if not publish:
        if activity.samples:
            raise RuntimeError('expected empty baseline')
        return
    sample = activity.samples[-1]
    if not any(f'r{revision} · {sample.worker} · {sample.worker_state}' in row['label']
               and row['detail'].endswith(f'journal sequence {sample.seq}') for row in ws.current['rows'][:12]):
        raise RuntimeError(f'newest assignment missing from presentation at r{revision}')
    expected = ('running', 'running') if revision % 2 == 0 else ('terminal', 'idle')
    if (sample.revision != revision or sample.seq != record['seq']
            or (sample.state, sample.worker_state) != expected
            or sum(s.revision == revision for s in activity.samples) != revision // 2):
        raise RuntimeError(f'assignment mismatch at r{revision}')
    return dict(revision=revision, journal_seq=sample.seq, worker=sample.worker_state,
                total_ms=(end - start) / 1e6, after_write_ms=(end - written) / 1e6)


def measure():
    if os.getenv('OZAGIA_NATIVE_TEST') != '1' or os.getenv('OZAGIA_NATIVE_TEST_PNG'):
        raise ValueError('requires Qt test mode without PNG output')
    with ExitStack() as stack:
        owner = Path(stack.enter_context(TemporaryDirectory())).resolve()
        stack.enter_context(chdir(owner))
        project = owner / 'project'
        project.mkdir()
        add_project(owner, 'demo', 'Demo', project)
        store = OutcomeStore(project)
        store.submit_intent('private prompt', intent_id='private-intent')
        store.link_project('private-intent', 'demo')
        for i in range(50):
            store.add_work('private-intent', 'private title', work_id=f'work-{i}')
        socket = owner / 'feed'
        stack.enter_context(producer(owner, socket))
        (owner / 'example.py').write_text('def price(): return 10\n')
        args = SimpleNamespace(root=owner, project='demo', source=['example.py'], worker_feed=socket,
                               feed_project='demo', agent_service=None, pack=None, recording=None,
                               symbol=None, direction=None, baseline=None)
        ws = local_workspace(stack, args)
        ws.browse('code')
        for label in ('Worker timeline', 'Watch worker timeline'):
            ws.open(next(row['id'] for row in ws.current['rows'] if row['label'] == label))
        render(ws, 1)
        samples = []
        for i in range(50):
            def start(i=i):
                return store.start_attempt('private-intent', f'work-{i}', attempt_id=f'try-{i}',
                                           worker_ref='private worker')

            def finish(i=i):
                return store.finish_attempt('private-intent', f'try-{i}', 'failed', detail='private fault')

            samples.append(render(ws, 2 * i + 2, start))
            samples.append(render(ws, 2 * i + 3, finish))

    def summary(field):
        values = sorted(row[field] for row in samples)
        return dict(p50=values[49], p95=values[94], maximum=values[-1])

    return dict(rounds=len(samples), total_ms=summary('total_ms'),
                after_write_ms=summary('after_write_ms'), samples=samples)


if __name__ == '__main__':
    print(json.dumps(measure(), indent=2))
