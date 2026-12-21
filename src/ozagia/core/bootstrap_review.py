"""Cross-check durable observations from disk without executing a worker or granting authority."""

from collections import Counter
from types import SimpleNamespace
import json
import os
import re

from ozagia.core.work_generation import digest
from ozagia.core.round_loop import save


REQUIRED = {
    "scoped_journal": (
        "checkpoint_refuses_torn_rolled_back_and_unconfirmed_history",
        "rejected_attempt_allows_only_one_separately_bound_repair",
        "changed_product_after_verdict_cannot_commit",
        "scoped_commit_requires_current_policy_and_exact_independent_verdict",
        "policy_reopen_and_revocation_preserve_history",
        "policy_rejects_rollback_substitution_and_invalid_scope",
        "signed_roles_and_trust_epoch_are_mandatory_before_append",
        "signed_replay_rechecks_external_trust_under_lock",
        "durable_scoped_retry_preserves_single_claim_and_provenance",
        "cancelled_or_consumed_claim_cannot_reenter_via_receipt",
        "locked_fence_rechecks_expiry_and_revocation",
        "changed_lease_epoch_cannot_reuse_durable_identity",
    ),
    "writers": (
        "test_concurrent_process_writers_serialize",
        "test_concurrent_duplicate_writes_store_one_record",
        "test_toctou_change_between_read_and_replace_is_refused",
        "test_adapters_write_only_through_the_txn_helper",
    ),
    "journal": (
        "admission_evidence_is_atomic_and_replays_with_claim_receipt",
        "pause_steer_resume_revoke_are_durable_and_epoch_fenced",
        "separate_processes_fence_stale_commit_and_reconcile_lost_reply",
    ),
    "admission": (
        "scoped_admission_requires_independent_grant_and_current_lease",
        "scoped_writer_must_uniquely_cover_exact_paths",
        "scoped_append_checks_revocation_and_recognizes_one_lost_reply",
        "scoped_grant_cannot_replace_schedule_or_gate",
        "absent_approval_and_address_mismatch_refuse",
        "qualified_claim_lost_reply_retries_same_atomic_event",
    ),
    "portfolio": (
        "test_stale_ci_cannot_make_completed_task_verified",
        "test_graph_detects_cycles_and_does_not_infer_missing_members",
    ),
    "recovery": ("test_bootstrap_b4_lost_edit_reply",),
    "coordination": (
        *(f"test_storage_trigger[{fault}]" for fault in ('later_reuse','early_baseline','early_check','same_batch','no_survivor','wrong_inputs','lost_link','extra_link','changed_outcome','missing_shared')),
        'test_enrollment_never_reclassifies_history',
        'test_successor_binding_is_explicit',
        'test_unreviewed_rollover_before_admission',
        *(f"test_complete_inventory[{fault}]" for fault in ('valid','missing_suite','count','missing_probe','extra_probe','held','pending','missing_followup','wrong_task','no_join')),
        *(f"test_new_enrollment[{fault}]" for fault in ('valid','orphan','missing_join','duplicate','wrong_version','wrong_parent','lost_control','lost_followup','lost_generated','ambiguous','partial','grant')),
        *(f"test_prepared_control[{fault}-{kind}]" for fault in ('prepared','published','tamper','lost_owner','authority','missing') for kind in ('probe','shared','baseline')),
        *(f"test_candidate_preparation[{fault}]" for fault in ('prepared','published','blocked','unconfirmed','changed','grant','hardlink','replacement','next_version')),
        *(f"test_candidate_event_version[{fault}]" for fault in ('valid','missing','duplicate','wrong_version','wrong_stream','stale','grant','other_task','legacy','lost_row')),
        *(f"test_selection_inventory[{fault}]" for fault in ('versions','missing_start','extra_start','duplicate','unselected','parent','same_batch','stream','authority','lost_version','missing_control','unknown')),
        *(f"test_followup_history[{fault}]" for fault in ('valid','lost','duplicate','parent','grant','scope','evidence','no_log','blocked','interrupt','summary','wrong_pool')),
        *(f"test_serialized_preflight[{fault}]" for fault in ('counter','deadline','running','missing_log','duplicate_usage')),
        *(f"test_idle_resources[{fault}]" for fault in ('valid','global','project','pool','stream','deadline','journal','selected','policy','transfer','clock','legacy','rate','overdraw','bool')),
        *(f"test_scheduler_before_debit[{fault}]" for fault in ('valid','weight','duplicate','needs','running','capacity','remaining','deadline','pool','heavy','authority','unknown','duplicate_field')),
        *(f"test_intent_range[{fault}]" for fault in ('valid','missing','reader','owner','source','cycle','grant','wrong_column')),
        'test_plan_fanout_and_join',
        *(f"test_plan_reconciliation[{fault}]" for fault in ('missing','lost_join','source','edge','unknown','impact','grant','duplicate','order','unselected','indirect','extra','no_log','torn')),
        *(f"test_held_drain_evidence[{fault}]" for fault in ('valid','action','status','kind','error','count','parent','duplicate','removed_marker','pending','replacement','interrupted','omit_job','proof_grant')),
        *(f"test_blocked_diagnostic_restart[{fault}]" for fault in ('alias','timeout','subprocess','custom','nan','infinite')),
        *(f"test_reject_changed_diagnostic[{fault}]" for fault in ('action','line','module','digest','grant')),
        *(f"test_mobile_projection[{fault}]" for fault in ('valid','grant','extra','wrong_path','wrong_error','method','missing')),
        *(f"test_display_projection[{fault}]" for fault in ('valid','collision','request','window','swap','description','extra','type')),
        "test_openapi_package_alias",
        *(f"test_openapi_repair_scope[{fault}]" for fault in ('valid','extra','schema','method','duplicate','unchanged','id')),
        *(f"test_static_repair_holds[{fault}]" for fault in ('source','schema','callback','promote','missing','provider','owner','report')),
        *(f"test_c2_comparison_scope[{fault}]" for fault in ('native','error','missing','extra','changed','wrong_test','count')),
        *(f"test_media_regeneration_delta[{fault}]" for fault in ('route','core','grant','duplicate','unchanged')),
        *(f"test_private_regeneration_outputs[{fault}]" for fault in ('alias','extra','mode','missing','changed')),
        *(f"test_media_declarations[{fault}]" for fault in (
            "valid", "converter", "method", "duplicate", "receiver", "handler", "file", "dynamic", "extra"
        )),
        "test_media_impact_cannot_promote_advisory_link",
        *(f"test_media_impact_inventory[{fault}]" for fault in (
            "path", "method", "duplicate", "id", "history", "count", "signoff"
        )),
        *(f"test_handover_report_drift[{fault}]" for fault in (
            "hold", "authority", "decision", "status", "count", "packet", "acceptance", "parent", "flag"
        )),
        *(f"test_renewal_window_crossing[{fault}]" for fault in (
            "before", "due", "after", "expiry", "authority", "preview", "bad_deadline"
        )),
        *(f"test_consumer_requires_published_refresh[{fault}]" for fault in (
            "valid", "prepared", "reversed", "count", "duplicate", "unconfirmed", "scope",
            "queue", "stale", "other_wave", "wrong_digest", "missing_review", "review_mode",
            "review_type", "review_extra", "review_duplicate", "linked_review", "extra_file",
            "wrong_queue_snapshot"
        )),
        *(f"test_contributor_hold[{fault}]" for fault in (
            "hardlink", "mode", "special", "numeric", "record", "fifo", "replaced"
        )),
        *(f"test_export_refuses_before_creation[{fault}]" for fault in (
            "substitution", "missing_test", "count", "extra_grant", "file", "extra_file"
        )),
        "test_audit_refuses_opposite_verdict[True]",
        "test_audit_refuses_opposite_verdict[False]",
        "test_checker_uses_verified_bytes",
        *(f"test_access_projection[{fault}]" for fault in (
            "valid", "grant", "input", "failed", "skip", "duplicate", "rename", "exit",
            "parent", "scope", "verification", "queue", "snapshot"
        )),
        *(f"test_prerequisite_inventory[{fault}]" for fault in (
            "valid", "rename", "duplicate", "skip", "exit", "input", "grant", "parent", "scope",
            "queue", "missing", "snapshot"
        )),
        *(f"test_prerequisite_sources[{fault}]" for fault in (
            "source", "revision", "token", "grant", "duplicate", "valid"
        )),
        *(f"test_scoped_prerequisite_review[{case}]" for case in (
            "local", "missing", "cycle", "impact", "conditional", "foreign", "qualified", "ambiguous",
            "omitted", "injected", "resolved", "grant"
        )),
        *(f"test_operator_work_status[{fault}]" for fault in (
            "rank", "proposal", "reason", "blocked", "count", "diagnostics", "classification",
            "missing", "grant", "duplicate", "linked"
        )),
        *(f"test_frontier_reconstruction[{fault}]" for fault in (
            "rank", "omit", "grant", "parent", "tree", "plan", "task", "link", "duplicate",
            "swapped", "affected", "dependency", "observation"
        )),
        *(f"test_only_state_changes_schedule_wake[{case}]" for case in (
            "skipped", "invalid", "duplicate", "mixed", "mismatch", "matched"
        )),
        *(f"test_consumer_pair_race[{fault}]" for fault in (
            "replace", "rewrite", "link", "remove", "arrive", "second"
        )),
        *(f"test_independent_contract[{fault}]" for fault in (
            "owner", "digest", "skipped", "missing", "clock", "duplicate", "interval", "status", "field"
        )),
        *(f"test_inventory_drift[{fault}]" for fault in (
            "history", "missing", "digest", "authority", "parent", "version", "verdict", "revision"
        )),
        *(f"test_independent_comparison_refuses_drift[{fault}]" for fault in (
            "consumer", "duplicate", "revision", "source", "reverse", "inventory", "excluded", "rebuild", "parent"
        )),
        "test_reconstruct_keeps_branch_and_permission_text",
        "test_delivery_rejects_cycles_and_duplicate_targets",
        "test_plan_delivery_parent_binding",
        "test_capture_change_and_restart",
        "test_failed_step_cannot_inherit_green_run",
        *(f"test_capture_refuses_wrong_workflow_inventory[{fault}]" for fault in (
            "sha", "attempt", "duplicate", "step", "missing", "url"
        )),
        "test_delivery_must_be_present_only_on_bound_snapshot",
        *(f"test_exact_migration_delivery[{fault}]" for fault in (
            "none", "extra", "parent", "bytes", "tests", "approval", "scope"
        )),
        "test_receipt_refresh_does_not_reuse_old_proposal",
        "test_combined_drain_identity",
        *(f"test_combined_inventory[{fault}]" for fault in (
            "dropped", "duplicate", "failed", "wrong_suite", "skipped", "exit",
            "renamed_added", "renamed_baseline", "boolean_exit"
        )),
        "test_exact_results",
        "test_tap_and_rust_totals",
        *(f"test_reviewed_publication_rechecks_evidence_before_rename[{fault}]" for fault in (
            "none", "digest", "unknown", "pause", "queue", "evidence", "timestamp", "record", "prepared", "review",
            "permissions", "truncate", "alias", "duplicate_queue", "duplicate_manifest", "lost_confirmation", "stage_swap"
        )),
        "test_renewal_completion_never_recreates_a_reservation[start]",
        "test_renewal_completion_never_recreates_a_reservation[finish]",
        "test_renewal_completion_never_recreates_a_reservation[changed]",
        "test_renewal_completion_never_recreates_a_reservation[crash]",
        "test_renewal_completion_never_recreates_a_reservation[interrupted]",
        "test_durable_preparation_survives_process_exit",
        "test_unconfirmed_terminal_row_cannot_upgrade_a_start",
        "test_restart_finishes_prepared_result_once[True-2]",
        "test_restart_finishes_prepared_result_once[True-3]",
        "test_restart_finishes_prepared_result_once[False-2]",
        "test_restart_finishes_prepared_result_once[False-3]",
        "test_native_split_recovery_across_controller_sigkill",
        "test_native_workers_complete_verified_producer_consumer_chain",
        "test_native_verifier_failure_keeps_dependent_consumer_gated",
    ),
}


