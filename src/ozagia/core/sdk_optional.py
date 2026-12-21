"""Reconcile optional SDK tests against the original skips and provider run."""
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import migration_delivery, sdk_context_bridge as bridge, sdk_provider_matrix as matrix
from ozagia.core import sdk_range, sdk_tip
from ozagia.core.work_generation import digest

KIND = 'sdk-optional-coverage-v1'
RESULT = '9cf6c1029c828b34bb31d667de5e4f92779b93a3ecc66b5ae458541a600e0be8'
INVENTORY = '6dce2538ab5b1cafe472c1f829f40807d291628b0b7a187dca0a83bb6f9d30e5'
PINS = ['boto3==1.45.5', 'botocore==1.45.5', 'jmespath==1.1.0', 'python-dateutil==4.0.0',
        's3transfer==0.19.4', 'tzdata==2026.6', 'urllib3==2.8.1', 'z3-solver==5.5.0.0']


def verify(packages):
    files = {}
    for path in packages.rglob('*'):
        matrix.require(not path.is_symlink())
        if path.is_dir() or path == packages / '.lock':
            continue
        matrix.require(path.is_file())
        files[str(path.relative_to(packages))] = sha256(path.read_bytes()).hexdigest()
    matrix.require(digest(files) == INVENTORY)


def run(repo, state, queue):
    matrix.require(matrix.current(state, queue) and matrix.sdk_lease_review.current(state, queue))
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        packages = tmp / 'packages'
        home = Path.home()
        subprocess.run([home / '.local/bin/uv', '--no-config', 'pip', 'install', '--offline', '--no-build',
                        '--no-deps', '--link-mode', 'copy', '--python', '/usr/bin/python3', '--target', packages, *PINS],
                       cwd=tmp, env=dict(HOME=str(home), PATH='/usr/bin', TMPDIR=str(tmp)),
                       capture_output=True, timeout=60, check=True)
        verify(packages)
        root = tmp / 'sdk'
        root.mkdir()
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(tmp))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), sdk_tip.REV)
        git('checkout', '--detach', sdk_tip.REV)
        matrix.require(git('write-tree') == sdk_tip.BASE)
        for name in ('lease_review', 'sdk_provider_matrix'):
            patch = matrix._read(state, queue[name]['file'])
            matrix.require(sha256(patch).hexdigest() == queue[name]['patch'])
            git('apply', '--index', '--whitespace=error', '-', data=patch)
        matrix.require(git('write-tree') == sdk_tip.BOTH and not git('diff', '--name-only'))
        result = sdk_range.selected_tests(root, packages, ['conformance/suites/python/test_graph_proof.py',
                                                           sdk_range.TEST], repaired=True)
        verify(packages)
        matrix.require(digest(result) == RESULT)
        return result


def coverage(prior, remaining, result):
    passed = set(prior['passed']) | {bridge.CASE}
    cases = set(result['passed'])
    pending = set(remaining)
    matrix.require(not result['errors'] and not result['skipped'] and len(cases) == len(result['passed'])
                   and not passed.intersection(pending) and cases <= passed | pending
                   and len(cases & pending) == 4)
    return dict(additional=sorted(cases & pending), unique_passed=len(passed | cases),
                remaining_skips=sorted(pending - cases))


def summary(key, prior, provider, result):
    remaining = bridge.reconcile(prior, provider)
    matrix.require(digest(result) == RESULT)
    return dict(record=key, revision=sdk_tip.REV, tree=sdk_tip.BOTH, dependencies=INVENTORY,
                scope='union of isolated runs', **coverage(prior['both'], remaining, result), **matrix.sdk_expiry.LIMITS)


def scope():
    return [PINS, INVENTORY, RESULT, digest(Path(__file__).read_text())]


def register(work, stages, member):
    if work.snapshot != migration_delivery.V76 or 'sdk_context_bridge' not in stages:
        return
    parents = [stages[name]['record'] for name in ('sdk_tip', 'sdk_context_bridge')]
    prior, provider = (work.results[key] for key in parents)
    bridge.reconcile(prior, provider)
    queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                 sdk_provider_matrix=stages['sdk_provider_matrix'])
    key = work.add('ozma-sdk', KIND, scope(), lambda: run(Path(member['root']), work.state, queue),
                   parents=parents, heavy=True)
    if key in work.results:
        stages['sdk_optional'] = summary(key, prior, provider, work.results[key])


def audit(graph, stages, queue, read):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    if queue['sdk_tip']['tracking'] != sdk_tip.REV:
        matrix.require(all('sdk_optional' not in src for src in (stages, queue)))
        return
    tip, context = (queue[name]['record'] for name in ('sdk_tip', 'sdk_context_bridge'))
    prior = read(tip, sdk_tip.KIND)
    provider = read(context, bridge.KIND)
    matrix.require(prior['digest'] == sdk_tip.RESULT and provider['digest'] == bridge.RESULT)
    key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                      inputs=digest(scope()), parents={tip: sdk_tip.RESULT, context: bridge.RESULT}))
    row = read(key, KIND)
    expected = summary(key, prior['result'], provider['result'], row['result'])
    matrix.require(digest(row['scope']) == key and row['digest'] == RESULT and digest(expected)
                   == digest(stages['sdk_optional']) == digest(queue['sdk_optional']))
