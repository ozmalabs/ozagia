"""Check independent and combined SDK changes on the reviewed provider revision."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core import migration_delivery, sdk_delta, sdk_expiry, sdk_lease_review, sdk_range, storage_delivery
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = 'sdk-provider-matrix-v1'
REV = '4059406d454e2965e11ac9be1ac68365283bb523'
PATCH = '33f1eb5254927d5eebb94df5d4466e88dc7cbaf10af6284ea845bc9f32e96575'
RESULT = 'dc62dd5cb72703845a0e6e50a4c7a3287b3b1e83b2df9b849352d01b3d85a883'
TREES = dict(baseline='353abc0f979c00f76a21da11548ce131e21cb53c',
             candidate='36ec81ecd28aca591b661c9448e2797a4d2d7ac5',
             s3='d6ae99016b192870ab6a7b1632164f832cab30d4',
             both='46b3dd33f89ccb9c924cc5796e66238f1e642343')
EXTRA = ['conformance/suites/python/test_delta_' + name + '.py'
         for name in ('etcd', 'kube', 'rollout', 'scheduler')]


def require(ok):
    if not ok:
        raise ValueError('unexpected SDK provider comparison')


def validate(results):
    require(digest(results) == RESULT)


def compare(repo, state, link, parent, packages):
    require(digest(parent) == sdk_range.RESULT and sdk_lease_review.current(
        state, dict(snapshot=migration_delivery.V76, lease_review=link)))
    lease = _read(state, link['file'])
    s3 = parent['separate_s3_proposal']['patch'].encode()
    require(sha256(s3).hexdigest() == PATCH and sha256(lease).hexdigest() == sdk_lease_review.PATCH)
    selected = parent['selected'] + EXTRA
    results = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        root = Path(scratch).resolve()
        env = dict(PATH='/usr/bin', HOME=str(root), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(root))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        def check_tree(name):
            require(git('write-tree') == TREES[name] and not git('diff', '--name-only')
                    and not git('ls-files', '--others'))

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), REV)
        git('checkout', '--detach', REV)
        require(git('rev-parse', 'HEAD^') == sdk_delta.REV and not git('remote'))
        for name, patches in [('baseline', []), ('candidate', [lease]), ('s3', [s3]), ('both', [s3, lease])]:
            for patch in patches:
                git('apply', '--index', '--whitespace=error', '-', data=patch)
            check_tree(name)
            results[name] = sdk_range.selected_tests(root, packages, selected, repaired=name in ('s3', 'both'))
            check_tree(name)
            for patch in reversed(patches):
                git('apply', '--index', '--reverse', '-', data=patch)
            check_tree('baseline')
    validate(results)
    return results, s3


def summary(key):
    require(re.fullmatch('[a-f0-9]{64}', key))
    return dict(record=key, revision=REV, trees=TREES, restored=TREES['baseline'], file=f's3-{key}.patch',
                patch=PATCH, lease_patch=sdk_lease_review.PATCH, modules=44, provider_tests=17,
                passed=dict(baseline=168, candidate=173, s3=170, both=175), skipped_per_tree=10,
                errors=dict(baseline=1, candidate=1, s3=0, both=0), hosted_candidate_ci=None,
                status='awaiting_independent_review', **sdk_expiry.LIMITS)


def current(state, queue):
    if 'sdk_provider_matrix' not in queue:
        return True
    try:
        link = queue['sdk_provider_matrix']
        require(queue['snapshot'] == migration_delivery.V76 and digest(link) == digest(summary(link['record'])))
        raw = _read(state, link['file'])
        storage_delivery.verify_patch(state / link['file'], raw)
        return sha256(raw).hexdigest() == PATCH
    except (ValueError, TypeError, KeyError, OSError):
        return False


def scope():
    return [REV, TREES, PATCH, RESULT, digest(Path(__file__).read_text())]


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_range' not in stages:
        return
    parent = stages['sdk_range']['record']

    def run():
        results, patch = compare(Path(member['root']), work.state, stages['lease_review'], work.results[parent], packages)
        storage_delivery.export(work.state / summary(key)['file'], patch)
        return results

    key = work.add('ozma-sdk', KIND, scope(), run, parents=[parent], heavy=True)
    if key in work.results:
        validate(work.results[key])
        stages['sdk_provider_matrix'] = summary(key)


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    parent = queue['sdk_range']['record']
    proof = read(parent, sdk_range.KIND)
    require(proof['digest'] == digest(proof['result']) == sdk_range.RESULT)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents={parent: sdk_range.RESULT}))
    row = read(key, KIND)
    validate(row['result'])
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(summary(key))
            == digest(stages['sdk_provider_matrix']) == digest(queue['sdk_provider_matrix']))
