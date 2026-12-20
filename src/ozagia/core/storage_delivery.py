"""Verify an offline, test-only SDK patch on two reviewed Git archives."""
import difflib
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from ozagia.core import diagnostic_suite, receipt_repair as repair, sdk_drift, storage_combined as combined
from ozagia.core.cursor_boundary import CONTROL, LIMITS, REV, SOURCE, V76
from ozagia.core.media_handoff import verify_patch
from ozagia.core.storage_boundaries import CONTROLS
from ozagia.core.work_generation import digest

KIND = 'storage-review-patch-v1'
NEW = sdk_drift.NEW
EXTRA = 'conformance/suites/core/test_storage_supplement.py'
PARENTS = {
    combined.KIND: repair.PARENT,
    repair.KIND: 'a75df01cca62790922cd701a43212d4cf65c70ebb96a50d06fcce085062771e4',
    repair.CHECK: '4fbf01d851b80a620f6b59f3f4fd627817679d1899a543720c9753b73144d595',
}


def scope():
    return [sdk_drift.ARCHIVES, digest(Path(__file__).read_text()), digest(diagnostic_suite.RUN)]


def prepare(graph, results):
    parent, proposal, check = (results[k] for k in PARENTS.values())
    repair.validate(parent, check)
    if digest(proposal) != digest(repair.propose(graph, parent)):
        raise ValueError('changed Q04 proposal')
    root, text = repair.source(graph)
    for rev in (REV, NEW):
        if (sdk_drift.delivery.original(root, 'ls-tree', rev, '--', EXTRA)
                or sdk_drift.delivery.original(root, 'cat-file', 'blob', rev + ':' + repair.FILE) != text.encode()):
            raise ValueError('storage patch target drift')
    addition = ''.join(difflib.unified_diff([], parent['supplement'].splitlines(True), '/dev/null', 'b/' + EXTRA))
    patch = (proposal['patch'] + addition).encode()
    return root, patch, {repair.FILE: proposal['candidate'], EXTRA: sha256(parent['supplement'].encode()).hexdigest()}


def validate(parent, check, patch, files, result):
    controls = {**parent['controls'], '48': check['control']}
    # The repaired Q04 case also checks that its initial commit succeeded.
    stale = controls['34']
    controls['34'] = dict(stale, failures=stale['failures'] + 1, failed_tests=[repair.CASE, *stale['failed_tests']])
    expected = dict(baseline=parent['baseline'], expanded=check['baseline'], controls=controls)
    report = dict(comparisons={rev: expected for rev in (REV, NEW)}, files=files,
                  patch=sha256(patch).hexdigest(), excluded=[29], coverage_credit=False,
                  publication_authorized=False, scope='private SDK test patch only', **LIMITS)
    if digest(result) != digest(report):
        raise ValueError('changed storage delivery evidence')


def compare(root, patch, files, packages, state):
    comparisons = {}
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        sdk_drift.project(root, tmp)
        for rev in (REV, NEW):
            tree = tmp / rev
            mounts = {n: tree / n for n in sdk_drift.NAMES}
            mounts['packages'] = packages
            baseline = diagnostic_suite.run_suite(mounts, combined.MODULES, [], tmp)
            subprocess.run(['git', 'apply', '--whitespace=error', '-'], cwd=tree, input=patch, check=True,
                           timeout=10, env=dict(PATH=os.environ['PATH'], GIT_CONFIG_NOSYSTEM='1',
                                                GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(tmp)))
            if any(sha256((tree / name).read_bytes()).hexdigest() != pin for name, pin in files.items()):
                raise ValueError('changed storage patch product')
            modules = [*combined.MODULES, combined.MODULE]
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
    return comparisons


def export(path, patch):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
        stream.write(patch)
        stream.flush()
        os.fsync(stream.fileno())
        created = os.fstat(stream.fileno())
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    verify_patch(path, patch, created=created)


def register(work, graph, mounts):
    if work.snapshot != V76 or not all(k in work.results for k in PARENTS.values()):
        return

    def run():
        root, patch, files = prepare(graph, work.results)
        comparisons = compare(root, patch, files, mounts['packages'], work.state)
        result = dict(comparisons=comparisons, files=files, patch=sha256(patch).hexdigest(), excluded=[29],
                      coverage_credit=False, publication_authorized=False, scope='private SDK test patch only', **LIMITS)
        validate(work.results[repair.PARENT], work.results[PARENTS[repair.CHECK]], patch, files, result)
        export(work.state / ('storage-' + key + '.patch'), patch)
        return result

    key = work.add('ozma-sdk', KIND, scope(), run, heavy=True, parents=list(PARENTS.values()))


def audit(state, graph, jobs, read):
    if graph['snapshot_digest'] != V76:
        return
    key, = [k for k, job in jobs.items() if job['kind'] == KIND]
    row = read(key, KIND)
    parents = {k: read(k, kind) for kind, k in PARENTS.items()}
    if (row['scope']['project'] != 'ozma-sdk' or row['scope']['inputs'] != digest(scope())
            or row['scope']['parents'] != {k: v['digest'] for k, v in parents.items()}):
        raise ValueError('unbound storage delivery')
    results = {k: v['result'] for k, v in parents.items()}
    _, patch, files = prepare(graph, results)
    validate(results[repair.PARENT], results[PARENTS[repair.CHECK]], patch, files, row['result'])
    verify_patch(state / ('storage-' + key + '.patch'), patch)
