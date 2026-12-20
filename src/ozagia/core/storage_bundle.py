"""Reapply the complete storage test patch before private review export."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import diagnostic_suite, owner_repair, sdk_drift, storage_delivery, storage_owner
from ozagia.core.cursor_boundary import LIMITS, V76
from ozagia.core.media_handoff import verify_patch
from ozagia.core.selection_history import OWNER_TEST
from ozagia.core.work_generation import digest

KIND = 'storage-review-bundle-v1'
PIN = 'd2bcca6428cde11ba07659c730bdeedc089ce316ceef3f801e74a3f3eab0c435'
PARENTS = {
    **storage_delivery.PARENTS,
    storage_delivery.KIND: storage_owner.PATCH,
    storage_owner.KIND: owner_repair.PARENT,
    owner_repair.KIND: 'e681052bcc37e48b08fea57f76ede5d1c29bce05feda40b5dfba8b52b05b67d7',
    owner_repair.CHECK: '8b2d589e158258a84f8003e7532f9d0eba6e0549be625d279c640077051ae7ab',
}


def scope():
    return [PIN, digest(Path(__file__).read_text()), digest(diagnostic_suite.RUN)]


def prepare(state, graph, results):
    root, original, files = storage_owner.inputs(state, graph, results)
    proposal = results[PARENTS[owner_repair.KIND]]
    check = results[PARENTS[owner_repair.CHECK]]
    if digest(proposal) != digest(owner_repair.propose(graph, results)):
        raise ValueError('changed storage owner proposal')
    owner_repair.validate(results[owner_repair.PARENT], proposal, check)
    patch = original + proposal['patch'].encode()
    if sha256(patch).hexdigest() != PIN:
        raise ValueError('changed combined storage patch')
    return root, patch, {**files, OWNER_TEST: proposal['candidate']}, check


def tree_files(tree):
    return {str(path.relative_to(tree)): sha256(path.read_bytes()).hexdigest()
            for path in tree.rglob('*') if path.is_file()}


def compare(root, patch, files, packages, state):
    observations = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        sdk_drift.project(root, tmp)
        for rev in storage_owner.REVISIONS:
            tree = tmp / rev
            before = tree_files(tree)
            subprocess.run(['git', 'apply', '--whitespace=error', '-'], input=patch, cwd=tree, timeout=10,
                           check=True, env=dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1',
                                                GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(tmp)))
            if tree_files(tree) != {**before, **files}:
                raise ValueError('unexpected storage patch output')
            mounts = {name: tree / name for name in sdk_drift.NAMES}
            mounts['packages'] = packages
            modules = [*storage_owner.MODULES, storage_delivery.combined.MODULE]
            observations[rev] = diagnostic_suite.run_suite(mounts, modules, [], tmp)
    return observations


def report(files, check, observations):
    if (set(files) != {OWNER_TEST, storage_delivery.repair.FILE, storage_delivery.EXTRA}
            or digest(observations) != digest({rev: check['comparisons'][rev]['baseline']
                                               for rev in storage_owner.REVISIONS})):
        raise ValueError('unverified storage bundle')
    return dict(files=files, patch=PIN, observations=observations, verification=PARENTS[owner_repair.CHECK],
                excluded=[29], coverage_credit=False, publication_authorized=False,
                scope='private three-file SDK test patch', **LIMITS)


def register(work, graph, mounts):
    if work.snapshot != V76 or not all(k in work.results for k in PARENTS.values()):
        return

    def run():
        root, patch, files, check = prepare(work.state, graph, work.results)
        observations = compare(root, patch, files, mounts['packages'], work.state)
        result = report(files, check, observations)
        storage_delivery.export(work.state / ('storage-bundle-' + key + '.patch'), patch)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, heavy=True, parents=list(PARENTS.values()))


def validate(files, check, result):
    if digest(result) != digest(report(files, check, result['observations'])):
        raise ValueError('changed storage bundle')


def audit(state, graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    parents = {k: read(k, kind) for kind, k in PARENTS.items()}
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
            or row['scope']['parents'] != {k: v['digest'] for k, v in parents.items()}):
        raise ValueError('unbound storage bundle')
    _, patch, files, check = prepare(state, graph, {k: v['result'] for k, v in parents.items()})
    validate(files, check, row['result'])
    verify_patch(state / ('storage-bundle-' + key + '.patch'), patch)
