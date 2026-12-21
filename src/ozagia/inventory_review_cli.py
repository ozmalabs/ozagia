"""Read-only B0 review export from an independently reconstructed publication."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from ozagia.core import bootstrap_review, inventory_brief
from ozagia.core.renewal_review import _read, _unique
from ozagia.core.work_generation import digest


def export(state, graph_path, runtime):
    graph_raw = _read(graph_path.parent, graph_path.name)
    graph = json.loads(graph_raw, object_pairs_hook=_unique)
    queue, review = bootstrap_review.read_pair(state)
    if not bootstrap_review.handover_current(state, graph, queue, review):
        raise ValueError('handover reconstruction failed')
    subject = queue['inventory_subject']
    link = queue['inventory_brief']
    folder = state / ('generated-' + queue['snapshot'])
    brief = bootstrap_review.read_record(folder, link['record'], queue['snapshot'])['result']
    expected = inventory_brief.review_subject(brief, link, queue['independent_review'],
                                              queue['packet_check'], queue['pins'])
    if digest(subject) != digest(expected):
        raise ValueError('changed inventory subject')
    revision = queue['pins']['runtime']

    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', runtime, *args], timeout=20)

    def current():
        return git('rev-parse', 'HEAD').decode().strip() == revision and not git('status', '--porcelain')

    if not current():
        raise ValueError('review requires a clean checkout of the published runtime')
    writers = brief['inventory']['writer_evidence']
    compared = {}
    for label, row in {**writers['boundaries'], 'project journal documentation': writers['project_journal']}.items():
        path = row['path']
        original = sha256(git('show', subject['revision'] + ':' + path)).hexdigest()
        if original != row['sha256']:
            raise ValueError('inventory source mismatch')
        deployed = sha256(git('show', revision + ':' + path)).hexdigest()
        compared[label] = dict(path=path, inventory=original, runtime=deployed, unchanged=original == deployed)
    if (not current() or graph_raw != _read(graph_path.parent, graph_path.name)
            or digest(bootstrap_review.read_pair(state)) != digest([queue, review])):
        raise ValueError('review inputs changed')
    return dict(subject=subject, inventory_brief=brief, writer_comparison=compared,
                scope='B0 read-only review; no writer designation or acceptance',
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state', type=Path)
    parser.add_argument('graph', type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.state.absolute(), args.graph.absolute(), Path(__file__).resolve().parents[2]),
                     sort_keys=True, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
