"""Reconcile a combined owner and consumer run without suppressing owner errors."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import diagnostic_suite, sdk_drift, storage_delivery as delivery
from ozagia.core.cursor_boundary import CONTROL, GAP, LIMITS, REV, SOURCE, V76
from ozagia.core.media_handoff import verify_patch
from ozagia.core.storage_boundaries import CONTROLS, GAPS
from ozagia.core.work_generation import digest

KIND = 'storage-owner-comparison-v1'
PATCH = '85018e7395c81d4954300d645d38f19a3181a02dfc2f7d541215267944d36d38'
PIN = '51e4b7a67a241adde6b5f806a786ddb641cb97a8885f2057ca4fd381c9023d3c'
OWNER = 'test_storage_reference.StorageReference.test_'
TESTS = [OWNER + n for n in ('cursor_scope_and_snapshot', 'open_of_missing_revision', 'pinned_and_follow',
                             'replay_and_lookup', 'retry_uses_canonical_json_bytes')]
REVISIONS = (REV, sdk_drift.NEW)
MODULES = [*delivery.combined.MODULES, 'test_storage_reference']


def scope():
    return [PIN, digest(Path(__file__).read_text()), digest(diagnostic_suite.RUN)]


def inputs(state, graph, results):
    root, patch, files = delivery.prepare(graph, results)
    if sha256(patch).hexdigest() != PIN or results[PATCH]['patch'] != PIN:
        raise ValueError('changed storage review patch')
    verify_patch(state / ('storage-' + PATCH + '.patch'), patch)
    return root, patch, files


def compare(state, graph, results, packages):
    root, patch, files = inputs(state, graph, results)
    comparisons = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        sdk_drift.project(root, tmp)
        for rev in REVISIONS:
            tree = tmp / rev
            mounts = {name: tree / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            baseline = diagnostic_suite.run_suite(mounts, MODULES, [], tmp)
            subprocess.run(['git', 'apply', '--whitespace=error', '-'], cwd=tree, input=patch, check=True,
                           timeout=10, env=dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1',
                                                GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(tmp)))
            if any(sha256((tree / name).read_bytes()).hexdigest() != pin for name, pin in files.items()):
                raise ValueError('changed owner comparison product')
            modules = [*MODULES, delivery.combined.MODULE]
            expanded = diagnostic_suite.run_suite(mounts, modules, [], tmp)
            controls = {}
            for n, pin in {**CONTROLS, 84: CONTROL}.items():
                if n == 29:
                    continue
                lines = (tree / SOURCE).read_bytes().splitlines(True)
                lines[n - 1] = lines[n - 1].replace(b'!=', b'==').replace(b'not in', b'in').replace(b'> 1:', b'>= 1:')
                raw = b''.join(lines)
                if sha256(raw).hexdigest() != pin:
                    raise ValueError('changed storage control')
                controls[str(n)] = diagnostic_suite.run_suite(mounts, modules, [], tmp, overlay=(SOURCE, raw))
            comparisons[rev] = dict(baseline=baseline, expanded=expanded, controls=controls)
    return dict(comparisons=comparisons, patch=PIN, excluded=[29], coverage_credit=False,
                scope='private owner and consumer comparison', **LIMITS)


def validate(delivered, observations, result):
    expected = {}
    for rev in REVISIONS:
        prior = delivered['comparisons'][rev]
        def include_owner(row):
            tests = row['tests'][:22] + TESTS + row['tests'][22:]
            return dict(row, tests=tests, count=len(tests))

        controls = {}
        for line, row in prior['controls'].items():
            obs = observations[line]
            if obs['tests'] != TESTS or obs['excluded'] or obs['count'] != len(TESTS):
                raise ValueError('changed owner suite')
            failed = row['failed_tests']
            split = sum(name.startswith('test_authority_boundaries.') for name in failed)
            controls[line] = dict(include_owner(row), failures=len(failed) + len(obs['failed_tests']),
                                  failed_tests=failed[:split] + obs['failed_tests'] + failed[split:],
                                  errors=obs['errors'], details=obs['details'])
        expected[rev] = dict(baseline=include_owner(prior['baseline']), expanded=include_owner(prior['expanded']),
                             controls=controls)
    if digest(result) != digest(dict(comparisons=expected, patch=PIN, excluded=[29], coverage_credit=False,
                                     scope='private owner and consumer comparison', **LIMITS)):
        raise ValueError('changed storage owner evidence')


def dependencies(read):
    rows = {key: read(key, kind) for kind, key in delivery.PARENTS.items()}
    rows[PATCH] = read(PATCH, delivery.KIND)
    rows[GAP] = read(GAP, 'consumer-gap-v1')
    observations = {'84': dict(tests=TESTS, count=5, excluded=[], failed_tests=[TESTS[0]], errors=[], details=[])}
    for n, key in GAPS.items():
        if n == 29:
            continue
        rows[key] = read(key, 'consumer-gap-v1')
        parent, = rows[key]['scope']['parents']
        rows[parent] = read(parent, 'diagnose-v1')
        observations[str(n)] = rows[parent]['result']['observation']
    return rows, observations


def register(work, graph, mounts):
    if work.snapshot != V76 or PATCH not in work.results:
        return
    from ozagia.core.bootstrap_review import read_record
    rows, observations = dependencies(lambda key, kind: read_record(work.folder, key, work.snapshot))

    def run():
        result = compare(work.state, graph, work.results, mounts['packages'])
        validate(work.results[PATCH], observations, result)
        return result

    work.add('ozma-sdk', KIND, scope(), run, heavy=True, parents=list(rows))


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    rows, observations = dependencies(read)
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
            or row['scope']['parents'] != {k: v['digest'] for k, v in rows.items()}):
        raise ValueError('unbound storage owner review')
    validate(rows[PATCH]['result'], observations, row['result'])
