"""Run one pinned private SDK delivery and check a separate restart without remote writes."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import delivery_review, delivery_run, sdk_events, sdk_os
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_premerge import capacity_slot


def arguments(template, scope, source, revision, base):
    paths = ('candidate', 'controller', 'controls', 'lock', 'packages', 'route', 'gateway_packet', 'system')
    groups = ('interaction', 'web_subject', 'extend_history', 'decoded_snapshot')
    require(template['private_merge'] == 'True' and all(Path(template[k]).is_absolute() for k in paths))
    require(all(re.fullmatch('[a-f0-9]{40}', v) for v in (revision, base)))
    values = {k: template[k] for k in (*paths, 'history_pin', 'evidence_pin')}
    values.update(folder=scope / 'operation', sdk=scope / 'sdk', history=scope / 'paired/history.json',
                  source=source, revision=revision, base=base)
    argv = ['--private-merge']
    for name, value in values.items():
        argv.extend(['--' + name.replace('_', '-'), str(value)])
    for name in groups:
        group = template[name]
        require(type(group) is list and len(group) == 5 and all(type(v) is str and not v.startswith('-') for v in group))
        if name == 'decoded_snapshot':
            group = [group[0], str(scope / 'captures'), *group[2:]]
        argv.extend(['--' + name.replace('_', '-'), *group])
    return argv


def snapshot(scope):
    files = [scope / name for name in ('owner-start.json', 'owner-transfer.json', 'owner-return.json',
                                       'handoff-brief.json', 'publication.json', 'first.json')]
    for name in ('operation', 'sdk/.ozagia', 'paired', 'captures'):
        root = scope / name
        require(root.resolve(strict=True) == root and root.is_dir())
        for path in root.rglob('*'):
            if path.is_symlink() or path.is_file():
                files.append(path)
    result = {}
    for path in files:
        before = stamp(path)
        require(path.parent.resolve(strict=True) == path.parent)
        if path.is_symlink():
            require(path.is_relative_to(scope / 'operation/maintenance/stage/ozagia/docs/results'))
            value = sha256(os.fsencode(os.readlink(path))).hexdigest()
        else:
            require(path.is_file())
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
                value = file_digest(stream, 'sha256').hexdigest()
        require(stamp(path) == before)
        result[str(path.relative_to(scope))] = [before, value]
    return result


def replayed(first, restart):
    require(first['status'] == 'review_required' and first['reused'] is False)
    expected = dict(first, reused=True)
    for key in ('private_merge', 'stage', 'suite'):
        require(first[key].get('reused', False) is False)
        expected[key] = dict(first[key], reused=True)
    require(digest(restart) == digest(expected))


def cycle(template, pin, objects, incoming, runtime, reservation, revision, base):
    source = Path(__file__).resolve().parents[4]
    scope = reservation / 'delivery'
    raw = load(template)
    request = parse(raw)
    require(digest(request) == pin)
    controls, lock = Path(request['controls']), Path(request['lock'])
    dirs = {d: d.lstat() for d in (controls, controls.parent, reservation, reservation.parent, source,
                                   source / 'src', objects, incoming, template.parent)}
    require(reservation.stat().st_uid == os.geteuid() and not reservation.stat().st_mode & 0o077)
    argv = arguments(request, scope, source, revision, base)
    cmd = [sys.executable, '-IB', '-m', 'ozagia.integrations.ozma.delivery_checkout', '--initialize',
           objects, incoming, runtime, *argv]

    def guard():
        for path, info in dirs.items():
            require(path.resolve(strict=True) == path and os.path.samestat(info, path.lstat()) and path.is_dir())
            require(not any(os.path.lexists(path / k) for k in ('STOP', 'PAUSE')))
        require(load(template) == raw and original(source, 'rev-parse', 'HEAD').decode().strip() == revision)
        require(not any(os.path.lexists(scope / k) for k in ('STOP', 'PAUSE')))

    guard()
    with sdk_events.owner(reservation), capacity_slot(lock, reservation, controls, True):
        guard()
        require(not any(reservation.iterdir()))
        require(not original(source, '--no-optional-locks', 'status', '--porcelain'))
        require(original(source, 'merge-base', base, revision).decode().strip() == base)
        proposed = parse(load(incoming / 'proposed.json'))
        require(digest(proposed['plan']) == request['decoded_snapshot'][4])
        sdk = proposed['plan']['revision']
        require(sdk_os.provider_archive(objects, sdk) == sdk_os.CURSOR_ARCHIVE)
        guard()
    first_path = scope / 'first.json'
    for index in range(2):
        guard()
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, env=delivery_run.environment(reader=True) if not index
                              else delivery_run.environment()) as proc:
            try:
                data = proc.communicate(timeout=9300)[0]
            finally:
                if proc.poll() is None:
                    proc.terminate()
        guard()
        result = parse(data)
        require(scope.resolve(strict=True) == scope and scope.stat().st_uid == os.geteuid()
                and not scope.stat().st_mode & 0o077)
        with sdk_events.owner(scope), capacity_slot(lock, scope, controls, True):
            guard()
            if proc.returncode == 2 and result['status'] == 'held':
                retain(scope, 'held.json', data, guard)
                return result
            require(proc.returncode == 0 and result['delivery'] == sdk and result['publication']['runtime'] == runtime)
            if not index:
                first = result
                require(first['review_packet']['claim']['prior'] == proc.pid)
                retain(scope, first_path.name, data, guard)
                before = snapshot(scope)
            else:
                replayed(first, result)
                require(before == snapshot(scope))
                retain(scope, 'restart.json', data, guard)
    packet = delivery_review.proposal(scope, controls, lock, base, revision, sdk)
    guard()
    require(packet == first['review_packet'] and digest(packet) == first['review_pin'])
    summary = dict(status='review_required', review_pin=digest(packet), head=packet['head'], base=base,
                   source=revision, sdk=sdk, restart=proc.pid, ownership_return=packet['ownership_return'],
                   files=len(before), inventory=digest(before), tests=packet['tests'], template=pin,
                   first=sha256(load(first_path)).hexdigest(), publication_authorized=False,
                   acceptance=None, approval=None, dispatch_authorized=False, live_handover=False)
    with sdk_events.owner(scope):
        retain(scope, 'cycle.json', json.dumps(summary, sort_keys=True).encode(), guard)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('template', 'objects', 'incoming', 'reservation'):
        parser.add_argument('--' + name, required=True, type=lambda value: Path(value).absolute())
    for name in ('pin', 'revision', 'runtime', 'base'):
        parser.add_argument('--' + name, required=True)
    result = cycle(**vars(parser.parse_args()))
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(2 if result['status'] == 'held' else 0)