def read_record(folder, key, snapshot):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid observation id")
    from ozagia.core.renewal_review import _unique
    row = json.loads((folder / (key + ".json")).read_bytes(), object_pairs_hook=_unique)
    scope = row["scope"]
    if (
        digest(scope) != key
        or scope["snapshot"] != snapshot
        or row["status"] != "observed"
        or row["approval"] is not None
        or row["dispatch_authorized"] is not False
        or digest(row["result"]) != row["digest"]
    ):
        raise ValueError("unbound observation")
    return row


INVENTORIES = {
    'writers': 'fb793401a6083f8ed9823326db8ae0cd1252c06bb1a4b1f3fbc1c79d1f13e1fa',
    'journal': '441cd5fca2c72ff2970b0ffadc69c98b4ca0ad3128ae987f5080804f5cf53f10',
    'admission': '1ca959532048b09e016ece8ab6c84454e80c6fe09677cd1caa6677cb40d0bee9',
    'scoped_journal': '09941886e7602ea3b7e963d840c88d5f84dc1d63603eab58da95615c4b9c760f',
    'portfolio': '3a834ee80258ed99c49456b592099049f79cd7e7de93cf3a5cc375e90f6bb341',
    'recovery': '24440a4dcb3c92f30d1ba85bc84619df5b5d394790caa853357ac6c166915f61',
    'coordination': 'e56c2d3e9b66acfe09f28a1b2e2a194be42f6aa36bfd5e62cefdbf5be5eefd21',
}


