"""Compare a private merge with a hosted integration without creating any Git objects."""
from hashlib import sha256
import os
import re

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from . import merge_tests
from .local_authority import require
from .private_merge import REF
from .sdk_events import owner


def match(local, hosted):
    require(local['status'] == hosted['status'] == 'matched' and local['merge'] != hosted['merge'])
    for field in ('base', 'head', 'tree', 'inventory', 'passed', 'before'):
        require(local[field] == hosted[field])
    for run in (local, hosted):
        require(run['acceptance'] is None and run['dispatch_authorized'] is run['independent_review'] is False)
    return dict(private_merge=local['merge'], hosted_merge=hosted['merge'], tree=local['tree'],
                private_report=local['after'], hosted_report=hosted['after'], inventory=local['inventory'],
                tests=local['passed'], approval=None, acceptance=None, dispatch_authorized=False)


def reopen(output, source, marker, tests, plan, guard):
    repo, suite = output / 'integration.git', output / 'suite'
    dirs = {d: d.lstat() for d in (output, repo, suite)}
    fixed = {}

    def check():
        guard()
        for d, info in dirs.items():
            require(d.resolve(strict=True) == d and d.is_dir() and os.path.samestat(info, d.lstat()))
            require(not any(os.path.lexists(d / k) for k in ('STOP', 'PAUSE')))
        require(all(d.stat().st_uid == os.geteuid() and not d.stat().st_mode & 0o077 for d in (output, suite)))
        require(all(stamp(p) == before for p, before in fixed.items()))

    def read(path):
        check()
        fixed[path] = stamp(path)
        data = parse(load(path))
        check()
        return data

    def profile(name):
        raw = original(source, 'show', marker['base'] + ':src/ozagia/integrations/ozma/' + name + '.py')
        return sha256(raw).hexdigest()

    check()
    with owner(output), owner(suite):
        binding = read(repo / 'binding.json')
        pair = dict(base_revision=plan['base_revision'], revision=plan['revision'])
        require(binding == dict(plan=pair, stage=marker, suite=tests[1], profile=profile('private_merge')))
        row = read(output / 'local.json')
        revision, after = row['revision'], row['report']
        require(re.fullmatch('[a-f0-9]{40}', revision) and re.fullmatch('[a-f0-9]{64}', after))
        require(not original(repo, 'remote') and not os.path.lexists(repo / 'objects/info/alternates'))
        require(original(repo, 'for-each-ref', '--format=%(refname)').decode().splitlines() == [REF])
        require(original(repo, 'show', '-s', '--format=%H %P %T', REF).decode().split() ==
                [revision, pair['base_revision'], pair['revision'], marker['tree']])
        require(read(suite / 'request.json') == dict(plan=digest(pair), revision=revision, tree=marker['tree'],
                before=tests[1], capture=digest(binding), profile=profile('merge_tests')))
        name = after + '-tests.json'
        require({p.name for p in suite.iterdir()} == {'completed.json', 'request.json', name})
        run = merge_tests.verify(repo, pair, dict(merge=revision, tree=marker['tree']), *tests, check,
                                 replay=(suite / name, after))
        require(run['reused'] and read(suite / 'completed.json') == dict(run, reused=False, report_file=name))
        require(row == dict(status='local_match', revision=revision, base=run['base'], head=run['head'],
                tree=run['tree'], inventory=run['inventory'], tests=run['passed'], report=after,
                ledger=marker['ledger'], published=False, approval=None, acceptance=None,
                dispatch_authorized=False, live_handover=False))
        check()
        return run
