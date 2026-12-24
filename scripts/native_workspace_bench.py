"""Measure owner-backed query and navigation separately from native display latency."""
import argparse
import hashlib
import json
from math import ceil
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.native_workspace import Workspace, decision_queue


def measure(root, count, repeats):
    project = root / 'project'
    project.mkdir()
    add_project(root, 'atlas', 'Atlas', project)
    store = OutcomeStore(project)
    store.submit_intent('Review sample', intent_id='review')
    store.link_project('review', 'atlas')
    revision = store.materialize().intent('review').revision_hash
    for n in range(count):
        store.record_gate('review', f'gate-{n}', required=False,
                          revision_hash=revision, policy_version='fixture')
    before = store.journal.read_bytes()
    workspace = Workspace({'decisions': lambda: decision_queue(root, 'atlas')}, 'Local')
    timings = {'list': [], 'select': [], 'return': []}
    for _ in range(repeats):
        start = perf_counter_ns()
        view = workspace.open(workspace.current['rows'][0]['id'])
        listed = perf_counter_ns()
        second = view['rows'][1]
        detail = workspace.open(second['id'])
        selected = perf_counter_ns()
        restored = workspace.back()
        returned = perf_counter_ns()
        if (detail['rows'][0]['label'] != 'review · gate-1'
                or restored['rows'][1]['id'] != restored['focus']):
            raise RuntimeError('wrong selection')
        workspace.back()
        timings['list'].append(listed - start)
        timings['select'].append(selected - listed)
        timings['return'].append(returned - selected)
    if store.journal.read_bytes() != before:
        raise RuntimeError('journal changed')
    return {'pending': count, 'runs': repeats, 'journal_sha256': hashlib.sha256(before).hexdigest(),
            'python': platform.python_version(), 'machine': platform.machine(),
            'p95_ms': {k: round(sorted(v)[ceil(.95 * repeats) - 1] / 1e6, 3) for k, v in timings.items()},
            'samples_ns': timings}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--count', type=int, default=100)
    parser.add_argument('--repeats', type=int, default=100)
    args = parser.parse_args()
    if args.count < 2 or args.repeats < 1:
        parser.error('requires two or more gates and at least one repeat')
    with TemporaryDirectory() as tmp:
        print(json.dumps(measure(Path(tmp), args.count, args.repeats)))
