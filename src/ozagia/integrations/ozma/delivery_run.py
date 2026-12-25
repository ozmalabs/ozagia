"""One supervised local SDK delivery. Only the CI reader inherits GitHub environment variables."""
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.core.consumer_intake import load, parse
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import catalog_follow, sdk_events
from .capture_check import wait_capture
from .local_authority import require


def environment(*, reader=False):
    allowed = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR')
    if reader:
        allowed += ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_CONFIG_DIR', 'XDG_CONFIG_HOME',
                    'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS')
    else:
        allowed += ('CARGO_HOME', 'RUSTUP_HOME')
    return {k: os.environ[k] for k in allowed
            if k in os.environ} | dict(GH_PROMPT_DISABLED='1', GIT_TERMINAL_PROMPT='0', CARGO_NET_OFFLINE='true',
                                       CARGO_BUILD_JOBS='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')


def run(args, argv, *, claimed=None, before_release=None):
    require(args.private_merge and args.web_subject and args.interaction and args.extend_history)
    candidate, captures, evidence, branch, plan = getattr(args,'span',None) or args.json_response or args.stream_query or args.stream_subject or args.decoded_snapshot or args.web_subject
    request = args.folder / 'request.json'
    dirs = {d: d.lstat() for d in (args.controls, args.controls.parent, args.folder, args.folder.parent,
                                  args.source, args.sdk, Path(captures), Path(candidate))}
    require(args.source == Path(catalog_follow.__file__).resolve().parents[4])
    require(original(args.source, 'show', args.revision + ':src/ozagia/integrations/ozma/delivery_run.py') ==
            Path(__file__).read_bytes())
    require(args.history.parent.parent == args.folder.parent and args.folder != args.sdk)

    def guard():
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(d.lstat(), info))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(original(args.source, 'rev-parse', 'HEAD').decode().strip() == args.revision)
        require(args.folder.parent.stat().st_uid == os.geteuid() and not args.folder.parent.stat().st_mode & 0o077)

    guard()
    with sdk_events.owner(args.folder.parent):
        guard()
        if claimed is not None:
            claimed(guard)
        prefix = [sys.executable, '-IB', '-m']
        command = [*prefix, 'ozagia.integrations.ozma.catalog_follow', *argv]
        reader = [*prefix, 'ozagia.integrations.ozma.delivery_intake', '--candidate', candidate, '--captures', captures,
                  '--sdk', args.sdk, '--controls', args.controls, '--lock', args.lock, '--evidence-pin', evidence,
                  '--branch-pin', branch, '--plan-pin', plan]
        expected = {k: str(v) for k, v in vars(args).items()}
        for key in ('interaction', 'web_subject', 'extend_history'):
            expected[key] = list(getattr(args, key))
        if args.decoded_snapshot:
            expected['decoded_snapshot'] = list(args.decoded_snapshot)
            reader.append('--snapshot-reader')
        else:
            expected.pop('decoded_snapshot')
        if args.stream_subject:
            expected['stream_subject'] = list(args.stream_subject)
            reader.append('--stream-reader')
        else:
            expected.pop('stream_subject')
        if args.stream_query:
            expected['stream_query'] = list(args.stream_query)
            reader.append('--query-reader')
        else:
            expected.pop('stream_query')
        if args.json_response:
            expected['json_response'] = list(args.json_response)
            reader.append('--response-reader')
        else:
            expected.pop('json_response')
        if getattr(args,'span',None):
            expected['span'] = list(args.span)
            reader.append('--span-reader')
        else:
            expected.pop('span',None)
        expected['profile'] = digest(Path(catalog_follow.__file__).read_text())
        if os.path.lexists(request):
            require(parse(load(request)) == expected)
        else:
            require(not any(args.folder.iterdir()))
        with subprocess.Popen(command, stdout=subprocess.PIPE, env=environment()) as worker:
            try:
                wait_capture(request, dirs, guard, 30)
                require(parse(load(request)) == expected)
                guard()
                if not os.path.lexists(Path(captures) / 'verified.json'):
                    require(worker.poll() is None)
                    result = parse(subprocess.check_output(reader, timeout=600, env=environment(reader=True)))
                    require(result == parse(load(Path(captures) / 'verified.json')))
                raw = worker.communicate(timeout=4500)[0]
                require(worker.returncode in (0, 2))
            finally:
                if worker.poll() is None:
                    worker.terminate()
        guard()
        require(parse(load(request)) == expected)
        result = json.loads(raw)
        if result['status'] == 'held':
            require(worker.returncode == 2)
            return result
        require(worker.returncode == 0 and result['status'] == 'review_required')
        intake = parse(load(args.folder / 'intake.json'))
        local = result['private_merge']
        require(intake['revision'] == result['delivery'] == result['audit']['revision']
                and local['tree'] == result['stage']['tree'] and local['tests'] == result['suite']['passed']
                and local['published'] is local['dispatch_authorized'] is False and local['status'] == 'local_match')
        result = dict(result, intake=intake)
        if before_release is not None:
            before_release(result, guard)
        return result


if __name__ == '__main__':
    result = run(catalog_follow.arguments(), sys.argv[1:])
    print(json.dumps(result, sort_keys=True), flush=True)
    raise SystemExit(2 if result['status'] == 'held' else 0)
