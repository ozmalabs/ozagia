"""Run OzmaOS local lease model selectors under a private offline Cargo home."""
import ast
from hashlib import sha256
import io
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from ozagia.core import migration_delivery as delivery
from ozagia.core.work_generation import digest

KIND = 'os-local-lease-conformance-v1'
TASK = 'ozmaos:ozmads:D1–D2'
ARCHIVE = '749892dacf9a325e308ca35d3d17d8f084b4a0ce65d5beb183e06e1709750d44'

REV = '2fde1329b4828c9b948b7a3ca8847c6df83422e6'
PATHS = ['Cargo.toml', 'Cargo.lock', 'contracts', 'core', 'platform', 'sdk', 'docs/test-vectors',
         'scripts/run-mesh-lease-conformance.py']
TESTS = [
    'resource_graph_lease::tests::grants_are_idempotent_and_capacity_is_reserved_deterministically',
    'resource_graph_lease::tests::expiry_and_revoke_keep_capacity_until_fence_and_drain_are_confirmed',
    'resource_graph_lease::durable_tests::restart_preserves_idempotency_reservations_and_fence_state',
    'admission::tests::exact_retry_replays_original_grant_before_revision_check',
    'local_lease_coordinator::tests::uncertain_termination_keeps_capacity_after_restart_until_drain_ack',
    'local_lease_coordinator::tests::ambiguous_start_retry_reuses_durable_lease_and_bad_ack_never_releases',
    'resource_graph_lease::durable_tests::denied_call_persists_clock_advance_and_restart_rejects_regression',
    'resource_graph_lease::durable_tests::changed_boot_holds_leases_clears_capacity_and_retains_sequence_watermarks',
    'resource_graph_lease::durable_tests::single_writer_lock_and_snapshot_checksum_reject_conflicts_and_tampering',
    'resource_graph_lease::durable_tests::durable_renewal_survives_restart_and_keeps_fencing_domain_separate',
    'local_lease_coordinator::tests::staged_fence_keeps_journal_intent_separate_from_backend_effect_and_release',
    'resource_graph_lease::durable_tests::same_boot_reopen_preserves_fresh_observations_and_active_authority',
]


def execute(tmp, *, selectors=None, scratch_cwd=False, provider=False):
    cargo = Path(subprocess.check_output(['rustup', 'which', '--toolchain', 'stable', 'cargo'], text=True).strip())
    registry = Path.home() / '.cargo/registry'
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
           '--symlink', '/usr/bin/gcc', '/etc/alternatives/cc',
           '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64', '--proc', '/proc', '--dev', '/dev',
           '--clearenv', '--setenv', 'HOME', '/tmp', '--setenv', 'PATH', '/rust/bin:/usr/bin',
           '--setenv', 'CARGO_HOME', '/cargo', '--setenv', 'CARGO_TARGET_DIR', '/target',
           '--setenv', 'CARGO_BUILD_JOBS', '1', '--setenv', 'CARGO_NET_OFFLINE', 'true',
           '--setenv', 'CARGO_PROFILE_TEST_DEBUG', '0', '--setenv', 'CARGO_INCREMENTAL', '0',
           '--ro-bind', cargo.parent.parent, '/rust', '--ro-bind', tmp / 'src', '/src']
    for name in ('cargo', 'target', 'tmp'):
        (tmp / name).mkdir(exist_ok=True)
        cmd.extend(['--bind', tmp / name, '/' + name])
    if provider:
        if selectors is not None or scratch_cwd:
            raise ValueError('provider uses a fixed test inventory')
        cmd.extend(['--ro-bind',tmp/'sdk','/ozma-sdk','--setenv','PYTHONDONTWRITEBYTECODE','1'])
    if scratch_cwd:
        # Cargo normally launches tests in the read-only crate root. The
        # handoff tests store journals under cwd, so move only the test process.
        host = subprocess.check_output([cargo.with_name('rustc'), '-vV'], text=True)
        triple, = re.findall(r'^host: ([a-zA-Z0-9_-]+)$', host, re.M)
        cmd.extend(['--setenv', 'CARGO_TARGET_' + triple.upper().replace('-', '_') + '_RUNNER',
                    '/usr/bin/env --chdir=/tmp'])
    cmd.extend(['--ro-bind', registry / 'index', '/cargo/registry/index',
                '--ro-bind', registry / 'cache', '/cargo/registry/cache', '--chdir', '/src',
                'cargo', 'test', '--offline', '--locked'])
    if provider:
        cmd.extend(['--manifest-path','sdk/ozmaro01/Cargo.toml','--lib','--test','session','--','--test-threads=1'])
    else:
        cmd.extend(['-p','ozmad','--lib','--','--exact','--test-threads=1',*(TESTS if selectors is None else selectors)])
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)