def regression_valid(label, data, expected):
    names = data['tests']
    return (
        data['verified'] is True and data['live_handover'] is False
        and data['scope'] == 'offline regression only'
        and type(data['returncode']) is int and data['returncode'] == 0 and data['failed'] == []
        and isinstance(names, list) and all(isinstance(name, str) for name in names)
        and len(set(names)) == len(names) == expected
        and digest(sorted(names)) == INVENTORIES[label]
        and set(REQUIRED[label]) <= {test.split('::')[-1] for test in names}
        and re.fullmatch('[0-9a-f]{64}', data['log_sha256']) is not None
    )


# Independently reviewed inventory for the pinned Ozagia tree. A source change
# requires fresh review even when the set of transaction names is unchanged.
WRITER_TREE = '1cfe6adfc81e6405b35d9d700b011cc634e09fac'
WRITER_PINS = {
    'commands': 'fc566c1d3ef4b7b8fbeb9c6704b8762c67a5d6265e23ac2ec150a532858b3fa7',
    'tools': '24b5eea79b4dfc585af10f20eea5ac96d83880377bdd792bc50816deb5298713',
    'writer_candidates': 'a50d90ff8248781d72b66a77edea1d69ad6874292a3668ae1d5f241b13f28495',
    'writer_evidence': 'ecd32283ee7a4ffc49ec4adde1f9c8c9f35ae45ede2b6cda8c89f19abcfdb454',
}


def writer_valid(graph, runtime, data):
    from hashlib import sha256
    from pathlib import Path
    from ozagia.core.media_delivery import git

    member, = [m for m in graph['members'] if m['id'] == 'ozagia-bootstrap']
    expected = dict(revision=WRITER_TREE, authority='inventory only; writer ownership unverified',
                    members={m['id']: dict(revision=m['revision'], plans=[p['id'] for p in m['plans']],
                                           omissions=m['omissions']) for m in graph['members']},
                    rejected=len(graph['rejected_rows']), unresolved=len(graph['unresolved_dependencies']))
    if (member['revision'] != WRITER_TREE or not re.fullmatch('[0-9a-f]{40}', runtime)
            or digest({k: v for k, v in data.items() if k not in WRITER_PINS}) != digest(expected)
            or any(digest(data.get(k)) != pin for k, pin in WRITER_PINS.items())):
        return False
    evidence = data['writer_evidence']
    journal = evidence['project_journal']
    if journal['authority'] is not None or journal['production_writer'] != 'unverified':
        return False
    for row in [*evidence['boundaries'].values(), journal]:
        path = row['path']
        source = git(Path(member['root']), 'cat-file', 'blob', WRITER_TREE + ':' + path)
        deployed = git(Path(__file__).resolve().parents[3], 'cat-file', 'blob', runtime + ':' + path)
        if deployed != source or sha256(source).hexdigest() != row['sha256']:
            return False
    return True


def import_valid(graph, client, inventory_id, inventory_digest, parents, data):
    """Reconstruct the complete comparison, including partial critical-path evidence."""
    task = next((edge['from'] for edge in graph['edges']
                 if edge['kind'] == 'impacts' and edge['from'].startswith('ozma-sdk')), None)
    if not task or not inventory_digest or parents != {inventory_id: inventory_digest}:
        return False
    expected = dict(
        verified=True, checks=dict(queue=True, brief=True, impact=True, critical_path=True),
        task=task, imports=2, graph=digest(graph), client=client, counts=graph['counts'],
        critical_path_state=graph['critical_path']['state'],
    )
    return digest(data) == digest(expected)


def reimport_valid(graph, parents, data):
    """Derive range removals and new edges in source order from every reviewed edit."""
    from pathlib import Path
    from ozagia.core.media_delivery import git
    from ozagia.core.proposal_reconciliation import DOC, PLAN, TASKS, fingerprint, replay

    expected = {task for task in TASKS if task.startswith(PLAN + ':')}
    batches = [row for row in parents.values() if row['scope']['kind'] == 'combined-ranges-v1']
    if len(batches) != 1 or len(parents) != len(expected) + 1:
        return False
    batch = batches[0]
    bundle = batch['result']
    if (batch['scope']['project'] != 'ozagia' or bundle['verified'] is not True
            or bundle['approval'] is not None or bundle['dispatch_authorized'] is not False
            or set(bundle['plans']) != {PLAN}):
        return False
    plan = bundle['plans'][PLAN]
    member, = [m for m in graph['members'] if m['id'] == 'ozagia']
    source, = [p for p in member['plans'] if 'ozagia:' + p['id'] == PLAN]
    tasks = {t['id']: t for t in graph['tasks'] if t['project'] == 'ozagia' and t['plan'] == source['id']}
    if (plan['project'] != 'ozagia' or plan['path'] != DOC or plan['revision'] != member['revision']
            or plan['base'] != source['digest'] or len(tasks) != source['task_count']
            or any(r['project'] == 'ozagia' and r['plan'] == source['id'] for r in graph['rejected_rows'])):
        return False
    edits = {}
    for key, row in parents.items():
        if row is batch:
            continue
        if (row['scope']['kind'] != 'implementation-v1' or row['scope']['project'] != 'ozagia'
                or batch['scope']['parents'].get(key) != row['digest']):
            return False
        p = row['result']
        task = p['task']
        if (task not in expected or task in edits or p['approval'] is not None or p['source'] != DOC
                or p['revision'] != member['revision'] or p['base'] != plan['base']
                or p['line'] != tasks[task]['line'] or not p['changes']
                or not set(p['changes']) <= set(tasks[task]['needs'])):
            return False
        edits[task] = p
    raw = git(Path(member['root']), 'show', member['revision'] + ':' + DOC).decode()
    if fingerprint(raw) != plan['base']:
        return False
    lines = raw.splitlines(True)
    removed, added = [], []
    for task in sorted(edits, key=lambda t: tasks[t]['line']):
        edit = edits[task]
        lines[edit['line'] - 1] = edit['replacement']
        for token in tasks[task]['needs']:
            if token in edit['changes']:
                removed.append([task, token])
                added.extend([task, PLAN + ':' + name] for name in edit['changes'][token])
    candidate = ''.join(lines)
    if (candidate != replay(raw, plan['diff'], DOC, True) or fingerprint(candidate) != plan['candidate_sha256']
            or sorted(added) != sorted(bundle['proposed_edges']) or any(t not in tasks for _, t in added)):
        return False
    return digest(data) == digest(dict(tasks=len(tasks), removed_ranges=removed, added_edges=added,
                                       rejected=0, verified=True, base=plan['base'],
                                       candidate=fingerprint(candidate), applied=False))


