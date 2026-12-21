"""Check coexistence and reverse-order rollback of four private SDK proposals."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile

from ozagia.core import sdk_dispatch_tests, sdk_local_dispatch, sdk_lost_ack, sdk_optional
from ozagia.core import sdk_provider_matrix as matrix, sdk_range, sdk_successors, storage_review
from ozagia.core.sdk_provider_matrix import require
from ozagia.core.work_generation import digest

REV = sdk_lost_ack.REV
TREES = ['addcbac93ad4ba703d8b9fb518020723e2d0526c', 'fdc5d2b5798215a1474f150d6cb920ca4c195caa',
         'fccbfcd4a6a8cfb2e69ef8c6916c61bbc4a464dc', '25ec231b839714e642c505f94e2a20b768854e6f',
         'b236de2ad5fb21d5a5fc273b738f394691a79f7c']
PATCHES = dict(lease_review=matrix.sdk_lease_review.PATCH, sdk_provider_matrix=matrix.PATCH,
               sdk_dispatch_tests=sdk_dispatch_tests.PATCH, storage_review=storage_review.storage_bundle.PIN)
SUPPLEMENT = 'conformance/suites/core/test_storage_supplement.py'
XML = '2ca447d399fc416772262494a3e4f3edf3038a7fd86a0834676802fe1d735309'
KIND = 'sdk-private-stack-v1'
RESULT = 'eacade25def1a3682cd62fc0d022aff54e54432495dac04364364f0354f2d688'
PARENTS = {
    'sdk_range': (sdk_range.KIND, sdk_range.RESULT),
    'sdk_lost_ack': (sdk_lost_ack.KIND, sdk_lost_ack.RESULT),
    'sdk_dispatch_tests': (sdk_dispatch_tests.KIND, sdk_dispatch_tests.RESULT),
    'sdk_provider_matrix': (matrix.KIND, matrix.RESULT),
    'lease_review': ('sdk-lease-lock-verification-v1', 'cfda92fcb1f25de6229192d89bf08fc3410783f4b6ffde7127c3dd3e9251b69c'),
    'storage_review': ('storage-review-bundle-v1', '8890cc542f51244ebf80156802f3efe832375c8be4c78fb934533aca503ca947'),
}


def selection(original):
    extra = 'blocks graph_sync history renew word_patch xlsx calc devices media merge reports webhook'
    paths = sdk_successors.selection(sdk_successors.SECOND, original) + [
        'conformance/suites/python/test_delta_' + k + '.py' for k in extra.split()]
    paths += [sdk_dispatch_tests.TEST, 'conformance/suites/core/test_authority_boundaries.py',
              'conformance/suites/core/test_storage_reference.py']
    require(len(set(paths)) == len(paths) == 79 and SUPPLEMENT not in paths)
    return paths


def dependencies(tmp, packages):
    extra = tmp / 'extra'
    home = Path.home()
    subprocess.run([home / '.local/bin/uv', '--no-config', 'pip', 'install', '--offline', '--no-build',
                    '--no-deps', '--link-mode', 'copy', '--python', '/usr/bin/python3', '--target', extra,
                    *sdk_optional.PINS], cwd=tmp, env=dict(HOME=str(home), PATH='/usr/bin', TMPDIR=str(tmp)),
                   capture_output=True, timeout=60, check=True)
    sdk_optional.verify(extra)
    xml = tmp / 'xml'
    subprocess.run([home / '.local/bin/uv', '--no-config', 'pip', 'install', '--offline', '--no-build',
                    '--no-deps', '--link-mode', 'copy', '--python', '/usr/bin/python3', '--target', xml,
                    'lxml==6.2.1'], cwd=tmp, env=dict(HOME=str(home), PATH='/usr/bin', TMPDIR=str(tmp)),
                   capture_output=True, timeout=60, check=True)
    require(not any(p.is_symlink() for p in xml.rglob('*')) and digest({
        str(p.relative_to(xml)): sha256(p.read_bytes()).hexdigest() for p in xml.rglob('*') if p.is_file()
    }) == XML)
    merged = shutil.copytree(packages, tmp / 'packages', symlinks=True)
    require(not any(p.is_symlink() for p in merged.rglob('*')))
    for package in (*extra.iterdir(), *xml.iterdir()):
        if package.is_dir() and package.name != 'bin':
            shutil.copytree(package, merged / package.name)
    return merged


def compare(repo, state, queue, packages, original):
    return run_comparison(repo, state, queue, packages, REV, sdk_local_dispatch.REV,
                          TREES, PATCHES, selection(original), [SUPPLEMENT])


def run_comparison(repo, state, queue, packages, revision, parent, trees, pins, selected, added):
    require(matrix.current(state, queue) and matrix.sdk_lease_review.current(state, queue)
            and storage_review.current(state, queue))
    patches = [matrix._read(state, queue[name]['file']) for name in pins]
    require([sha256(raw).hexdigest() for raw in patches] == list(pins.values()) and len(trees) == len(pins) + 1)
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        merged = dependencies(tmp, packages)
        root = tmp / 'sdk'
        root.mkdir()
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(tmp))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        def check(index):
            require(git('write-tree') == trees[index] and not git('diff', '--name-only')
                    and not git('ls-files', '--others') and git('rev-parse', 'HEAD') == revision)

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), revision)
        git('checkout', '--detach', revision)
        require(git('rev-parse', 'HEAD^') == parent and not git('remote'))
        check(0)
        baseline = sdk_range.selected_tests(root, merged, selected)
        check(0)
        for i, patch in enumerate(patches):
            git('apply', '--index', '--whitespace=error', '-', data=patch)
            check(i + 1)
        candidate = sdk_range.selected_tests(root, merged, selected + added, repaired=True)
        check(len(patches))
        for i in reversed(range(len(patches))):
            git('apply', '--reverse', '--index', '-', data=patches[i])
            check(i)
        restored = sdk_range.selected_tests(root, merged, selected)
        check(0)
        require(restored == baseline)
        return dict(baseline=baseline, candidate=candidate, restored=restored, trees=trees, revision=revision)


def validate(result):
    base, candidate = result['baseline'], result['candidate']
    require(result['revision'] == REV and result['trees'] == TREES and result['restored'] == base
            and base['errors'] == ['test_ozma_s3.Visibility.test_rclone'] and base['rclone_status'] == 501
            and candidate['errors'] == [] and base['skipped'] == candidate['skipped']
            and len(set(base['passed'])) == len(base['passed'])
            and len(set(candidate['passed'])) == len(candidate['passed'])
            and set(base['passed'] + base['errors']) < set(candidate['passed']))


def summary(key, result):
    validate(result)
    require(digest(result) == RESULT)
    return dict(record=key, revision=REV, patches=PATCHES, combined=TREES[-1], restored=TREES[0],
                passed={k: len(result[k]['passed']) for k in ('baseline', 'candidate', 'restored')},
                original_errors=result['baseline']['errors'], skipped=result['candidate']['skipped'],
                scope='private combined SDK tests and rollback only', candidate_ci=None,
                status='awaiting_independent_review', **matrix.sdk_expiry.LIMITS)


def scope():
    return [REV, TREES, PATCHES, XML, sdk_optional.INVENTORY, RESULT, digest(Path(__file__).read_text())]


def register(work, graph, stages):
    if work.snapshot != storage_review.V76 or not PARENTS.keys() <= stages.keys():
        return
    parents = [stages[name]['record'] for name in PARENTS]
    if not all(key in work.results for key in parents):
        return
    for key, (_, pin) in zip(parents, PARENTS.values(), strict=True):
        require(digest(work.results[key]) == pin)
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    packages = work.state.parents[2] / '.sdk-delivery-build/conformance-ci/lib/python3.12/site-packages'

    def run():
        original = work.results[stages['sdk_range']['record']]['selected']
        result = compare(Path(member['root']), work.state, stages, packages, original)
        validate(result)
        require(digest(result) == RESULT)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, parents=parents, heavy=True)
    if key in work.results:
        stages['sdk_stack'] = summary(key, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != storage_review.V76:
        return
    parents = {}
    for name, (kind, pin) in PARENTS.items():
        address = queue[name]['record']
        row = read(address, kind)
        require(row['digest'] == digest(row['result']) == pin and address == stages[name]['record'])
        parents[address] = pin
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=storage_review.V76,
                      inputs=digest(scope()), parents=parents))
    row = read(key, KIND)
    require(digest(row['scope']) == key and row['digest'] == RESULT and digest(summary(key, row['result']))
            == digest(stages['sdk_stack']) == digest(queue['sdk_stack']))
