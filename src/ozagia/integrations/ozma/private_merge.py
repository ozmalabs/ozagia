"""Exercise the staged overview merge in a local bare repository with no remote."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core.consumer_intake import load, parse
from ozagia.core.project_backup import _publish_no_replace
from ozagia.core.work_generation import digest
from . import merge_tests, overview_integration, overview_transfer, supervised_ref
from .catalog_follow import encode
from .local_authority import require
from .portfolio_handoff import retain
from .sdk_events import owner
from .sdk_self_check import pinned_report

REF = 'refs/ozagia/private-integration'


def integrate(maintenance, summary, source, controls, output, checkpoint, *, route=None):
    stage = maintenance / 'stage/ozagia'
    report = maintenance / 'jobs/result.json'
    suite = output / 'suite'
    repo = output / 'integration.git'
    dirs = {d: d.lstat() for d in (output, suite, maintenance, stage, stage / '.git', controls, controls.parent)}

    def guard():
        checkpoint()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
        for d in (*dirs, repo, source, source / '.ozagia'):
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (output, suite)))

    guard()
    with owner(output), owner(stage.parent):
        raw, stable = pinned_report(report, summary['result'], guard)
        event = parse(raw)
        marker = parse(load(stage / '.git/ozagia-stage.json'))
        base, head, tree = event['ozagia']['base'], marker['head'], marker['tree']
        plan = dict(base_revision=base, revision=head)
        request = dict(source=str(source), revision=marker['base'], base=base,
                       stage_suite=str(maintenance / 'suite'), stage_review=str(stage.parent))
        from .catalog_observer import bind
        bind(event, marker, plan, summary['result'], request)
        tests, check = supervised_ref.staged_tests(maintenance, request, marker, event['overview_integration'],
                                                 plan, summary['suite']['after'], stable, maintenance=True)
        if overview_integration.ROUTE not in event['ozagia']['skipped']:
            route = None
        else:
            require(route is not None)
        binding = dict(plan=plan, stage=marker, suite=tests[1], profile=sha256(Path(__file__).read_bytes()).hexdigest())
        env = dict(PATH='/usr/bin:/bin', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALLOW_PROTOCOL='file', GIT_NO_REPLACE_OBJECTS='1', HOME=str(output))

        def git(path, *args):
            check()
            return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=path,
                                           env=env, timeout=90, stderr=subprocess.PIPE).decode().strip()

        def validate(path):
            require(path.resolve(strict=True) == path and git(path, 'rev-parse', '--is-bare-repository') == 'true')
            require(not git(path, 'remote') and not os.path.lexists(path / 'objects/info/alternates'))
            require(git(path, 'merge-base', base, head) == base and git(path, 'rev-parse', head+'^{tree}') == tree)
            revision = git(path, 'rev-parse', REF)
            require(git(path, 'show', '-s', '--format=%H %P %T', REF).split() == [revision, base, head, tree])
            require(git(path, 'for-each-ref', '--format=%(refname)') == REF)
            require(load(path / 'binding.json') == encode(binding))
            return revision

        if not os.path.lexists(repo):
            require(set(output.iterdir()) == {suite} and not any(suite.iterdir()))
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                work = Path(tmp) / 'local.git'
                git(output, 'init', '--bare', '--template=', '-q', str(work))
                git(work, 'fetch', '--no-tags', str(stage), head)
                require(git(work, 'merge-base', base, head) == base and git(work, 'rev-parse', head+'^{tree}') == tree)
                commit = git(work, '-c', 'user.name=Ozagia local integration', '-c', 'user.email=ozagia@localhost.invalid',
                             'commit-tree', tree, '-p', base, '-p', head, '-m', 'Local integration check only')
                git(work, 'update-ref', '--no-deref', REF, commit, '0'*40)
                retain(work, 'binding.json', encode(binding), check)
                validate(work)
                check()
                _publish_no_replace(work, repo)
        revision = validate(repo)
        merged = dict(merge=revision, tree=tree, capture_digest=digest(binding))
        previous = load(output / 'local.json')
        require(parse(load(stage / '.git/ozagia-stage.json')) == marker)
        require(previous is None or os.path.lexists(suite / 'completed.json'))
        run = merge_tests.retained_suite(repo, plan, merged, *tests, check, suite, route_manifest=route)
        transfer = overview_transfer.transfer(source, maintenance / 'bundle', report, summary['result'], controls,
                                              check, replay_only=True)
        require(transfer['reused'] and transfer['vacant'] and transfer['ledger'] == marker['ledger'])
        require(run['inventory'] == marker['inventory'] and run['passed'] == marker['tests'] and validate(repo) == revision)
        result = dict(status='local_match', revision=revision, base=base, head=head, tree=tree, inventory=run['inventory'],
                      tests=run['passed'], report=run['after'], ledger=transfer['ledger'], published=False,
                      approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)
        if previous is None:
            retain(output, 'local.json', encode(result), check)
        require(load(output / 'local.json') == encode(result))
        check()
        return dict(result, reused=run['reused'])
