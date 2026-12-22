"""Disposable concurrent worker qualification; no provider, network or live project access."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
import resource
import sys

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.studio_feed import publish
from ozagia.studio_events import publish as events


async def exercise(root: Path, count: int, seconds: int = 0) -> dict:
    if not 8 <= count <= 512:
        raise ValueError('expected 8–512 workers')
    owners = []
    for i in range(8):
        project = root / f'fixture-{i}'
        project.mkdir()
        add_project(root, project.name, project.name, project)
        store = OutcomeStore(project)
        store.submit_intent('Disposable qualification', intent_id='fixture')
        store.link_project('fixture', project.name)
        owners.append((project.name, store, asyncio.Lock()))
    ready = asyncio.Queue()
    release = asyncio.Event()

    async def worker(i):
        _, store, lock = owners[i % len(owners)]
        async with lock:
            await asyncio.to_thread(store.add_work, 'fixture', 'Disposable work', work_id=f'w{i}')
            await asyncio.to_thread(store.start_attempt, 'fixture', f'w{i}', attempt_id=f'a{i}', worker_ref=f'fixture-worker-{i}')
        ready.put_nowait(i)
        await release.wait()
        async with lock:
            await asyncio.to_thread(store.finish_attempt, 'fixture', f'a{i}', 'failed', detail='intentional qualification fault')

    def observe(expected):
        started = time.perf_counter()
        paths = [publish(root, name, once=True) for name, _, _ in owners]
        graphs = [json.loads(p.read_bytes())['graph'] for p in paths]
        workers = [n for g in graphs for n in g['nodes'] if n['kind'] == 'worker']
        if len(workers) != count or sum(n['metrics']['running'] for n in workers) != expected:
            raise RuntimeError('worker projection mismatch')
        if any('fixture-worker-' in p.read_text() for p in paths):
            raise RuntimeError('private worker reference escaped')
        return {'workers': len(workers), 'running': expected, 'nodes': sum(len(g['nodes']) for g in graphs),
                'edges': sum(len(g['edges']) for g in graphs), 'projection_seconds': round(time.perf_counter()-started, 3)}

    revisions = {}
    def check_events():
        started_events = time.monotonic()
        for name, _, _ in owners:
            path = events(root, name, once=True)
            data = json.loads(path.read_bytes())
            nodes = data['graph']['nodes']
            if (data['revision'] <= revisions.get(name, 0) or not nodes or len(nodes) > 500
                    or len(data['graph']['edges']) != len(nodes)-1 or 'fixture-worker-' in path.read_text()):
                raise RuntimeError('event projection mismatch')
            # All records in this fixture belong to a single linked intent.
            offset = data['aperture']['omittedNodes']
            if any(n['seq'] != offset+i for i, n in enumerate(nodes, 1)):
                raise RuntimeError('event sequence gap')
            revisions[name] = data['revision']
        return round(time.monotonic()-started_events, 6)

    async with asyncio.TaskGroup() as tasks:
        for i in range(count):
            tasks.create_task(worker(i))
        for _ in range(count):
            await ready.get()
        active = observe(count)
        started = time.monotonic()
        rounds = 0
        samples = []
        interval = max(1, seconds / 240)
        while time.monotonic()-started < seconds:
            for _, store, _ in owners:
                store.add_work('fixture', 'Disposable observation', work_id=f'pulse-{rounds}')
            events_seconds = check_events()
            projection = observe(count)
            samples.append({'seconds': round(time.monotonic()-started, 2),
                            'event_projection_seconds': events_seconds,
                            'running': projection['running'],
                            'projection_seconds': projection['projection_seconds'],
                            'peak_rss_native_units': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss})
            rounds += 1
            await asyncio.sleep(min(interval, max(0, seconds-(time.monotonic()-started))))
        elapsed = time.monotonic()-started
        release.set()
    check_events()
    return {'fixture': 'disposable asyncio workers, eight isolated journals', 'active': active,
            'synthetic': True, 'projects': len(owners), 'elapsed_seconds': round(elapsed, 3),
            'peak_rss_unit': 'KiB' if sys.platform.startswith('linux') else 'bytes' if sys.platform == 'darwin' else 'native',
            'seconds': seconds, 'rounds': rounds, 'samples': samples, 'finished': observe(0)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, default=200)
    parser.add_argument('--seconds', type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.seconds <= 86400:
        parser.error('expected 0–86400 seconds')
    if os.environ.get('OZAGIA_STATE_DIR'):
        parser.error('unset OZAGIA_STATE_DIR for isolated qualification')
    with tempfile.TemporaryDirectory(prefix='ozagia-qualification-') as folder:
        print(json.dumps(asyncio.run(asyncio.wait_for(exercise(Path(folder), args.workers, args.seconds), 240+args.seconds))))