def reconcile(folder, report, graph):
    from ozagia.core.bootstrap_evidence import EXPECTED
    snap = graph["snapshot_digest"]
    if (
        report["snapshot"] != snap
        or report["live_handover"] is not False
        or report["approval"] is not None
        or report["dispatch_authorized"] is not False
        or digest(report['expected_tests']) != digest(EXPECTED)
        or report['authority_required'] != [
            'independent evidence acceptance', 'trusted claim authority',
            'operator-approved live pilot', 'scope owner release and claim with rollback drill',
        ]
    ):
        raise ValueError("unbound report")
    failures = []
    evidence = {}
    for label in (*REQUIRED, "inventory", "parity", "reimport"):
        item = report["checks"].get(label)
        if not item or item["status"] != "observed":
            failures.append(label)
            continue
        row = read_record(folder, item["record"], snap)
        scope = row["scope"]
        if (
            scope["kind"] != "bootstrap-" + label
            or scope["project"] != "ozagia-bootstrap"
            or scope["inputs"] != digest(report["pins"])
        ):
            raise ValueError("wrong observation scope")
        parents = {}
        for key, expected in scope["parents"].items():
            parent = read_record(folder, key, snap)
            if parent["digest"] != expected:
                raise ValueError("changed parent result")
            parents[key] = parent
        data = row["result"]
        evidence[label] = row["digest"]
        expected_item = dict(record=item['record'], status='observed', verified=data.get('verified'),
                             tests=len(data.get('tests', [])))
        if digest(item) != digest(expected_item):
            raise ValueError('changed bootstrap check summary')
        if label not in ('parity', 'reimport') and scope['parents']:
            raise ValueError('unexpected bootstrap parent')
        if label in REQUIRED:
            valid = regression_valid(label, data, EXPECTED[label])
            if label == "recovery":
                from ozagia.core.recovery_witness import valid as recovery_valid
                valid = valid and recovery_valid(data)
        elif label == "inventory":
            valid = writer_valid(graph, report['pins']['runtime'], data)
        elif label == "parity":
            valid = import_valid(
                graph, report['pins']['client'], report['checks'].get('inventory', {}).get('record'),
                evidence.get('inventory'), scope['parents'], data,
            )
        else:
            valid = reimport_valid(graph, parents, data)
        if not valid:
            failures.append(label)
    if not failures and (report['regression_checks_passed'] is not True or report['review_required'] != []
                         or set(report['checks']) != set(evidence)):
        raise ValueError('changed bootstrap completion summary')
    return dict(
        consistent=not failures,
        failures=failures,
        observations=evidence,
        scope="offline evidence consistency",
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


GATES = {
    "B0": (
        ("inventory", "parity", "portfolio", "writers"),
        "Independent acceptance of inventory; no production project journal writer established",
    ),
    "B1": (
        ("parity", "portfolio", "reimport"),
        "Review partial critical path and unresolved source links",
    ),
    "B2": (("journal",), "Accept journal scope and independent recovery evidence"),
    "B3": (
        ("admission", "journal", "scoped_journal"),
        "Trusted claim authority, host lease and G2 required for writes",
    ),
    "B4": (("recovery",), "Review scripted fixture recovery and costs; no live inference credit"),
    "B5": (("coordination", "journal"), "Review disposable producer/consumer and restart evidence"),
    "B6": ((), "Operator-approved live pilot, scope release/claim and rollback drill required"),
}


def gate_packet(graph, report, review):
    if review.get("consistent") is not True or report["snapshot"] != graph["snapshot_digest"]:
        raise ValueError("unreconciled evidence")
    tasks = {
        t["local_id"]: t
        for t in graph["tasks"]
        if t["project"] == "ozagia-bootstrap" and t["plan"] == "ozma-bootstrap-01"
    }
    gates = {}
    for name, (labels, remaining) in GATES.items():
        task = tasks[name]
        gates[task["id"]] = dict(
            source=task["source"],
            line=task["line"],
            requirement=task["summary"],
            readiness=task["readiness"],
            owner=task["owner"],
            needs=task["needs"],
            blockers=task["blockers"],
            evidence={
                label: dict(
                    record=report["checks"][label]["record"], sha256=review["observations"][label]
                )
                for label in labels
            },
            remaining=remaining,
            acceptance=None,
        )
    return dict(
        snapshot=report["snapshot"],
        pins=report["pins"],
        gates=gates,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def triage(stages, packet, work):
    """Route engineering gaps to maintainers; surface only consequential choices to operators."""
    groups = {}
    for task, row in stages["requirements"].items():
        groups.setdefault(row["stage"], []).append(task)
    missing = {}
    requests = stages["requirements"].get("ozma-sdk:meta:G07", {})
    if requests.get("stage") == "review_required":
        for item in work.results[requests["proposal"]]["requests"]:
            if item["state"] == "unknown":
                missing[item["consumer"]] = item["consumer_revision"]
    verified = packet in work.results
    decisions = []
    combined = work.results.get(stages.get("combined_ranges"), {})
    if combined.get("cycle"):
        decisions.append(
            dict(
                scope="dependency ordering",
                reason="proposed prerequisites conflict",
                tasks=combined["cycle"],
                action="choose which dependency must take precedence",
            )
        )
    return dict(
        snapshot=work.snapshot,
        engineering=groups,
        missing_consumer_evidence=missing,
        independent_review=packet if verified else None,
        operator_decisions=decisions,
        deferred_decisions=[
            dict(
                scope="live ownership transfer",
                reason="outside current offline authority",
                prerequisites=[
                    "accepted inventory",
                    "trusted claim authority",
                    "G2 and host lease",
                    "scope owner release and rollback drill",
                ],
            )
        ],
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


WRITE_GATE = "ozagia:ozagia-ui-001:G2"


def review_binding(queue, summary):
    """Check publication continuity before deferral. Full record review still runs at drain."""
    from ozagia.core.connected_fixture import HANDOVER
    if queue.get('snapshot') not in HANDOVER:
        return 'inventory_brief' not in queue and 'external_reviews' not in queue
    packet = queue.get('independent_review')
    external = queue.get('external_reviews')
    brief = queue.get('inventory_brief')
    return (
        isinstance(packet, str) and bool(packet) and summary.get('candidate_packet') == packet
        and isinstance(queue.get('packet_check'), str) and bool(queue['packet_check'])
        and summary.get('status') == summary.get('packet_status') == 'observed'
        and isinstance(external, dict) and external.get('packet') == packet
        and isinstance(brief, dict) and set(brief) == {'record', 'sha256'}
        and all(isinstance(v, str) and re.fullmatch('[a-f0-9]{64}', v) for v in brief.values())
        and all(row.get('approval', False) is None and row.get('dispatch_authorized') is False
                and row.get('live_handover') is False for row in (queue, summary, external))
        and summary.get('queue_digest') == digest(queue)
    )


def handover_current(state, graph, queue, review):
    """Reconstruct decisions before allowing an earlier publication to survive."""
    from ozagia.core.connected_fixture import HANDOVER
    from ozagia.core.renewal_review import _unique
    snapshot = queue['snapshot']
    if snapshot not in HANDOVER:
        return True
    if not graph or graph.get('snapshot_digest') != snapshot:
        return False
    folder = state / ('generated-' + snapshot)

    def read(key, kind):
        row = read_record(folder, key, snapshot)
        if row['scope']['kind'] != kind:
            raise ValueError('changed handover observation kind')
        return row

    try:
        bootstrap, stages = [json.loads((state / name).read_bytes(), object_pairs_hook=_unique)
                             for name in ('bootstrap.json', 'implementation.json')]
        if bootstrap['snapshot'] != snapshot or stages['snapshot'] != snapshot:
            return False
        audit_handover(folder, graph, bootstrap, stages, queue, review, read)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return False
    return True


def withdraw_stale(state, snapshot, runtime, *, graph=None):
    """Invalidate review pointers before a new generation can defer work."""
    queue = state / "decision-queue.json"
    handover = state / "handover-review.json"
    if not os.path.lexists(queue) and not os.path.lexists(handover):
        invalidate_pair(state)
        return
    from ozagia.core.connected_fixture import HANDOVER
    try:
        q, h = pair_copies(state)
        if snapshot in HANDOVER and (q.get('packet_verified') is True or h.get('packet_verified') is True):
            if digest(read_pair(state)) != digest([q, h]):
                raise ValueError('changed publication during deferral')
        else:
            invalidate_pair(state)
    except (ValueError, OSError, TypeError, AttributeError):
        publish_pending(state, snapshot, runtime)
        return
    from ozagia.core import storage_review, sdk_lease_review, sdk_provider_matrix
    if (
        q.get("snapshot") == h.get("snapshot") == snapshot
        and q.get("pins") == h.get("pins")
        and isinstance(q.get('pins'), dict) and q['pins'].get('runtime') == runtime
        and q.get("independent_review") == h.get("gate_packet")
        and q.get("packet_check") == h.get("packet_check")
        and q.get("packet_verified") is True
        and h.get("packet_verified") is True
        and h.get("consistent") is True
        and review_binding(q, h)
        and storage_review.current(state, q)
        and sdk_lease_review.current(state, q)
        and sdk_provider_matrix.current(state, q)
        and handover_current(state, graph, q, h)
    ):
        return
    if (not DELIVERY_CLAIMS.intersection(q) and q.get('independent_review') is None and h.get('gate_packet') is None
            and 'inventory_brief' not in q and 'external_reviews' not in q
            and 'storage_review' not in q and 'transfer_review' not in q and 'lease_review' not in q
            and 'queue_digest' not in h and q.get('packet_verified') is not True
            and h.get('packet_verified') is not True
            and all(row.get('approval') is None and row.get('dispatch_authorized', False) is False
                    and row.get('live_handover', False) is False for row in (q, h))):
        return
    publish_pending(state, snapshot, runtime)


def publish_pending(state, snapshot, runtime):
    invalidate_pair(state)
    queue = state / 'decision-queue.json'
    handover = state / 'handover-review.json'
    pending = dict(
        snapshot=snapshot,
        pins=dict(runtime=runtime),
        packet_verified=False,
        packet_check=None,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
    save(
        queue,
        dict(
            pending,
            independent_review=None,
            engineering={},
            operator_decisions=[],
            missing_consumer_evidence={},
            deferred_decisions=[],
            status="pending",
        ),
    )
    save(handover, dict(pending, gate_packet=None, status="pending", consistent=None))


def verify_packet(folder, graph, report, review_id, packet_id):
    snap = graph["snapshot_digest"]
    review = read_record(folder, review_id, snap)
    packet = read_record(folder, packet_id, snap)
    if (
        review["scope"]["kind"] != "bootstrap-review-v1"
        or packet["scope"]["kind"] != "gate-packet-v1"
        or any(
            r["scope"]["project"] != "ozagia-bootstrap" or r["scope"]["inputs"] != digest(report)
            for r in (review, packet)
        )
        or packet["scope"]["parents"] != {review_id: review["digest"]}
    ):
        raise ValueError("unbound gate packet")
    fresh = reconcile(folder, report, graph)
    if (
        not fresh["consistent"]
        or review["digest"] != digest(fresh)
        or packet["digest"] != digest(gate_packet(graph, report, fresh))
    ):
        raise ValueError("changed gate evidence")
    gates = packet["result"]["gates"]
    if gates["ozagia-bootstrap:ozma-bootstrap-01:B6"]["evidence"] or any(
        g["acceptance"] is not None for g in gates.values()
    ):
        raise ValueError("unexpected handover credit")
    refs = [ref for gate in gates.values() for ref in gate["evidence"].values()]
    expected = {
        row["record"]: fresh["observations"][label] for label, row in report["checks"].items()
    }
    if (
        review["scope"]["parents"] != expected
        or {x["record"]: x["sha256"] for x in refs} != expected
    ):
        raise ValueError("incomplete gate references")
    (gate,) = [t for t in graph["tasks"] if t["id"] == WRITE_GATE]
    if gate["project"] != "ozagia" or gate["plan"] != "ozagia-ui-001" or gate["local_id"] != "G2":
        raise ValueError("unexpected write gate")
    return dict(
        packet=packet_id,
        verified=True,
        references=len(refs),
        observations=len(expected),
        write_gate={k: gate[k] for k in ("id", "source", "line", "summary", "readiness", "status")},
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def external_reviews(stages, packet, gates):
    """Describe the reviewed v76 holds. Never treat an evidence reference as acceptance."""
    prefix = 'ozagia-bootstrap:ozma-bootstrap-01:'
    dependencies = dict(B0=[], B1=['B0'], B2=['B0'], B3=['B1', 'B2', 'G2 for writes'],
                        B4=['B1'], B5=['B3', 'B4'], B6=['B5', 'operator-approved live pilot'])
    if set(gates) != {prefix + name for name in dependencies}:
        raise ValueError('incomplete external review inventory')
    requirements = stages['requirements']
    links = {task: row['gate_packet'] for task, row in requirements.items() if 'gate_packet' in row}
    if (links != {prefix + 'B0': packet}
            or requirements[prefix + 'B0']['stage'] != 'evidence_review'):
        raise ValueError('unbound inventory review')
    rows = {}
    for name, needs in dependencies.items():
        task = prefix + name
        gate = gates[task]
        earlier = [prefix + dep for dep in needs if dep in dependencies]
        conditions = [dep for dep in needs if dep not in dependencies]
        labels, remaining = GATES[name]
        if (gate['needs'] != needs or gate['blockers'] != earlier + conditions
                or gate['owner'] != 'unknown' or gate['acceptance'] is not None
                or set(gate['evidence']) != set(labels) or gate['remaining'] != remaining
                or gate.get('dispatch_authorized', False) is not False):
            raise ValueError('unexpected gate dependency or authority')
        rows[task] = dict(owner=None, acceptance=None, awaiting_acceptance=earlier,
                          conditions=conditions, evidence=gate['evidence'], review=remaining,
                          source=gate['source'], line=gate['line'])
    return dict(packet=packet, first_review=prefix + 'B0', gates=rows,
                inventory_action='Name an accountable writer and obtain independent inventory acceptance',
                write_requirements=[WRITE_GATE.rsplit(':', 1)[0] + ':' + k for k in ('D1', 'D5', 'D6', 'G2')],
                external_authority=['trusted issuer and key custody', 'independent checkpoint storage',
                                    'current authorized host lease', 'operator-approved live pilot',
                                    'named scope owners, release, claim and rollback drill per lane'],
                approval=None, dispatch_authorized=False, live_handover=False)


def decision_queue(work, stages, report, packet, check):
    from ozagia.core.connected_fixture import HANDOVER
    result = work.results.get(check, {})
    ready = (
        packet is not None
        and packet in work.results
        and result.get("verified") is True
        and result.get("packet") == packet
        and result.get("approval", False) is None
        and result.get("dispatch_authorized") is False
        and result.get("live_handover") is False
    )
    queue = triage(stages, packet if ready else None, work)
    if ready and work.snapshot in HANDOVER:
        queue['external_reviews'] = external_reviews(stages, packet, work.results[packet]['gates'])
        if 'path_review' in stages:
            queue['path_review'] = stages['path_review']
        if 'plan_depth' in stages:
            queue['plan_depth'] = stages['plan_depth']
    if ready and 'prerequisite_suite' in stages:
        queue['prerequisite_suite'] = stages['prerequisite_suite']
    if ready and 'access_projection' in stages:
        queue['access_projection'] = stages['access_projection']
    if ready and 'storage_review' in stages:
        queue['storage_review'] = stages['storage_review']
    if ready and "candidate_review" in stages:
        queue["candidate_review"] = stages["candidate_review"]
    if ready and "dependent_evidence" in stages:
        queue["dependent_evidence"] = stages["dependent_evidence"]
    if ready and 'sdk_dispatch_tests' in stages:
        queue['sdk_dispatch_tests'] = stages['sdk_dispatch_tests']
    if ready and 'sdk_interaction_tests' in stages:
        queue['sdk_interaction_tests'] = stages['sdk_interaction_tests']
    if ready and 'sdk_receipt_tests' in stages:
        queue['sdk_receipt_tests'] = stages['sdk_receipt_tests']
    if ready and 'sdk_stack' in stages:
        queue['sdk_stack'] = stages['sdk_stack']
    if ready and 'sdk_meta_review' in stages:
        queue['sdk_meta_review'] = stages['sdk_meta_review']
    if ready and 'connected_fixture' in stages:
        queue['connected_fixture'] = stages['connected_fixture']
    if ready and "proposal_reconciliation" in stages:
        queue["proposal_reconciliation"] = stages["proposal_reconciliation"]
    if ready and 'migration_delivery' in stages:
        queue['migration_delivery'] = stages['migration_delivery']
    if ready and 'delivery_ci' in stages:
        queue['delivery_ci'] = stages['delivery_ci']
    if ready and 'integration_results' in stages:
        queue['integration_results'] = stages['integration_results']
    if ready and 'sdk_drift' in stages:
        queue['sdk_drift'] = stages['sdk_drift']
    if ready and 'sdk_rollback' in stages:
        queue['sdk_rollback'] = stages['sdk_rollback']
    if ready and 'lease_review' in stages:
        queue['lease_review'] = stages['lease_review']
    if ready and 'sdk_integration' in stages:
        queue['sdk_integration'] = stages['sdk_integration']
    if ready and 'sdk_base_ci' in stages:
        queue['sdk_base_ci'] = stages['sdk_base_ci']
    if ready and 'sdk_minimum' in stages:
        queue['sdk_minimum'] = stages['sdk_minimum']
    if ready and 'sdk_range' in stages:
        queue['sdk_range'] = stages['sdk_range']
    if ready and 'sdk_provider_matrix' in stages:
        queue['sdk_provider_matrix'] = stages['sdk_provider_matrix']
    if ready and 'sdk_tip' in stages:
        queue['sdk_tip'] = stages['sdk_tip']
    if ready and 'sdk_service' in stages:
        queue['sdk_service'] = stages['sdk_service']
    for name in ('sdk_collaboration', 'sdk_authority', 'sdk_local_dispatch', 'sdk_lost_ack'):
        if ready and name in stages:
            queue[name] = stages[name]
    if ready and 'sdk_context_bridge' in stages:
        queue['sdk_context_bridge'] = stages['sdk_context_bridge']
    if ready and 'sdk_optional' in stages:
        queue['sdk_optional'] = stages['sdk_optional']
    if ready and 'plan_delivery' in stages:
        queue['plan_delivery'] = stages['plan_delivery']
    if ready and 'intent_review' in stages:
        queue['intent_review'] = stages['intent_review']
    if ready and 'delta_project' in stages:
        queue['delta_project'] = stages['delta_project']
    if ready and 'media_change' in stages:
        queue['media_change'] = stages['media_change']
    if ready and 'media_handoff' in stages:
        queue['media_handoff'] = stages['media_handoff']
    if ready and 'media_impact' in stages:
        queue['media_impact'] = stages['media_impact']
    if ready and 'media_hls' in stages:
        queue['media_hls'] = stages['media_hls']
    if ready and 'controller_hls' in stages:
        queue['controller_hls'] = stages['controller_hls']
    if ready and 'os_leases' in stages:
        queue['os_leases'] = stages['os_leases']
    if ready and 'media_regeneration' in stages:
        queue['media_regeneration'] = stages['media_regeneration']
    if ready and 'inventory_repair' in stages:
        queue['inventory_repair'] = stages['inventory_repair']
    if ready and 'openapi_repair' in stages:
        queue['openapi_repair'] = stages['openapi_repair']
    if ready and 'schema_repair' in stages:
        queue['schema_repair'] = stages['schema_repair']
    if ready and 'mobile_projection' in stages:
        queue['mobile_projection'] = stages['mobile_projection']
    if ready and 'consumer_intake' in stages:
        queue['consumer_intake'] = stages['consumer_intake']
    if ready and 'console_contract' in stages:
        queue['console_contract'] = stages['console_contract']
    operator = stages["requirements"].get("ozmaos:ozmads:D11", {})
    if (
        ready
        and operator.get("scope") == "offline report only"
        and operator["stage"] == "evidence_review"
    ):
        queue["offline_report"] = {k: operator[k] for k in ("observation", "verification")}
    direction = stages["requirements"].get("ozagia:ozagia-ui-001:G0", {})
    if ready and direction.get("write_gate") == WRITE_GATE:
        queue["write_prerequisites"] = {
            k: direction[k] for k in ("observation", "verification", "missing_ci")
        }
    queue.update(
        pins=report["pins"],
        packet_check=check,
        packet_verified=ready,
        write_gate=result.get("write_gate") if ready else None,
    )
    return queue


def prepare_queue(work, stages, report, packet, check, brief=None, transfer=None):
    from ozagia.core.connected_fixture import HANDOVER
    if work.snapshot in HANDOVER and (brief is None or transfer is None
                                 or not {'path_review', 'plan_depth', 'connected_fixture'} <= stages.keys()):
        packet = check = None
    queue = decision_queue(work, stages, report, packet, check)
    if queue['packet_verified'] and brief is not None:
        from ozagia.core.inventory_brief import review_subject
        queue['inventory_brief'] = brief
        queue['inventory_subject'] = review_subject(work.results[brief['record']], brief, packet, check, report['pins'])
        if transfer is not None:
            queue['transfer_review'] = transfer
    return queue


def publish_queue(work, stages, report, packet, check, brief=None):
    from ozagia.core.connected_fixture import HANDOVER
    if work.snapshot in HANDOVER and brief is not None:
        raise ValueError('verified inventory requires paired handover publication')
    queue = prepare_queue(work, stages, report, packet, check, brief)
    invalidate_pair(work.state)
    save(work.state / "decision-queue.json", queue)
    return queue


PAIR = 'handover-publication.json'


def sync_state(state):
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def invalidate_pair(state):
    try:
        (state / PAIR).unlink()
    except FileNotFoundError:
        return
    sync_state(state)


def pair_copies(state):
    from ozagia.core.renewal_review import _read, _unique
    copies = [json.loads(_read(state, name), object_pairs_hook=_unique)
              for name in ('decision-queue.json', 'handover-review.json')]
    if not all(isinstance(row, dict) for row in copies):
        raise ValueError('invalid handover report')
    return copies


def read_pair(state):
    """Read one complete publication; callers still check active evidence and runtime."""
    from ozagia.core.renewal_review import _read, _unique
    from ozagia.core.connected_fixture import HANDOVER
    raw = _read(state, PAIR)
    queue, summary = pair_copies(state)
    if (digest(json.loads(raw, object_pairs_hook=_unique)) != digest(dict(queue=queue, summary=summary))
            or queue.get('snapshot') not in HANDOVER or summary.get('snapshot') != queue['snapshot']
            or queue.get('packet_verified') is not True or summary.get('packet_verified') is not True
            or queue.get('pins') != summary.get('pins') or queue.get('packet_check') != summary.get('packet_check')
            or queue.get('independent_review') != summary.get('gate_packet')
            or not review_binding(queue, summary) or _read(state, PAIR) != raw):
        raise ValueError('inconsistent handover publication')
    return queue, summary


DELIVERY_CLAIMS = frozenset({'integration_results', 'delta_project', 'sdk_meta_review', 'sdk_receipt_tests', 'sdk_interaction_tests', 'sdk_stack',
                             'sdk_dispatch_tests', 'inventory_subject',
                             'sdk_lost_ack', 'sdk_local_dispatch',
                             'sdk_collaboration', 'sdk_authority', 'sdk_service', 'sdk_optional',
                             'sdk_context_bridge', 'sdk_tip', 'sdk_provider_matrix', 'sdk_range',
                             'sdk_minimum', 'sdk_base_ci', 'sdk_integration'})


def publish_pair(work, graph, queue, summary):
    from ozagia.core import storage_review, sdk_lease_review, sdk_provider_matrix
    from ozagia.core.connected_fixture import HANDOVER
    if work.snapshot in HANDOVER:
        pending = (queue.get('packet_verified') is False and summary.get('packet_verified') is False
                   and not DELIVERY_CLAIMS.intersection(queue)
                   and queue.get('independent_review') is None and summary.get('gate_packet') is None
                   and not {'inventory_brief', 'external_reviews', 'storage_review', 'transfer_review', 'lease_review'}.intersection(queue)
                   and 'queue_digest' not in summary)
        if not pending and not (queue.get('packet_verified') is True and queue.get('snapshot') == work.snapshot
                and review_binding(queue, summary)
                and storage_review.current(work.state, queue)
                and sdk_lease_review.current(work.state, queue)
                and sdk_provider_matrix.current(work.state, queue)
                and handover_current(work.state, graph, queue, summary)):
            publish_pending(work.state, work.snapshot, summary['pins']['runtime'])
            raise ValueError('unverified handover publication')
    invalidate_pair(work.state)
    save(work.state / 'decision-queue.json', queue)
    save(work.state / 'handover-review.json', summary)
    if work.snapshot in HANDOVER and queue['packet_verified']:
        sync_state(work.state)
        if digest(pair_copies(work.state)) != digest([queue, summary]):
            raise ValueError('changed handover copies')
        save(work.state / PAIR, dict(queue=queue, summary=summary))
        sync_state(work.state)


def publish_review(work, stages, report, packet, check, brief=None):
    return publish_queue(work, stages, report, packet, check, brief)['packet_verified']


def audit_deliveries(graph, stages, queue, read):
    """Reconstruct each published claim, including while other jobs remain pending."""
    from ozagia.core import sdk_history
    sdk_history.audit(graph, stages, queue, read)
    from ozagia.core import sdk_successors
    sdk_successors.audit(graph, stages, queue, read)
    if 'sdk_local_dispatch' in stages or 'sdk_local_dispatch' in queue:
        from ozagia.core import sdk_local_dispatch
        sdk_local_dispatch.audit(graph, stages, queue, read)
    if 'sdk_lost_ack' in stages or 'sdk_lost_ack' in queue:
        from ozagia.core import sdk_lost_ack
        sdk_lost_ack.audit(graph, stages, queue, read)
    if 'sdk_tip' in stages or 'sdk_tip' in queue:
        from ozagia.core import sdk_tip
        sdk_tip.audit(graph, stages, queue, read)
        from ozagia.core import sdk_tracking
        sdk_tracking.audit(graph, stages, queue, read)
    if 'sdk_provider_matrix' in stages or 'sdk_provider_matrix' in queue:
        from ozagia.core import sdk_provider_matrix
        sdk_provider_matrix.audit(graph, stages, queue, read)
    if 'sdk_range' in stages or 'sdk_range' in queue:
        from ozagia.core import sdk_range
        sdk_range.audit(graph, stages, queue, read)
    if 'sdk_base_ci' in stages or 'sdk_base_ci' in queue:
        from ozagia.core import sdk_base_ci
        sdk_base_ci.audit_record(graph, stages, queue, read)
    from ozagia.core import console_contract, controller_hls, media_hls_review, os_lease_review, sdk_rollback, sdk_integration, sdk_minimum
    for name, module in [('sdk_rollback', sdk_rollback), ('console_contract', console_contract),
                         ('media_hls', media_hls_review), ('controller_hls', controller_hls),
                         ('os_leases', os_lease_review), ('sdk_integration', sdk_integration),
                         ('sdk_minimum', sdk_minimum)]:
        if name in stages or name in queue:
            module.audit(graph, stages, queue, read)


def audit_handover(folder, graph, bootstrap, stages, queue, review, read):
    """Rebuild both operator-facing reports from active evidence without writing them."""
    snapshot = graph["snapshot_digest"]
    key, packet, check = (review[k] for k in ("record", "gate_packet", "packet_check"))
    source = read(key, "bootstrap-review-v1")
    gates = read(packet, "gate-packet-v1")
    proof = read(check, "gate-packet-check-v1")
    verified = verify_packet(folder, graph, bootstrap, key, packet)
    if (
        proof["scope"]["project"] != "ozagia-bootstrap"
        or proof["scope"]["inputs"] != digest([bootstrap, packet])
        or proof["scope"]["parents"] != {key: source["digest"], packet: gates["digest"]}
        or digest(verified) != proof["digest"]
    ):
        raise ValueError("unbound handover proof")
    results = {packet: gates["result"], check: verified}
    batch = stages.get("combined_ranges")
    if 'reimport' in bootstrap.get('checks', {}):
        from ozagia.core.proposal_reconciliation import PLAN, TASKS
        reimport = read(bootstrap['checks']['reimport']['record'], 'bootstrap-reimport')
        proposals = {stages['requirements'][task]['proposal'] for task in TASKS if task.startswith(PLAN + ':')}
        if not batch or set(reimport['scope']['parents']) != proposals | {batch}:
            raise ValueError('reimport detached from active proposals')
    if batch:
        results[batch] = read(batch, "combined-ranges-v1")["result"]
    request = stages["requirements"].get("ozma-sdk:meta:G07", {})
    if request.get("stage") == "review_required":
        proposal = request["proposal"]
        results[proposal] = read(proposal, "implementation-v1")["result"]
    work = SimpleNamespace(snapshot=snapshot, results=results)
    expected = decision_queue(work, stages, bootstrap, packet, check)
    if 'external_reviews' in expected:
        from ozagia.core import inventory_brief
        expected['inventory_brief'] = inventory_brief.audit(graph, queue, packet, check, gates, proof, read)
        link = expected['inventory_brief']
        brief = read(link['record'], inventory_brief.KIND)['result']
        expected['inventory_subject'] = inventory_brief.review_subject(brief, link, packet, check, bootstrap['pins'])
        from ozagia.core import path_review
        path_review.audit(graph, stages, queue, read)
        from ozagia.core import plan_depth
        plan_depth.audit(graph, stages, queue, read)
        from ozagia.core import connected_fixture
        connected_fixture.audit_link(folder.parent, snapshot, stages, queue, read, bootstrap)
        from ozagia.core import transfer_review
        expected['transfer_review'] = transfer_review.audit(graph, queue, packet, check, read)
        audit_deliveries(graph, stages, queue, read)
        if 'integration_results' in stages or 'integration_results' in queue:
            from ozagia.core import integration_results
            integration_results.audit(folder.parent, graph, stages, queue, read)
        if 'delta_project' in stages or 'delta_project' in queue:
            from ozagia.core import delta_portfolio
            delta_portfolio.audit(graph, stages, queue, read)
        if 'sdk_dispatch_tests' in stages or 'sdk_dispatch_tests' in queue:
            from ozagia.core import sdk_dispatch_tests
            sdk_dispatch_tests.audit(folder.parent, graph, stages, queue, read)
        if 'sdk_interaction_tests' in stages or 'sdk_interaction_tests' in queue:
            from ozagia.core import sdk_interaction_tests
            sdk_interaction_tests.audit(folder.parent, graph, stages, queue, read)
        if 'sdk_receipt_tests' in stages or 'sdk_receipt_tests' in queue:
            from ozagia.core import sdk_receipt_tests
            sdk_receipt_tests.audit(folder.parent, graph, stages, queue, read)
        if 'sdk_stack' in stages or 'sdk_stack' in queue:
            from ozagia.core import sdk_stack
            sdk_stack.audit(graph, stages, queue, read)
        if 'sdk_meta_review' in stages or 'sdk_meta_review' in queue:
            from ozagia.core import sdk_meta_review
            sdk_meta_review.audit(graph, stages, queue, read)
    summary = dict(
        snapshot=snapshot,
        pins=bootstrap["pins"],
        record=key,
        gate_packet=packet,
        candidate_packet=packet,
        packet_check=check,
        packet_verified=True,
        write_gate=WRITE_GATE,
        packet_status="observed",
        status="observed",
        consistent=True,
        unmet_checks=source["result"]["failures"],
        requirements=dict(Counter(v["stage"] for v in stages["requirements"].values())),
        authority_required=bootstrap["authority_required"],
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
    if 'inventory_brief' in expected:
        summary['queue_digest'] = digest(expected)
    if digest(queue) != digest(expected) or digest(review) != digest(summary):
        raise ValueError("changed handover decisions or authority")


def register(work, graph):
    report = json.loads((work.state / "bootstrap.json").read_bytes())
    checks = report["checks"]
    stages = json.loads((work.state / "implementation.json").read_bytes())
    if stages["snapshot"] != work.snapshot or report["snapshot"] != work.snapshot:
        raise ValueError("stale implementation summary")
    if any(row["status"] == "pending" for row in checks.values()):
        publish_review(work, stages, report, None, None)
        save(
            work.state / "handover-review.json",
            dict(
                snapshot=work.snapshot,
                pins=report["pins"],
                status="pending",
                consistent=None,
                approval=None,
                dispatch_authorized=False,
                live_handover=False,
            ),
        )
        return
    parents = [v["record"] for v in checks.values() if v["status"] == "observed"]
    key = work.add(
        "ozagia-bootstrap",
        "bootstrap-review-v1",
        report,
        lambda: reconcile(work.folder, report, graph),
        parents=parents,
    )
    review = work.results.get(key, {})
    packet = None
    check = None
    if review.get("consistent") is True:
        packet = work.add(
            "ozagia-bootstrap",
            "gate-packet-v1",
            report,
            lambda: gate_packet(graph, report, review),
            parents=[key],
        )
        if packet in work.results:
            check = work.add(
                "ozagia-bootstrap",
                "gate-packet-check-v1",
                [report, packet],
                lambda: verify_packet(work.folder, graph, report, key, packet),
                parents=[key, packet],
            )
        if check in work.results and work.results[check].get("verified") is True:
            for task in work.results[packet]["gates"]:
                entry = stages["requirements"].get(task)
                if entry and entry["stage"] == "adapter_required":
                    entry.update(stage="evidence_review", gate_packet=packet)
            save(work.state / "implementation.json", stages)
    from ozagia.core.connected_fixture import HANDOVER
    brief = None
    if work.snapshot in HANDOVER and check in work.results and work.results[check].get('verified') is True:
        from ozagia.core import inventory_brief
        brief = inventory_brief.register(work, graph, packet, check)
    transfer = None
    if brief is not None and stages.get('connected_fixture'):
        from ozagia.core import transfer_review
        transfer = transfer_review.register(work, graph, packet, check, brief, stages['connected_fixture'])
    queue = prepare_queue(work, stages, report, packet, check, brief, transfer)
    ready = queue['packet_verified']
    binding = dict(queue_digest=digest(queue)) if 'inventory_brief' in queue else {}
    publish_pair(
        work, graph, queue,
        dict(
            snapshot=work.snapshot,
            pins=report["pins"],
            record=key,
            gate_packet=packet if ready else None,
            **binding,
            candidate_packet=packet,
            packet_check=check,
            packet_verified=ready,
            write_gate=WRITE_GATE,
            packet_status=work.records[packet]["status"] if packet else None,
            status=work.records[key]["status"],
            consistent=review.get("consistent"),
            unmet_checks=review.get("failures"),
            requirements=dict(Counter(v["stage"] for v in stages["requirements"].values())),
            authority_required=report["authority_required"],
            approval=None,
            dispatch_authorized=False,
            live_handover=False,
        ),
    )
