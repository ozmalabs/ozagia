"""Verify a generated overview bundle in a private clone and retain its test inventory."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from ozagia.core.consumer_intake import unique
from ozagia.core.migration_delivery import original
from . import merge_route, merge_tests, overview_bundle, overview_verifier, sdk_events
from .local_authority import require
from .sdk_self_check import pinned_report


ROUTE = 'tests/test_harness_native.py::test_bootstrap_b4_mr1_cli'


def verify(root, report, pin, folder, checkpoint, *, replay=None, route_manifest=None):
    root, report, folder = [Path(p).absolute() for p in (root, report, folder)]
    require(root.name == 'ozagia' and folder not in root.parents and root not in folder.parents
            and root != folder and all(p.resolve(strict=True) == p for p in (root, folder, report)))
    with sdk_events.owner(root), sdk_events.owner(folder):
        identities = {d: d.lstat() for d in (root, report.parent, folder)}
        info = identities[folder]
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o077)

        def guard():
            checkpoint()
            require(all(os.path.samestat(d.lstat(), identity) and d.resolve(strict=True) == d
                        for d, identity in identities.items()))
            require(not any(os.path.lexists(d / n) for d in (*identities, root / '.ozagia')
                            for n in ('STOP', 'PAUSE')))

        data, check_report = pinned_report(report, pin, guard)
        row = json.loads(data, object_pairs_hook=unique)['ozagia']
        repair = row['overview_bundle']
        base, head = row['base'], row['revision']
        commit = repair['revision']
        require(all(re.fullmatch('[0-9a-f]{40}', v) for v in (base, head, commit)) and base != head)
        require(re.fullmatch('[0-9a-f]{64}', repair['product']))
        name = head + '-' + repair['product'] + '.bundle'
        skipped = row['skipped']
        require(skipped == [] or (skipped == [ROUTE] and (route_manifest or replay)))
        require(route_manifest is None or (skipped == [ROUTE] and replay is None))
        require(repair['bundle'] == name and repair['ref'] == overview_bundle.REF
                and repair['status'] == 'review_required' and repair['base'] == head
                and repair['published'] is False and repair['approval'] is None
                and repair['rehearsal'] == row['overview_verification']
                and repair['tree'] == repair['rehearsal']['candidate_tree']
                and row['counts'] == dict(passed=row['total']-len(skipped), failed=0, error=0, skipped=len(skipped))
                and not row['unreported'])
        bundle, check_bundle = pinned_report(folder / name, repair['sha256'], guard)
        require(len(bundle) <= 1048576)

        def current():
            check_report()
            check_bundle()
            require(original(root, 'rev-parse', 'HEAD').decode().strip() == head
                    and not original(root, 'status', '--porcelain', '--untracked-files=all')
                    and original(root, 'merge-base', base, head).decode().strip() == base)

        current()
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work = Path(tmp)
            repo = work / 'ozagia'
            repo.mkdir()
            source = work / 'repair.bundle'
            source.write_bytes(bundle)
            env = dict(PATH='/usr/bin:/bin', HOME=tmp, LC_ALL='C.UTF-8', GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file', GIT_NO_REPLACE_OBJECTS='1',
                       PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', CARGO_NET_OFFLINE='true', CARGO_BUILD_JOBS='1')

            def git(*args):
                current()
                return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args],
                                               cwd=repo, env=env, stderr=subprocess.PIPE, timeout=90)

            git('init', '-q', '--template=')
            git('fetch', '-q', '--no-tags', str(root), head)
            require(git('bundle', 'list-heads', source).decode().split() == [commit, overview_bundle.REF])
            git('fetch', '-q', '--no-tags', source, overview_bundle.REF)
            compare = overview_verifier.compare_repair(repo, head, row['overview'], repair['rehearsal'], commit, current)
            require(compare['product'] == repair['product'] and compare['tree'] == repair['tree'])
            git('checkout', '-q', '--detach', commit)
            if replay is None:
                if route_manifest is not None:
                    extra, check_route = merge_route.prepare(route_manifest, work, current)
                    env.update(extra)
                output = subprocess.check_output([sys.executable, '-IB', '-m', 'ozagia.check', '--root', str(repo),
                    '--integrated', '--integration-base', base, '--json', '--python', sys.executable],
                    cwd=work, env=env, timeout=350, stderr=subprocess.PIPE)
                if route_manifest is not None:
                    check_route()
            else:
                output, recheck = pinned_report(*replay, current)
                recheck()
            require(git('rev-parse', 'HEAD').decode().strip() == commit and not git('status', '--porcelain'))
            document = json.loads(output, object_pairs_hook=unique)
            suite = merge_tests.inventory(document, base, commit)
            require(not skipped or ROUTE in {t['nodeid'] for t in document['tests']})
            require(all(suite[k] == row[k] for k in ('inventory', 'total', 'selected', 'reported')))
            if replay is not None:
                recheck()
            result = merge_tests.retain(folder, output, current)
            current()
            return dict(compare, tests=suite['total'], inventory=suite['inventory'], report_file=result,
                        report_sha256=sha256(output).hexdigest(), reused=replay is not None,
                        published=False, live_handover=False)


def follow(root, event, folder, checkpoint, *, route_manifest=None):
    """Run once per reviewed source and repair pair, then replay the pinned inventory."""
    from ozagia.core.consumer_intake import load
    from ozagia.core.work_generation import digest

    folder = Path(folder).absolute()
    row = event['ozagia']
    repair = row['overview_bundle']
    require(repair['status'] == 'review_required')
    if row['skipped'] == []:
        route_manifest = None
    require(row['skipped'] == ([ROUTE] if route_manifest else []))
    key = digest([row['base'], row['revision'], row['inventory'], repair['sha256'],
                  sha256(Path(__file__).read_bytes()).hexdigest(), merge_route.PIN if route_manifest else None])
    marker = folder / (key + '.integration.json')
    checkpoint()
    with sdk_events.owner(folder):
        require(folder.resolve(strict=True) == folder and folder.stat().st_uid == os.geteuid()
                and not folder.stat().st_mode & 0o077)
        require(not any(os.path.lexists(folder / n) for n in ('STOP', 'PAUSE')))
        raw = json.dumps(dict(ozagia=row), sort_keys=True, allow_nan=False).encode()
        filename = merge_tests.retain(folder, raw, checkpoint)
        saved = load(marker)
        if saved is None:
            with marker.open('xb') as f:
                f.write(b'pending')
                f.flush()
                os.fsync(f.fileno())
            replay = None
        else:
            require(saved != b'pending')
            pin = saved.decode()
            require(re.fullmatch('[a-f0-9]{64}', pin))
            replay = folder / (pin + '-tests.json'), pin
    options = dict(route_manifest=route_manifest) if route_manifest and replay is None else {}
    result = verify(root, folder / filename, sha256(raw).hexdigest(), folder, checkpoint, replay=replay, **options)
    checkpoint()
    with sdk_events.owner(folder):
        require(not any(os.path.lexists(folder / n) for n in ('STOP', 'PAUSE')))
        if replay is None:
            require(load(marker) == b'pending')
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                source = Path(tmp) / 'pin'
                with source.open('xb') as f:
                    f.write(result['report_sha256'].encode())
                    f.flush()
                    os.fsync(f.fileno())
                checkpoint()
                os.replace(source, marker)
        require(load(marker) == result['report_sha256'].encode())
    return dict(result, source_report=filename)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('root', 'report', 'pin', 'folder', 'lock', 'controls'):
        parser.add_argument(key, type=str)
    parser.add_argument('--replay', nargs=2)
    parser.add_argument('--route-manifest')
    args = parser.parse_args()
    controls = Path(args.controls).absolute()
    with Path(args.lock).open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = controls.lstat()

        def check():
            require(os.path.samestat(Path(args.lock).lstat(), os.fstat(lock.fileno())))
            require(controls.is_dir() and controls.resolve(strict=True) == controls
                    and os.path.samestat(identity, controls.lstat())
                    and not any(os.path.lexists(controls / k) for k in ('STOP', 'PAUSE')))

        print(json.dumps(verify(args.root, args.report, args.pin, args.folder, check, replay=args.replay,
                                route_manifest=args.route_manifest)))
