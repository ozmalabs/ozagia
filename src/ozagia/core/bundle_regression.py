"""Offline regression comparison of the reviewed SDK storage test bundle."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import diagnostic_suite, sdk_drift, storage_bundle
from ozagia.core.cursor_boundary import LIMITS, REV, V76
from ozagia.core.media_handoff import verify_patch
from ozagia.core.work_generation import digest

KIND = 'storage-bundle-regression-v1'
BUNDLE = 'e3d70c6c22d02b4e4fbd8f6b1bdf5f63d0b5b68f76a2378f203acebcad5df2a2'
BASELINES = {
    REV: 'd61e2f0c4b6cc01be52ea59beab432f2e3b21063b2fd7c5a50ba888bbd764928',
    sdk_drift.NEW: 'f1ea1bef31ff8a7d5e49e0b9b4074e37be4cfed522a995f97e8378ba86afad9d',
}
MODULES = ['test_' + name for name in '''sdk_graph sdk_record_fields sdk_record_compare sdk_operations
sdk_operation_links sdk_prose_anchors resource_lease sdk_consumer_attestation sdk_snapshot_diff
sdk_obligations aperture_cost session_grant_laws session_temporal_laws lease_temporal_laws
schema_migrations storage_query ozmafs service_dispatch lease_request_binding application_interaction
sdk_rationale sdk_rationale_report sdk_rationale_anchors application_task_binding authority_boundaries
storage_reference profile_qualification_matrix'''.split()]
EXCLUDE = ['test_native_gio_activation']
EXTRA = 'test_storage_supplement'
CASES = [EXTRA + '.StorageSupplement.test_' + name for name in
         ('caller', 'conflict', 'final_page', 'receipt', 'stale', 'terminal_cursor', 'unavailable')]


def scope():
    return [storage_bundle.PIN, digest(Path(__file__).read_text()), digest(Path(diagnostic_suite.__file__).read_text())]


def validate(result):
    expected = {}
    for rev, pin in BASELINES.items():
        base = result['comparisons'][rev]['baseline']
        if digest(base) != pin:
            raise ValueError('changed SDK regression baseline')
        expected[rev] = dict(baseline=base, expanded=dict(base, count=217, tests=base['tests'] + CASES))
    if digest(result) != digest(dict(comparisons=expected, patch=storage_bundle.PIN,
                                     scope='offline SDK regression only', publication_authorized=False, **LIMITS)):
        raise ValueError('changed SDK regression evidence')


def compare(state, graph, bundle, packages):
    member, = [m for m in graph['members'] if m['id'] == 'ozma-sdk']
    if graph['snapshot_digest'] != V76 or member['revision'] != REV or bundle['patch'] != storage_bundle.PIN:
        raise ValueError('unbound regression inputs')
    path = state / ('storage-bundle-' + BUNDLE + '.patch')
    from ozagia.core.renewal_review import _read
    patch = _read(state, path.name)
    if sha256(patch).hexdigest() != storage_bundle.PIN:
        raise ValueError('changed regression patch')
    verify_patch(path, patch)
    root = Path(member['root'])
    objects = Path(sdk_drift.delivery.original(root, 'rev-parse', '--path-format=absolute',
                                               '--git-common-dir').decode().strip()) / 'objects'
    comparisons = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        sdk_drift.project(root, tmp)
        for rev in BASELINES:
            tree = tmp / rev
            mounts = {name: tree / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            before = storage_bundle.tree_files(tree)
            baseline = diagnostic_suite.run_suite(mounts, MODULES, EXCLUDE, tmp, objects=objects)
            if digest(baseline) != BASELINES[rev]:
                raise ValueError('unverified SDK regression baseline')
            subprocess.run(['git', 'apply', '--whitespace=error', '-'], input=patch, cwd=tree, timeout=10,
                           check=True, env=dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1',
                                                GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(tmp)))
            if storage_bundle.tree_files(tree) != {**before, **bundle['files']}:
                raise ValueError('changed regression product')
            expanded = diagnostic_suite.run_suite(mounts, [*MODULES, EXTRA], EXCLUDE, tmp, objects=objects)
            comparisons[rev] = dict(baseline=baseline, expanded=expanded)
    result = dict(comparisons=comparisons, patch=storage_bundle.PIN, scope='offline SDK regression only',
                  publication_authorized=False, **LIMITS)
    validate(result)
    return result


def register(work, graph, mounts):
    if work.snapshot == V76 and BUNDLE in work.results:
        work.add('ozma-sdk', KIND, scope(), lambda: compare(work.state, graph, work.results[BUNDLE], mounts['packages']),
                 parents=[BUNDLE], heavy=True)


def audit(graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    bundle = read(BUNDLE, storage_bundle.KIND)
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
            or row['scope']['parents'] != {BUNDLE: bundle['digest']}):
        raise ValueError('unbound storage regression')
    validate(row['result'])
