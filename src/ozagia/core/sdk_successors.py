"""Compare reviewed collaboration and authority revisions without executing unknown tips."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile

from ozagia.core import migration_delivery, sdk_optional, sdk_provider_matrix as matrix, sdk_range, sdk_tip
from ozagia.core.work_generation import digest

KIND = 'sdk-successor-comparison-v1'
FIRST = '39a833e78be619ae1cb382f2d5a05d40b75cc8c5'
SECOND = '65ceaf301141e1755343018aee2bc5289b09d1a0'
PINS = {
    FIRST: (sdk_tip.REV, 'd7d1b3c749b1a4c285ee408d778f544c2784b77d', 'ac1d3c4838d640a8027421302e50af51fa60382d',
            '5a244461dedebc01a5963461aa61457f7ababa513f595b37f0592551c2747674'),
    SECOND: (FIRST, 'e51db863bdb6ce97db8c4930a356b7255378645d', '44c9df9b2bbed1c017275ffd3fb57068adb00fb4',
             '23368565225a773a0d520443d909d586717a00155fb5317006feae5b30a82ce4'),
}


def selection(rev, original):
    matrix.require(rev in PINS and len(original) == 40)
    suffixes = 'anchors collaboration delivery dispatch docx offline projection recipe'.split()
    if rev == SECOND:
        suffixes.extend('journal sharepoint sheet structure structured'.split())
    selected = original + matrix.EXTRA + sdk_tip.EXTRA + [
        'conformance/suites/python/test_delta_' + name + '.py' for name in suffixes]
    if rev == SECOND:
        selected.append('conformance/suites/python/test_coauthor_changes.py')
    matrix.require(len(set(selected)) == len(selected) and not any(p.endswith('_live.py') for p in selected))
    return selected


def compare(repo, state, queue, packages, rev, original):
    selected = selection(rev, original)
    parent, base, both, expected = PINS[rev]
    matrix.require(matrix.current(state, queue) and matrix.sdk_lease_review.current(state, queue))
    patches = [matrix._read(state, queue[name]['file']) for name in ('lease_review', 'sdk_provider_matrix')]
    matrix.require([sha256(p).hexdigest() for p in patches] == [matrix.sdk_lease_review.PATCH, matrix.PATCH])
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch).resolve()
        extra = tmp / 'optional'
        home = Path.home()
        subprocess.run([home / '.local/bin/uv', '--no-config', 'pip', 'install', '--offline', '--no-build',
                        '--no-deps', '--link-mode', 'copy', '--python', '/usr/bin/python3', '--target', extra,
                        *sdk_optional.PINS], cwd=tmp, env=dict(HOME=str(home), PATH='/usr/bin', TMPDIR=str(tmp)),
                       capture_output=True, timeout=60, check=True)
        sdk_optional.verify(extra)
        merged = shutil.copytree(packages, tmp / 'packages', symlinks=True)
        matrix.require(not any(p.is_symlink() for p in merged.rglob('*')))
        for package in extra.iterdir():
            if package.is_dir() and package.name != 'bin':
                shutil.copytree(package, merged / package.name)
        root = tmp / 'sdk'
        root.mkdir()
        env = dict(PATH='/usr/bin', HOME=str(tmp), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='file', TMPDIR=str(tmp))

        def git(*args, data=None):
            return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, env=env,
                                  timeout=45, check=True).stdout.decode().strip()

        def check(tree):
            matrix.require(git('write-tree') == tree and not git('diff', '--name-only')
                           and not git('ls-files', '--others'))

        git('init', '--template=', '-b', 'private-review')
        git('fetch', '--no-tags', '--no-recurse-submodules', str(repo.resolve()), rev)
        git('checkout', '--detach', rev)
        matrix.require(git('rev-parse', 'HEAD^') == parent and not git('remote'))
        check(base)
        baseline = sdk_range.selected_tests(root, merged, selected)
        for patch in patches:
            git('apply', '--index', '--whitespace=error', '-', data=patch)
        check(both)
        repaired = sdk_range.selected_tests(root, merged, selected, repaired=True)
        for patch in reversed(patches):
            git('apply', '--reverse', '--index', '-', data=patch)
        check(base)
        result = dict(baseline=baseline, both=repaired)
        matrix.require(digest(result) == expected)
        return result


def scope(rev):
    return [rev, PINS[rev], sdk_optional.INVENTORY, digest(Path(__file__).read_text())]


def summary(key, rev, result):
    _, base, both, expected = PINS[rev]
    matrix.require(digest(result) == expected)
    return dict(record=key, revision=rev, combined=both, restored=base, modules=58 if rev == FIRST else 64,
                passed={name: len(row['passed']) for name, row in result.items()},
                baseline_errors=result['baseline']['errors'], remaining_skips=result['both']['skipped'],
                candidate_ci=None, **matrix.sdk_expiry.LIMITS)


def register(work, stages, member, packages):
    if work.snapshot != migration_delivery.V76 or 'sdk_optional' not in stages:
        return
    source = stages['sdk_range']['record']
    parent = stages['sdk_optional']['record']
    matrix.require(digest(work.results[source]) == sdk_range.RESULT and digest(work.results[parent]) == sdk_optional.RESULT)
    queue = dict(snapshot=work.snapshot, lease_review=stages['lease_review'],
                 sdk_provider_matrix=stages['sdk_provider_matrix'])
    for name, rev in [('sdk_collaboration', FIRST), ('sdk_authority', SECOND)]:
        def run(revision=rev):
            return compare(Path(member['root']), work.state, queue, packages, revision, work.results[source]['selected'])

        key = work.add('ozma-sdk', KIND, scope(rev), run, parents=[source, parent], heavy=True)
        if key not in work.results:
            return
        stages[name] = summary(key, rev, work.results[key])
        parent = key


def audit(graph, stages, queue, read, *, complete=False):
    if graph['snapshot_digest'] != migration_delivery.V76:
        return
    for name, rev, previous, kind, expected in [
        ('sdk_collaboration', FIRST, 'sdk_optional', sdk_optional.KIND, sdk_optional.RESULT),
        ('sdk_authority', SECOND, 'sdk_collaboration', KIND, PINS[FIRST][-1]),
    ]:
        if not complete and name not in stages and name not in queue:
            continue
        source, parent = queue['sdk_range']['record'], queue[previous]['record']
        for address, job, pin in [(source, sdk_range.KIND, sdk_range.RESULT), (parent, kind, expected)]:
            proof = read(address, job)
            matrix.require(proof['digest'] == digest(proof['result']) == pin)
        key = digest(dict(project='ozma-sdk', kind=KIND, snapshot=migration_delivery.V76,
                          inputs=digest(scope(rev)), parents={source: sdk_range.RESULT, parent: expected}))
        row = read(key, KIND)
        matrix.require(digest(row['scope']) == key and row['digest'] == PINS[rev][-1]
                       and digest(summary(key, rev, row['result'])) == digest(stages[name]) == digest(queue[name]))
