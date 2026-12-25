"""Prepare a supervised publication proposal from a completed private delivery. Read-only Git."""
import argparse
import json
import os
from pathlib import Path
import re

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_cycle, delivery_review, sdk_events
from .local_authority import require
from .sdk_premerge import capacity_slot


def changes(paths):
    require(paths and len(paths) == len(set(paths)) and len(paths) <= 32 and 'REPO_SHAPE.md' in paths)
    for path in paths:
        require(re.fullmatch(r'REPO_SHAPE\.md|docs/ozma_delivery\.md|src/ozagia/integrations/ozma/[a-z0-9_]+\.py|'
                             r'tests/test_[a-z0-9_]+\.py', path))
    return sorted(paths)


def prepare(scope, controls, lock, pin, branch):
    require(re.fullmatch(r'dev/[a-z0-9]+(?:-[a-z0-9]+)*', branch) and branch != 'dev/supervised-execution')
    stage = scope / 'operation/maintenance/stage/ozagia'
    receipt = scope / 'cycle.json'
    fixed = stamp(receipt)
    dirs = {p: p.lstat() for p in (scope, scope.parent, controls, controls.parent, scope / 'operation', stage)}

    def guard():
        require(stamp(receipt) == fixed and receipt.resolve(strict=True) == receipt)
        for path, info in dirs.items():
            require(path.resolve(strict=True) == path and path.is_dir() and os.path.samestat(path.lstat(), info))
            require(not any(os.path.lexists(path / k) for k in ('STOP', 'PAUSE')))
        require(scope.stat().st_uid == os.geteuid() and not scope.stat().st_mode & 0o077)

    guard()
    summary = parse(load(receipt))
    require(digest(summary) == pin)
    packet = delivery_review.proposal(scope, controls, lock, summary['base'], summary['source'], summary['sdk'])
    require(digest(packet) == summary['review_pin'])
    with sdk_events.owner(scope), capacity_slot(lock, scope, controls, True):
        guard()
        require(delivery_cycle.completed(scope, summary['binding'], guard) == summary)
        base, head = packet['base'], packet['head']
        require(not original(stage, 'remote') and not original(stage, '--no-optional-locks', 'status', '--porcelain'))
        require(original(stage, 'show', '-s', '--format=%H %P %T', 'HEAD').decode().split() ==
                [head, packet['source'], packet['tree']])
        require(original(stage, 'merge-base', base, head).decode().strip() == base)
        paths = changes(original(stage, 'diff', '--no-renames', '--name-only', '-z', base, head).decode().split('\0')[:-1])
        require(not original(stage, 'diff', '--no-renames', '--diff-filter=DTUXB', '--name-only', base, head))
        entries = original(stage, 'ls-tree', '-z', head, '--', *paths).decode().split('\0')[:-1]
        require(len(entries) == len(paths) and all(entry.startswith('100644 blob ') for entry in entries))
        require(sorted(entry.split('\t', 1)[1] for entry in entries) == paths)
        require(not original(stage, 'diff', '--check', base, head))
        require(original(stage, 'diff', '--name-only', packet['source'], head) == b'REPO_SHAPE.md\n')
        guard()
        return dict(status='review_required', repository='ozmalabs/ozagia', base_branch='dev/supervised-execution',
                    branch=branch, base=base, head=head, tree=packet['tree'], files=paths, cycle=pin,
                    review=summary['review_pin'], tests=packet['tests'], records=packet['records'],
                    publication_authorized=False, approval=None, acceptance=None, dispatch_authorized=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('scope', 'controls', 'lock'):
        parser.add_argument('--' + name, required=True, type=lambda value: Path(value).absolute())
    for name in ('pin', 'branch'):
        parser.add_argument('--' + name, required=True)
    print(json.dumps(prepare(**vars(parser.parse_args())), sort_keys=True))
