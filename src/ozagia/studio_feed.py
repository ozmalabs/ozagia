"""Publish one registered project's current work to a private local Studio file."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import time

from ozagia.config import state_path
from ozagia.core.outcomes.project_workspace import project_workspace
from ozagia.core.project_registry import active_registrations
from ozagia.core.outcomes import OutcomeStore
from ozagia.studio_watch import JournalWatch


def _registration(root: Path, project: str):
    matches = [r for r in active_registrations(root) if r.project_id == project]
    if len(matches) != 1:
        raise ValueError('project is not actively registered')
    return matches[0]


def _graph(root: Path, project: str, registration=None, *, worker_resources=None) -> dict:
    current = _registration(root, project)
    if registration is not None and current != registration:
        raise ValueError('project registration changed')
    row, = project_workspace((current,), project_id=project)['projects']
    if (row.get('error') or row.get('stale_snapshot') or not row.get('snapshot_consistent')
            or row['source']['journal_state'] == 'unavailable'):
        raise ValueError('project is unavailable or snapshot is stale')
    if _registration(root, project) != current:
        raise ValueError('project registration changed')
    nodes, edges, workers = {}, [], {}

    def node(kind, key, state, seq=None):
        # No prompts, names, free-form work titles or raw actor IDs cross the boundary.
        digest = hashlib.sha256(json.dumps([project, kind, key]).encode()).hexdigest()[:24]
        identity = f'{kind}:{digest}'
        nodes[identity] = {'id': identity, 'kind': kind, 'group': project,
                           'label': f'{kind.title()} {digest[:8]}', 'state': state}
        if seq is not None:
            nodes[identity]['seq'] = seq
        return identity

    def edge(source, target, kind):
        edges.append({'source': source, 'target': target, 'kind': kind})

    for intent in row['linked_intents']:
        iid = node('intent', intent['intent_id'], intent['state'], (intent.get('last_event') or {}).get('seq'))
        items = intent['current_revision_work']
        work = {item['work_id']: node('work', item['work_id'], item['state']) for item in items}
        for item in items:
            wid = work[item['work_id']]
            edge(iid, wid, 'contains')
            for dependency in item['depends_on']:
                if dependency in work:
                    edge(work[dependency], wid, 'depends')
            for attempt in item.get('attempts', []):
                if attempt.get('revision_current') is not True:
                    continue
                aid = node('attempt', attempt['attempt_id'], attempt['state'], attempt['last_seq'])
                edge(wid, aid, 'attempt')
                if attempt.get('worker_ref'):
                    workers.setdefault(attempt['worker_ref'], []).append(aid)
    for worker, attempts in workers.items():
        states = {nodes[aid]['state'] for aid in attempts}
        state = 'running' if 'running' in states else 'queued' if 'queued' in states else 'idle'
        key = node('worker', worker, state, max(nodes[aid]['seq'] for aid in attempts))
        nodes[key]['metrics'] = {
            'running': sum(nodes[aid]['state'] == 'running' for aid in attempts),
            'queued': sum(nodes[aid]['state'] == 'queued' for aid in attempts),
            'attempts': len(attempts),
        }
        if worker_resources is not None:
            # The callback receives only the already-projected visible node ID.
            try:
                resources = worker_resources(key)
            except Exception:
                resources = None
            if isinstance(resources, dict) and set(resources) == {
                    'thread_cpu_ns', 'process_peak_rss_bytes', 'gpu_memory_bytes',
                    'input_tokens', 'output_tokens'} and all(
                    value is None or type(value) is int and 0 <= value < 2**53
                    for value in resources.values()):
                nodes[key]['resources'] = dict(resources)
        for aid in attempts:
            edge(key, aid, 'assigned')
    return {'nodes': sorted(nodes.values(), key=lambda n: n['id']),
            'edges': sorted(edges, key=lambda e: (e['source'], e['target'], e['kind']))}


def trace_projection(project, trace):
    """Separate overview of an already authorized graph. Keep references and names local."""
    ids, nodes, edges = {}, [], []
    for key, node in trace.nodes.items():
        pin = json.dumps([project, node.kind, key, node.revision]).encode()
        digest = hashlib.sha256(pin).hexdigest()[:24]
        ids[key] = f'{node.kind}:{digest}'
        nodes.append(dict(id=ids[key], kind=node.kind, group=project,
                          label=f'{node.kind.title()} {digest[:8]}', state='pinned'))
    for links in trace.out.values():
        for link in links:
            edges.append(dict(source=ids[link.source.key], target=ids[link.target.key],
                              kind=link.kind, basis=link.basis))
    return dict(nodes=sorted(nodes, key=lambda n: n['id']),
                edges=sorted(edges, key=lambda e: (e['source'], e['target'], e['kind'], e['basis'])))


def workload_contract(snapshot: dict) -> dict:
    """Bind counts from an owner projection to its exact SDK candidate identity."""
    aperture = snapshot['aperture']
    if aperture['stale'] is not False:
        raise ValueError('unavailable workload')
    if sum('metrics' in node for node in snapshot['graph']['nodes']) > 4096:
        raise ValueError('too many workload records')
    return {'schema': 'ozma.graph-workload/v1', 'source': snapshot['source'],
            'apertureId': aperture['id'], 'scope': aperture['scope'],
            'generation': aperture['generation'], 'revision': snapshot['revision'],
            'required': ['workload-counts/v1'],
            'records': [{'id': node['id'], **node['metrics']} for node in snapshot['graph']['nodes']
                        if 'metrics' in node]}


def _replace(path: Path, content: bytes) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def publish(owner: str | Path, project_id: str, *, once: bool = False, interval: float = 2.0, watch: bool = False, resources: bool = False, worker_resources=None) -> Path:
    root = Path(owner).expanduser().resolve(strict=True)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', project_id):
        raise ValueError('invalid project ID')
    if not math.isfinite(interval) or interval < 0.1 or interval > 10:
        raise ValueError('expected an interval between 0.1 and 10 seconds')
    folder = state_path(root, 'studio')
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError('refusing symlinked publisher directory')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder / f'{project_id}.json'
    history = target.with_name(target.name + '.history')
    counter = folder / f'.{project_id}.revision'
    fd = os.open(folder / f'.{project_id}.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('publisher already running') from exc
        keep = False
        watcher = None
        try:
            history.unlink(missing_ok=True)
            revision = int(counter.read_text()) if counter.exists() else 0
            generation = revision + 1
            previous = None
            snapshots = []
            registration = _registration(root, project_id)
            if watch and not once:
                watcher = JournalWatch(OutcomeStore(registration.root, state_dir=registration.state_dir).journal,
                                       poll_interval=min(interval, 0.25))
            while True:
                if resources:
                    started = time.monotonic_ns()
                    cpu = time.process_time_ns()
                graph = _graph(root, project_id, registration, worker_resources=worker_resources)
                if _registration(root, project_id) != registration:
                    raise ValueError('project registration changed')
                if resources:
                    import resource
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    print(json.dumps({'measurement': 'publisher-projection',
                                      'elapsed_ns': time.monotonic_ns() - started,
                                      'process_cpu_ns': time.process_time_ns() - cpu,
                                      'publisher_peak_rss_bytes': peak * 1024 if sys.platform.startswith('linux') else None}),
                          file=sys.stderr, flush=True)
                if graph != previous:
                    revision += 1
                    if not 0 < revision < 2**53:
                        raise ValueError('invalid publisher revision')
                    data = {'source': 'ozagia.local', 'revision': revision, 'graph': graph,
                            'aperture': {'id': f'project:{project_id}', 'generation': generation,
                                         'scope': 'linked-current-work', 'omittedNodes': None,
                                         'omittedEdges': None, 'stale': False}}
                    raw = json.dumps(data, allow_nan=False, separators=(',', ':')).encode()
                    if len(raw) > 10 * 1024 * 1024:
                        raise ValueError('snapshot exceeds Studio size limit')
                    if not once:
                        snapshots.append(raw)
                        snapshots = snapshots[-32:]
                        while sum(map(len, snapshots)) + max(0, len(snapshots) - 1) > 10 * 1024 * 1024:
                            snapshots.pop(0)
                        _replace(history, b'\n'.join(snapshots))
                    _replace(counter, str(revision).encode())
                    _replace(target, raw)
                    previous = graph
                else:
                    # Renew the reader's freshness lease without inventing a graph revision.
                    os.utime(target, follow_symlinks=False)
                if once:
                    keep = True
                    return target
                if watcher is None:
                    time.sleep(interval)
                else:
                    try:
                        watcher.wait(interval)
                    finally:
                        if _registration(root, project_id) != registration:
                            raise ValueError('project registration changed')
        finally:
            if not keep:
                target.unlink(missing_ok=True)
                history.unlink(missing_ok=True)
            if watch and watcher is not None:
                watcher.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--project', required=True)
    parser.add_argument('--interval', type=float, default=2.0)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--resources', action='store_true', help='report publisher CPU, projection time and Linux peak RSS on stderr')
    parser.add_argument('--workload', action='store_true', help='print the revision-bound workload contract with --once')
    parser.add_argument('--watch', action='store_true', help='wake on OutcomeStore journal changes (with bounded polling fallback)')
    args = parser.parse_args(argv)
    if args.workload and not args.once:
        parser.error('--workload requires --once')
    def shutdown(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, shutdown)
    try:
        path = publish(args.root, args.project, once=args.once, interval=args.interval, watch=args.watch, resources=args.resources)
        if args.workload:
            print(json.dumps(workload_contract(json.loads(path.read_bytes()))))
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
