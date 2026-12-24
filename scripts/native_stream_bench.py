"""Linux qualification against a temporary registry, journal and producer CLI."""
import json
import os
import platform
import select
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns

from ozagia import studio_feed
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, archive_project
from ozagia.native_code_capture import read_activity
from ozagia.native_feed import MAX_LINE, Feed
from ozagia.native_feed_server import MAX_READERS

ROUNDS = 180
LIMITS = {'p95_ms': 350, 'max_ms': 1000, 'revoke_ms': 1000, 'idle_cpu_pct': 3,
          'active_cpu_pct': 50, 'peak_kib': 131072, 'slow_drop_round': 100}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def usage(pid):
    # Linux process CPU (one core) and peak resident set, excluding all clients.
    proc = Path(f'/proc/{pid}')
    ticks = sum(map(int, (proc / 'stat').read_text().split()[13:15]))
    peak = next(row for row in (proc / 'status').read_text().splitlines() if row.startswith('VmHWM:'))
    return [monotonic_ns(), ticks, int(peak.split()[1])]


def exercise(owner, store, feed, process, stack):
    def connect():
        peer = stack.enter_context(socket.socket(socket.AF_UNIX))
        peer.settimeout(3)
        with feed.endpoint() as (fd, _):
            peer.connect(f'/proc/self/fd/{fd}')
        return peer

    def reader():
        return stack.enter_context(connect().makefile('rb'))

    deadline = time.monotonic() + 5
    while not feed.path.is_socket():
        require(process.poll() is None and time.monotonic() < deadline, 'startup')
        time.sleep(.005)
    slow = connect()
    poll = select.poll()
    poll.register(slow, select.POLLRDHUP)
    readers = [reader() for _ in range(MAX_READERS - 1)]
    revision = 0
    cursor = 0
    generation = None
    frames = []

    def receive(target):
        nonlocal revision, cursor, generation
        while cursor < target:
            lines = [r.readline(MAX_LINE + 2) for r in readers]
            received = monotonic_ns()
            line = lines[0]
            require(line.endswith(b'\n') and len(line) <= MAX_LINE + 1 and b'private' not in line
                    and all(other == line for other in lines), 'invalid or divergent frames')
            doc = json.loads(line)
            activity = read_activity(line.decode())
            revision += 1
            aperture = doc['aperture']
            generation = generation or aperture['generation']
            require(aperture['generation'] == generation and aperture['id'] == 'project:demo'
                    and activity.revision == revision, 'identity or revision discontinuity')
            seq, = [n['seq'] for n in doc['graph']['nodes'] if n['kind'] == 'intent']
            require(cursor < seq <= target, 'duplicate, regressing or unexpected cursor')
            cursor = seq
            frames.append([cursor, len(line)])
        return received, line

    target = store.materialize().cursor
    receive(target)
    require(not connect().recv(1), 'ninth reader admitted')
    start = usage(process.pid)
    time.sleep(5)
    active = usage(process.pid)
    samples = []
    dropped = None
    for i in range(ROUNDS):
        begin = monotonic_ns()
        count = 8 if i % 10 == 0 else 2
        for j in range(count):
            store.add_work('private-i', 'private work', work_id=f'private-{i}-{j}')
        written = monotonic_ns()
        target += count
        received, last = receive(target)
        samples.append([count, written - begin, received - written, revision])
        if dropped is None and poll.poll(0):
            dropped = i + 1
            replacement = reader()
            require(replacement.readline(MAX_LINE + 2) == last, 'bad replacement snapshot')
            readers.append(replacement)
    end = usage(process.pid)
    require(dropped is not None and revision < target - frames[0][0] + 1, 'no eviction or coalescing')
    require(store.materialize().cursor == target and json.loads(last)['graph'] == studio_feed._graph(owner, 'demo'),
            'final owner mismatch')
    before = monotonic_ns()
    archive_project(owner, 'demo')
    require(all(r.read(1) == b'' for r in readers) and process.wait(timeout=3) == 2
            and not feed.path.exists(), 'revocation did not close cleanly')
    revoke = monotonic_ns() - before
    hz = os.sysconf('SC_CLK_TCK')

    def cpu(a, b):
        return round((b[1] - a[1]) * 1e11 / hz / (b[0] - a[0]), 3)

    times = sorted(row[2] for row in samples)
    metrics = {'p95_ms': times[ceil(.95 * len(times)) - 1] / 1e6, 'max_ms': times[-1] / 1e6,
               'revoke_ms': revoke / 1e6, 'idle_cpu_pct': cpu(start, active), 'active_cpu_pct': cpu(active, end),
               'peak_kib': end[2], 'slow_drop_round': dropped}
    return {'python': platform.python_version(), 'machine': platform.machine(), 'readers': MAX_READERS,
            'ticks_per_second': hz, 'usage': [[t-start[0], ticks-start[1], peak] for t, ticks, peak in (start, active, end)],
            'metrics': metrics, 'limits': LIMITS, 'frames': frames, 'rounds': samples}


def run():
    with TemporaryDirectory() as temp, ExitStack() as stack:
        owner = Path(temp).resolve()
        project = owner / 'project'
        project.mkdir()
        add_project(owner, 'demo', 'Demo', project)
        store = OutcomeStore(project)
        store.submit_intent('private prompt', intent_id='private-i')
        store.link_project('private-i', 'demo')
        for i in range(50):
            store.add_work('private-i', 'private initial', work_id=f'private-base-{i}')
        store.start_attempt('private-i', 'private-base-0', attempt_id='private-a', worker_ref='private worker')
        feed = Feed(owner / 'socket', 'demo')
        process = stack.enter_context(subprocess.Popen([
            sys.executable, '-m', 'ozagia.native_feed_server', '--root', str(owner), '--project', feed.project,
            '--socket', str(feed.path), '--interval', '0.1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        try:
            return exercise(owner, store, feed, process, stack)
        finally:
            if process.poll() is None:
                process.kill()


if __name__ == '__main__':
    result = run()
    print(json.dumps(result))
    require(all(result['metrics'][k] <= limit for k, limit in LIMITS.items()), 'performance threshold exceeded')
