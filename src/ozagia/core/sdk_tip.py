"""Classify a local tracking ref. Only run the exact reviewed service revision."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core import consumer_intake, migration_delivery, sdk_expiry, sdk_lease_review, sdk_provider_matrix as matrix
from ozagia.core import sdk_range
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = 'sdk-tracking-tip-v1'
REV = '97485732b9aa0f192f39fdaa3527387329453f84'
BASE = '25c15c0c14f0fc7a8a1bcee14087c6440f429768'
BOTH = '94b501c18a7860fc975767e64fa55bdaad79d1df'
RESULT = '0643c50de6e46cb63384f5169f4f802e5712932efa975cf4e769ce616c19a7e1'
EXTRA = ['conformance/suites/python/test_delta_' + name + '.py'
         for name in ('controller', 'events', 'replica', 'subscription', 'tools', 'workflow')]


def tracking(state):
    return state.parents[3] / 'ozma-sdk/.git/refs/remotes/origin/main'


def observe(path):
    try:
        if path.resolve() != path:
            raise ValueError('indirect ref')
        raw = consumer_intake.load(path)
        if raw is None:
            return None
        if re.fullmatch(rb'[0-9a-f]{40}\n', raw):
            return raw[:-1].decode()
    except (OSError, RuntimeError, ValueError):
        pass
    return 'invalid'


def report(tip):
    base = dict(tracking=tip, source='local loose origin/main', candidate_ci=None, **sdk_expiry.LIMITS)
    if tip == REV:
        return dict(base, status='compared', modules=50, provider_service_tests=33,
                    passed=dict(baseline=184, both=191), errors=dict(baseline=1, both=0),
                    skipped_per_tree=10, restored=BASE, combined=BOTH)
    if tip in (None, 'invalid'):
        return dict(base, status='tracking_unavailable')
    matrix.require(re.fullmatch('[0-9a-f]{40}', tip))
    return dict(base, status='revision_review_required')


def compare(repo, state, queue, selected, packages):
    matrix.require(matrix.current(state, queue) and sdk_lease_review.current(state, queue))
    patches = [_read(state, queue[k]['file']) for k in ('lease_review', 'sdk_provider_matrix')]
    matrix.require([sha256(p).hexdigest() for p in patches] == [sdk_lease_review.PATCH, matrix.PATCH])
    suites = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        root = Path(scratch).resolve()
        env = dict(PATH='/usr/bin', HOME=str(root), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(root))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        def check(tree):
            matrix.require(git('write-tree') == tree and not git('diff', '--name-only')
                           and not git('ls-files', '--others'))

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), REV)
        git('checkout', '--detach', REV)
        matrix.require(git('rev-parse', 'HEAD^') == matrix.REV and not git('remote'))
        for label, tree in [('baseline', BASE), ('both', BOTH)]:
            if label == 'both':
                for patch in patches:
                    git('apply', '--index', '--whitespace=error', '-', data=patch)
            check(tree)
            suites[label] = sdk_range.selected_tests(root, packages, selected + matrix.EXTRA + EXTRA,
                                                     repaired=label == 'both')
            check(tree)
        for patch in reversed(patches):
            git('apply', '--reverse', '--index', '-', data=patch)
        check(BASE)
    matrix.require(digest(suites) == RESULT)
    return suites


def scope(tip):
    return [tip, REV, RESULT, digest(Path(__file__).read_text())]


def summary(key, tip, result):
    matrix.require(digest(result) == (RESULT if tip == REV else digest(report(tip))))
    return dict(record=key, **report(tip))


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_provider_matrix' not in stages:
        return
    tip = observe(tracking(work.state))
    prior = stages['sdk_range']['record']
    parent = stages['sdk_provider_matrix']['record']
    matrix.validate(work.results[parent])
    matrix.require(digest(work.results[prior]) == sdk_range.RESULT)

    def run():
        if tip != REV:
            return report(tip)
        queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                     sdk_provider_matrix=stages['sdk_provider_matrix'])
        return compare(Path(member['root']), work.state, queue, work.results[prior]['selected'], packages)

    key = work.add('ozma-sdk', KIND, scope(tip), run, parents=[prior, parent], heavy=tip == REV)
    if key in work.results:
        stages['sdk_tip'] = summary(key, tip, work.results[key])


def audit(graph, stages, queue, read, state=None):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    tip = queue['sdk_tip']['tracking']
    parents = {}
    for name, module in [('sdk_range', sdk_range), ('sdk_provider_matrix', matrix)]:
        key = queue[name]['record']
        row = read(key, module.KIND)
        matrix.require(row['digest'] == digest(row['result']) == module.RESULT)
        parents[key] = module.RESULT
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope(tip)), parents=parents))
    row = read(key, KIND)
    matrix.require(digest(row['scope']) == key and row['digest'] == digest(row['result'])
                   and digest(summary(key, tip, row['result'])) == digest(stages['sdk_tip']) == digest(queue['sdk_tip']))
    if state is not None and observe(tracking(state)) != tip:
        raise consumer_intake.InputChanged('reassess local SDK tracking ref')
