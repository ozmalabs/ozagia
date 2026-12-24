"""Measure synthetic recording publication to workspace updates under Qt."""
from contextlib import ExitStack, chdir
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic_ns
from types import SimpleNamespace

from ozagia.native_workspace import local_workspace, run_native


def frame(revision):
    nodes = [dict(id=f'{kind}:{i:024x}', group='demo', kind=kind, seq=1, state='running',
                  label='synthetic', detail='synthetic')
             for i, kind in enumerate(('intent', 'work', 'attempt', 'worker'))]
    edges = [dict(source=nodes[a]['id'], target=nodes[b]['id'], kind=kind)
             for a, b, kind in [(0, 1, 'contains'), (1, 2, 'attempt'), (3, 2, 'assigned')]]
    return json.dumps(dict(source='ozagia.local', revision=revision,
                           aperture=dict(id='project:demo', scope='linked-current-work',
                                         generation=1, stale=False, omittedNodes=0, omittedEdges=0),
                           graph=dict(nodes=nodes, edges=edges))) + '\n'


def measure():
    if os.getenv('OZAGIA_NATIVE_TEST') != '1':
        raise ValueError('requires Qt test mode')
    with ExitStack() as stack:
        stack.enter_context(chdir(stack.enter_context(TemporaryDirectory())))
        Path('sample.py').write_text('def price(): pass\n')
        feed = Path('feed')
        feed.write_text(frame(1))
        ws = local_workspace(stack, SimpleNamespace(root=None, pack=None, source=['sample.py'],
                                                   symbol=None, direction=None, baseline=None, recording=feed))
        ws.browse('code')
        for label in ('Worker timeline', 'Watch worker timeline'):
            ws.open(next(r['id'] for r in ws.current['rows'] if r['label'] == label))
        times = {}
        stop = Event()

        def publish():
            for revision in range(2, 102):
                if stop.wait(0.2):
                    return
                with feed.open('a') as out:
                    out.write(frame(revision))
                    times[revision] = monotonic_ns()

        seen = []
        original = ws.tick

        def record():
            result = original()
            if result is not None:
                current = ws.controllers['code'].controller
                if current.activity_refused:
                    raise RuntimeError('recording refused')
                seen.append((current.activity.revision, monotonic_ns()))
            return result

        ws.tick = record

        def actions():
            for _ in range(110):
                if seen and seen[-1][0] == 101:
                    yield 'render'
                    return
                yield 'wait-refresh'
            raise RuntimeError('timeline did not converge')

        thread = Thread(target=publish)
        thread.start()
        try:
            run_native(ws, keys=actions())
        finally:
            stop.set()
            thread.join()
        activity = ws.controllers['code'].controller.activity
        if [sample.revision for sample in activity.samples] != list(range(1, 102)):
            raise RuntimeError('lost observations')
        lag = [round((next(t for r, t in seen if r >= rev) - start) / 1e6, 3) for rev, start in times.items()]
        return dict(observed_through=[r for r, _ in seen], lag_ms=lag, p95_ms=sorted(lag)[94], max_ms=max(lag))


if __name__ == '__main__':
    print(json.dumps(measure(), indent=2))
