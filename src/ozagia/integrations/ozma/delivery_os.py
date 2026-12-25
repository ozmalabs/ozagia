"""Run the local Ozmad dispatch journal checks after a verified private controller comparison."""
import io
import os
from pathlib import Path
import re
import tarfile
import tempfile

from ozagia.core.consumer_intake import load, parse, stamp
from ozagia.core.work_generation import digest
from . import sdk_events, sdk_os
from .catalog_follow import once
from .local_authority import require
from .sdk_premerge import capacity_slot


TESTS = ['capability_dispatch::tests::'+name for name in (
    'recovery_entries_are_ordered_and_mark_reopened_nonterminal_state',
    'keeps_sdk_and_ozma_lease_identities_separate',
    'readiness_must_echo_exact_sdk_lease_epochs',
    'sdk_lease_epoch_is_required_only_for_exclusive_use',
    'rejects_unqualified_or_legacy_principal_and_scope_ids',
    'validates_each_resource_lease_binding_and_rejects_duplicate_resources',
    'binds_mesh_wide_sdk_lease_scope_as_a_mesh_id_string',
    'rejects_unknown_versions_and_unknown_fields',
    'prepared_record_and_exact_receipt_survive_reopen',
    'changed_content_with_same_scoped_request_id_conflicts',
    'receipt_scope_keeps_qualified_session_and_mesh_identity',
    'process_observation_does_not_imply_readiness_and_readiness_is_identity_bound',
    'unfinished_start_reopens_as_recovery_required_and_requires_fence_before_stop',
    'launch_issued_crash_reopens_fail_closed_and_requires_fence',
    'mutation_exact_replay_survives_later_phase_and_changed_body_conflicts',
    'stop_and_revoke_terminal_states_require_fence_and_drain',
    'corrupt_snapshot_fails_closed',
    'store_refuses_group_or_world_readable_snapshot',
    'store_holds_single_writer_lock_for_its_lifetime',
    'store_refuses_symlink_snapshot',
)]


def inventory(code, raw):
    text = raw.decode()
    require(code==0 and re.findall(r'^running (\d+) tests?$',text,re.M)==['20'])
    require(re.findall(r'^test result: (.*?); finished in ',text,re.M)==[
        'ok. 20 passed; 0 failed; 0 ignored; 0 measured; 820 filtered out'])
    require(sorted(re.findall(r'^test (\S+) \.\.\. ok$',text,re.M))==sorted(TESTS))
    return sorted(TESTS)


def check(system, output, controls, lock, parent, checkpoint):
    require(re.fullmatch('[0-9a-f]{64}',parent))
    rev = sdk_os.HANDOFF_REVISION
    archive = sdk_os.ARCHIVES[rev]
    leases = sdk_os.leases
    git = leases.delivery.original
    dirs = {d:d.lstat() for d in (system,output,output.parent,controls,controls.parent)}
    capacity = stamp(lock)

    def guard():
        checkpoint()
        for d,info in dirs.items():
            require(d.resolve(strict=True)==d and d.is_dir() and os.path.samestat(d.lstat(),info))
            require(not any(os.path.lexists(x/n) for x in (d,d/'.ozagia') for n in ('STOP','PAUSE')))
        require(capacity and stamp(lock)==capacity and lock.resolve(strict=True)==lock)
        require(output.stat().st_uid==os.geteuid() and not output.stat().st_mode&0o077)
        require(git(system,'rev-parse','HEAD').decode().strip()==rev)

    guard()
    require(not any(output.is_relative_to(d) or d.is_relative_to(output) for d in (system,controls)))
    with sdk_events.owner(output),capacity_slot(lock,output,controls,True),sdk_events.dependent_owner(system) as held:
        def current():
            held(guard)

        def run():
            current()
            raw = git(system,'archive',rev,'--',*leases.PATHS)
            require(leases.sha256(raw).hexdigest()==archive)
            with tempfile.TemporaryDirectory(dir=output) as tmp:
                root = Path(tmp)
                with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
                    require(all(m.isfile() or m.isdir() for m in tar))
                    tar.extractall(root/'src',filter='data')
                current()
                proc = leases.execute(root,selectors=TESTS,scratch_cwd=True)
                current()
                tests = inventory(proc.returncode,proc.stdout)
                return dict(expected,tests=tests)

        expected = dict(status='passed',revision=rev,archive=archive,parent=parent,host_lease=None,
                        scope='local Ozmad development model',dispatch_authorized=False,approval=None,
                        acceptance=None,publication_authorized=False,live_handover=False)
        binding = [parent,rev,archive,TESTS,digest(Path(__file__).read_text()),digest(Path(leases.__file__).read_text())]
        path,pin = once(output,'dispatch',binding,run,current)
        row = parse(load(path))
        require(row==dict(expected,tests=sorted(TESTS)))
        current()
        return dict(row,receipt=pin)