def completed(code, text):
    names = re.findall(r'^test (\S+) \.\.\. ok$', text, re.M)
    counts = re.findall(r'^running (\d+) tests?$', text, re.M)
    totals = re.findall(r'^test result: (.*?); finished in ', text, re.M)
    if (code != 0 or sorted(names) != sorted(TESTS) or counts != ['12']
            or totals != ['ok. 12 passed; 0 failed; 0 ignored; 0 measured; 823 filtered out']):
        raise ValueError('incomplete OzmaOS lease tests')
    return sorted(names)


def report(tests):
    return dict(revision=REV, archive=ARCHIVE, tests=tests, selectors=6, additional=6,
                scope='local development models only', host_lease=None, ods_qualified=False,
                approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def compare(member, state):
    if member['revision'] != REV:
        raise ValueError('changed OzmaOS revision')
    raw = delivery.original(Path(member['root']), 'archive', REV, '--', *PATHS)
    if sha256(raw).hexdigest() != ARCHIVE:
        raise ValueError('changed OzmaOS archive')
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            if not all(m.isfile() or m.isdir() for m in archive):
                raise ValueError('indirect OzmaOS input')
            archive.extractall(tmp / 'src', filter='data')
        tree = ast.parse((tmp / 'src' / PATHS[-1]).read_bytes())
        suites, = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.AnnAssign)
                   and isinstance(n.target, ast.Name) and n.target.id == 'SUITES']
        if [name for _, name in suites['leases']] != [n.split('::')[-1] for n in TESTS[:6]]:
            raise ValueError('changed OzmaOS lease selectors')
        proc = execute(tmp)
        return report(completed(proc.returncode, proc.stdout.decode()))


def scope():
    return [REV, ARCHIVE, TESTS, digest(Path(__file__).read_text())]


def register(work, stages, member):
    entry = stages['requirements'].get(TASK, {})
    from ozagia.core.connected_fixture import DELIVERY_SNAPSHOTS
    if work.snapshot not in DELIVERY_SNAPSHOTS or entry.get('stage') != 'evidence_review':
        return
    key = work.add('ozmaos', KIND, scope(), lambda: compare(member, work.state),
                   parents=[entry['verification']], heavy=True)
    if key in work.results:
        stages['os_leases'] = dict(record=key, **work.results[key])


def audit(graph, stages, queue, read):
    from ozagia.core.connected_fixture import DELIVERY_SNAPSHOTS
    if graph['snapshot_digest'] not in DELIVERY_SNAPSHOTS:
        if 'os_leases' in stages or 'os_leases' in queue:
            raise ValueError('unsupported lease evidence')
        return
    parent = stages['requirements'][TASK]['verification']
    binding = dict(project='ozmaos', kind=KIND, snapshot=graph['snapshot_digest'], inputs=digest(scope()),
                   parents={parent: read(parent, 'roadmap-check-v1')['digest']})
    key = digest(binding)
    row = read(key, KIND)
    proof = report(sorted(TESTS))
    if (digest(row['scope']) != key or not digest(row['result']) == row['digest'] == digest(proof)
            or any(digest(src.get('os_leases')) != digest(dict(record=key, **proof)) for src in (stages, queue))):
        raise ValueError('detached OzmaOS lease evidence')
