"""Check one reviewed SDK descendant without changing portfolio or delivery authority."""
from hashlib import sha256
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from ozagia.core import bundle_regression as regression, diagnostic_suite, sdk_drift, storage_review
from ozagia.core.cursor_boundary import LIMITS, V76
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = 'sdk-successor-regression-v1'
REV = 'fb76a3819b68eff935af79a6699d1c56fc8428c8'
ARCHIVE = '6f35838783179ebfab080700ae5be9a28ebe3eee0277414708605813247c5ff9'
PYTHON = '013de9ae57b618ff33fbc5eb5e9b0cbec8eb3714da69e7bbca094e561215ab77'
MODULES = ['test_' + name for name in ('coauthor', 'discussion', 'infra_feed', 'infrastructure',
                                      'terraform_plan', 'text_edits')]
PARENTS = {regression.KIND: storage_review.REGRESSION, regression.storage_bundle.KIND: regression.BUNDLE}


def scope():
    return [REV, ARCHIVE, regression.scope(), digest(Path(__file__).read_text())]


def report(comparison, selected):
    return dict(revision=REV, archive=ARCHIVE, previous=sdk_drift.NEW, comparison=comparison,
                selected_python=selected, patch=regression.storage_bundle.PIN, publication_authorized=False,
                scope='offline selected suites only; no Terraform execution or SDK acceptance', **LIMITS)


def validate(prior, result):
    selected = result['selected_python']
    expected = report(prior['comparisons'][sdk_drift.NEW], selected)
    if digest(selected) != PYTHON or digest(result) != digest(expected):
        raise ValueError('changed SDK successor comparison')


def compare(state, graph, results, packages):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if graph['snapshot_digest'] != V76 or member['revision'] != regression.REV:
        raise ValueError('changed SDK portfolio baseline')
    root = Path(member['root'])
    prior = results[storage_review.REGRESSION]
    regression.validate(prior)
    bundle = results[regression.BUNDLE]
    path = 'storage-bundle-' + regression.BUNDLE + '.patch'
    patch = _read(state, path)
    regression.verify_patch(state / path, patch)
    if sha256(patch).hexdigest() != regression.storage_bundle.PIN or bundle['patch'] != prior['patch']:
        raise ValueError('changed SDK successor patch')
    git = sdk_drift.delivery.original
    raw = git(root, 'archive', REV, '--', *sdk_drift.NAMES)
    if sha256(raw).hexdigest() != ARCHIVE or git(root, 'merge-base', sdk_drift.NEW, REV).decode().strip() != sdk_drift.NEW:
        raise ValueError('unexpected SDK successor archive')
    objects = Path(git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip()) / 'objects'
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        tree = tmp / REV
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect SDK successor input')
            archive.extractall(tree, filter='data')
        mounts = {name: tree / name for name in sdk_drift.NAMES}
        mounts['packages'] = packages
        # Project only reviewed Python modules into the diagnostic runner's test directory.
        cases = tmp / 'cases'
        dest = cases / 'suites/core'
        dest.mkdir(parents=True)
        for module in MODULES:
            shutil.copyfile(tree / 'conformance/suites/python' / (module + '.py'), dest / (module + '.py'))
        selected = diagnostic_suite.run_suite(dict(conformance=cases, python=mounts['python'], spec=mounts['spec'],
                                                    packages=packages), MODULES, ['test_real_apply'], tmp)
        before = regression.storage_bundle.tree_files(tree)
        baseline = diagnostic_suite.run_suite(mounts, regression.MODULES, regression.EXCLUDE, tmp, objects=objects)
        if digest(selected) != PYTHON or digest(baseline) != regression.BASELINES[sdk_drift.NEW]:
            raise ValueError('unexpected SDK successor baseline')
        subprocess.run(['git', 'apply', '--whitespace=error', '-'], input=patch, cwd=tree, timeout=10,
                       check=True, env=dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1',
                                            GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(tmp)))
        if regression.storage_bundle.tree_files(tree) != {**before, **bundle['files']}:
            raise ValueError('unexpected SDK successor product')
        expanded = diagnostic_suite.run_suite(mounts, [*regression.MODULES, regression.EXTRA], regression.EXCLUDE,
                                              tmp, objects=objects)
    result = report(dict(baseline=baseline, expanded=expanded), selected)
    validate(prior, result)
    return result


def register(work, graph, mounts):
    if work.snapshot == V76 and all(key in work.results for key in PARENTS.values()):
        work.add('ozma-sdk', KIND, scope(), lambda: compare(work.state, graph, work.results, mounts['packages']),
                 parents=list(PARENTS.values()), heavy=True)


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    parents = {k: read(k, kind) for kind, k in PARENTS.items()}
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
            or row['scope']['parents'] != {k: v['digest'] for k, v in parents.items()}):
        raise ValueError('unbound SDK successor comparison')
    validate(parents[storage_review.REGRESSION]['result'], row['result'])
