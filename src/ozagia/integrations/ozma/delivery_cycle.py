"""Run one pinned private SDK delivery and check a separate restart without remote writes."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import signal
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
    if 'stream_subject' in template:
        groups += ('stream_subject',)
    if 'stream_query' in template:
        require('stream_subject' in template)
        groups += ('stream_query',)
    if 'json_response' in template:
        require('stream_query' in template)
        groups += ('json_response',)
    if 'span' in template:
        require('json_response' in template)
        groups += ('span',)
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
        if name == groups[-1]:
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


def execute(cmd, initial):
    env = delivery_run.environment(reader=True) if initial else delivery_run.environment()
    env.update({k: os.environ[k] for k in ('CARGO_HOME', 'RUSTUP_HOME') if k in os.environ})
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, env=env, start_new_session=True) as proc:
        try:
            data = proc.communicate(timeout=9300)[0]
        except BaseException:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=15)
                except ProcessLookupError:
                    proc.wait(timeout=15)
            raise
        if proc.returncode not in (0, 2) or not data.strip():
            raise RuntimeError(f'delivery child {proc.pid} exited {proc.returncode} without a usable result; inspect reservation')
        return proc.pid, proc.returncode, data


def completed(scope, binding, guard):
    guard()
    require(not os.path.lexists(scope / 'held.json'))
    summary = parse(load(scope / 'cycle.json'))
    require(summary['binding'] == binding and summary['status'] == 'review_required')
    require(summary['publication_authorized'] is summary['dispatch_authorized'] is summary['live_handover'] is False
            and summary['approval'] is summary['acceptance'] is None)
    raw = load(scope / 'first.json')
    first = parse(raw)
    restart = load(scope / 'restart.json')
    replayed(first, parse(restart))
    packet = first['review_packet']
    require(summary['first'] == sha256(raw).hexdigest() and summary['second'] == sha256(restart).hexdigest()
            and summary['review_pin'] == first['review_pin'] == digest(packet)
            and summary['ownership_return'] == packet['ownership_return'] == parse(load(scope / 'owner-return.json'))
            and all(summary[k] == packet[k] for k in ('head', 'base', 'source', 'sdk', 'tests')))
    files = snapshot(scope)
    require(summary['files'] == len(files) and summary['inventory'] == digest(files))
    require(not os.path.lexists(scope / 'held.json'))
    guard()
    return summary


def cycle(template, pin, objects, incoming, runtime, reservation, revision, base, *, replay_only=False, publication=None):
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
        require(not any(os.path.lexists(d / k) for d in (scope, scope / 'operation', scope / 'sdk',
                source / '.ozagia', objects / '.ozagia') for k in ('STOP', 'PAUSE')))

    binding = digest([str(template), pin, str(objects), str(incoming), runtime, str(reservation), revision, base])
    if publication is not None:
        require(publication['runtime'] == runtime and publication['dispatch_authorized'] is False)
        argv_pin = digest(publication)
        binding = digest([binding, argv_pin])
        cmd[8:8] = ['--publication-pin', argv_pin]
    guard()
    with sdk_events.owner(reservation), capacity_slot(lock, reservation, controls, True):
        guard()
        if os.path.lexists(scope):
            require(scope.resolve(strict=True) == scope and scope.stat().st_uid == os.geteuid()
                    and not scope.stat().st_mode & 0o077 and (scope / 'cycle.json').is_file())
            with sdk_events.owner(scope):
                return completed(scope, binding, guard)
        require(not replay_only and not any(reservation.iterdir()))
        require(request['route'] == str(controls.parent / 'ozagia-round-runtime/rust/noncore/route-policy/Cargo.toml'))
        require(not original(source, '--no-optional-locks', 'status', '--porcelain'))
        require(original(source, 'merge-base', base, revision).decode().strip() == base)
        proposed = parse(load(incoming / 'proposed.json'))
        require(digest(proposed['plan']) == (request.get('span') or request.get('json_response') or request.get('stream_query') or request.get('stream_subject') or request['decoded_snapshot'])[4])
        sdk = proposed['plan']['revision']
        from . import span_revision
        require(sdk_os.provider_archive(objects, sdk) == (span_revision.ARCHIVE if request.get('span') else sdk_os.CURSOR_ARCHIVE))
        guard()
    first_path = scope / 'first.json'
    for index in range(2):
        guard()
        pid, code, data = execute(cmd, not index)
        guard()
        result = parse(data)
        require(scope.resolve(strict=True) == scope and scope.stat().st_uid == os.geteuid()
                and not scope.stat().st_mode & 0o077)
        with sdk_events.owner(scope), capacity_slot(lock, scope, controls, True):
            guard()
            if code == 2 and result['status'] == 'held':
                retain(scope, 'held.json', data, guard)
                return result
            require(code == 0 and result['delivery'] == sdk and result['publication']['runtime'] == runtime)
            if not index:
                first = result
                require(first['review_packet']['claim']['prior'] == pid)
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
                   source=revision, sdk=sdk, restart=pid, ownership_return=packet['ownership_return'],
                   binding=binding, second=sha256(data).hexdigest(),
                   files=len(before), inventory=digest(before), tests=packet['tests'], template=pin,
                   first=sha256(load(first_path)).hexdigest(), publication_authorized=False,
                   acceptance=None, approval=None, dispatch_authorized=False, live_handover=False)
    with sdk_events.owner(scope), capacity_slot(lock, scope, controls, True):
        guard()
        require(snapshot(scope) == before and load(scope / 'restart.json') == data)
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
