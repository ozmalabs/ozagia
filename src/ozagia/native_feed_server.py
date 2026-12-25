"""Stream one registered project's scoped Studio snapshots to local Linux readers."""

import argparse
import json
import os
import secrets
import signal
import socket
from contextlib import contextmanager
from pathlib import Path
from select import select
from threading import Event
from time import monotonic, sleep

from . import studio_feed
from .core.outcomes import OutcomeStore
from .core.outcomes.store import _file_key
from .native_code_capture import read_activity
from .native_feed import _CREDENTIALS, MAX_LINE, MAX_SAMPLES, Feed

MAX_READERS = 8


@contextmanager
def _listener(feed):
    # Pin the existing private parent even if an ancestor is renamed during service.
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open('/', flags)
    try:
        for part in feed.path.parts[1:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        parent = os.fstat(directory)
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o077 or not feed.path.name:
            raise PermissionError('expected a private socket directory')
        name = feed.path.name
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            # Linux copies the socket mode at bind. Never unlink a pre-existing name.
            os.fchmod(listener.fileno(), 0o600)
            listener.bind(f'/proc/self/fd/{directory}/{name}')
            bound = os.stat(name, dir_fd=directory, follow_symlinks=False)
            try:
                listener.setblocking(False)
                listener.listen(MAX_READERS)
                yield listener, bound
            finally:
                try:
                    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if os.path.samestat(current, bound):
                        os.unlink(name, dir_fd=directory)
                except FileNotFoundError:
                    pass
    finally:
        os.close(directory)


def _snapshot(project, generation, revision, graph):
    doc = {'source': 'ozagia.local', 'revision': revision, 'graph': graph,
           'aperture': {'id': f'project:{project}', 'generation': generation,
                        'scope': 'linked-current-work', 'omittedNodes': None,
                        'omittedEdges': None, 'stale': False}}
    line = json.dumps(doc, allow_nan=False, separators=(',', ':')).encode()
    if len(line) > MAX_LINE or len(read_activity(line.decode()).samples) > MAX_SAMPLES:
        raise ValueError('snapshot exceeds local feed limits')
    return line + b'\n'


def _accept(listener, readers):
    # Input (including EOF) ends a receive-only subscription.
    for peer in select(list(readers), [], [], 0)[0]:
        peer.close()
        del readers[peer]
    for _ in range(MAX_READERS):
        try:
            peer, _ = listener.accept()
        except BlockingIOError:
            break
        try:
            creds = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _CREDENTIALS.size)
            if _CREDENTIALS.unpack(creds)[1] == os.geteuid() and len(readers) < MAX_READERS:
                peer.setblocking(False)
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, MAX_LINE + 1)
                readers[peer] = 0
        finally:
            if peer not in readers:
                peer.close()


def serve(owner, feed: Feed, *, interval=0.2, stop=None):
    if not 0.1 <= interval <= 10:
        raise ValueError('expected an interval between 0.1 and 10 seconds')
    root = Path(owner).expanduser().resolve(strict=True)
    registration = studio_feed._registration(root, feed.project)
    journal = OutcomeStore(registration.root, state_dir=registration.state_dir).journal
    projected_key = None
    refresh = 0
    generation = secrets.randbelow(2**53 - 1) + 1
    stop = Event() if stop is None else stop
    previous = None
    revision = 0
    readers = {}
    with _listener(feed) as (listener, bound):
        try:
            while not stop.is_set():
                _accept(listener, readers)
                if studio_feed._registration(root, feed.project) != registration:
                    raise ValueError('project registration changed')
                # Reuse the owner's cache identity only for quiet polls. Always
                # project for new subscribers and periodically recheck in full.
                key = _file_key(journal)
                ready = True
                if key != projected_key or monotonic() >= refresh or 0 in readers.values():
                    try:
                        graph = studio_feed._graph(root, feed.project, registration)
                    except ValueError:
                        # A concurrent append can invalidate the multi-read owner
                        # projection. Never send cached data on an inconclusive poll.
                        if _file_key(journal) == key:
                            raise
                        ready = False
                        refresh = 0
                    else:
                        if graph != previous:
                            revision += 1
                            line = _snapshot(feed.project, generation, revision, graph)
                            previous = graph
                        projected_key = key
                        refresh = monotonic() + 1
                with feed.endpoint() as (_, current):
                    if not os.path.samestat(bound, current) or current.st_mode & 0o777 != 0o600:
                        raise PermissionError('socket replaced or access changed')
                    if studio_feed._registration(root, feed.project) != registration:
                        raise ValueError('project registration changed')
                    for peer, last in list(readers.items()):
                        if ready and last != revision and not stop.is_set():
                            try:
                                peer.sendall(line)
                                readers[peer] = revision
                            except OSError:
                                # Never queue a retry or skip a revision for a slow reader.
                                peer.close()
                                del readers[peer]
                stop.wait(interval)
        finally:
            for peer in readers:
                peer.close()


class _SignalStop:
    # A signal can interrupt Event.wait while it holds its non-reentrant lock.
    # Keep the CLI handler lock-free and bound the delay even on long intervals.
    requested = False

    def is_set(self):
        return self.requested

    def wait(self, interval):
        deadline = monotonic() + interval
        while not self.requested:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            sleep(min(remaining, 0.05))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path, help='trusted owner registry root')
    parser.add_argument('--project', required=True)
    parser.add_argument('--socket', required=True, type=Path, help='absolute unused path in a private directory')
    parser.add_argument('--interval', type=float, default=0.2, help='seconds between projections (0.1–10)')
    args = parser.parse_args(argv)
    stop = _SignalStop()

    def shutdown(*_):
        stop.requested = True

    old = {sig: signal.signal(sig, shutdown) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        serve(args.root, Feed(args.socket, args.project), interval=args.interval, stop=stop)
    except (ValueError, OSError, RuntimeError):
        parser.error('local worker feed unavailable; check registration, projection and private socket path')
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
