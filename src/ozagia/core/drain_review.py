"""Cross-check published review indexes before reporting an offline drain."""

import json

from ozagia.core.bootstrap_review import read_record
from ozagia.core.work_generation import digest


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def portfolio_index(graph, queue, latest):
    snap = graph["snapshot_digest"]
    require(
        queue["snapshot_digest"] == latest["snapshot"] == snap
        and latest["selected"] is None
        and latest["dispatch_authorized"] is False,
        "changed selection scope",
    )
    tasks = {t["id"]: t for t in graph["tasks"]}
    members = {m["id"]: m["revision"] for m in graph["members"]}
    counts = {k: len(queue[k]) for k in ("blocked", "unknown", "verified_done", "candidates")}
    require(
        len(tasks) == len(graph["tasks"]) == sum(counts.values())
        and counts == latest["queue"]
        and len(members) == len(graph["members"])
        and not queue["ambiguous"],
        "incomplete queue",
    )
    seen = set()
    for group in counts:
        for row in queue[group]:
            key = row["id"]
            task = tasks[key]
            # The queue can conservatively classify a blocked graph task as unknown.
            require(
                key not in seen
                and all(
                    row[k] == task[k]
                    for k in ("project", "source_revision_state", "status", "blockers")
                )
                and (
                    row["readiness"] == task["readiness"]
                    or (group, row["readiness"], task["readiness"])
                    == ("unknown", "unknown", "blocked")
                ),
                "changed queue entry",
            )
            seen.add(key)
    candidates = latest["candidates"]
    require(
        set(candidates) == {r["id"] for r in queue["candidates"]}, "changed candidate inventory"
    )
    for key, report in candidates.items():
        task = tasks[key]
        require(
            report["ok"] is True
            and report["task"] == task
            and report["snapshot"] == snap
            and report["revision"] == members[task["project"]]
            and report["mode"] == "review only"
            and report["dispatch_authorized"] is False
            and not report["blockers"]
            and not task["blockers"]
            and task["readiness"] == "unknown"
            and task["source_revision_state"] == "current",
            "unbound candidate",
        )
    return digest([queue, candidates])


def review_index(impl, queue, diagnoses, read):
    stages = {}
    refs = {}
    for task, row in impl["requirements"].items():
        stages.setdefault(row["stage"], []).append(task)
        if row["stage"] == "review_required":
            refs[task] = [row[x] for x in ("check", "proposal", "verification")]
        if task.startswith("ozmastudio:"):
            require(row["stage"] == "design_only", "Studio restriction changed")
    require(queue["engineering"] == stages, "changed engineering queue")
    key = impl.get("proposal_reconciliation")
    require(queue.get("proposal_reconciliation") == key, "stale proposal review")
    require(not refs or key, "missing proposal reconciliation")
    if key:
        record = read(key, "proposal-reconciliation-v1")
        result = record["result"]
        require(
            set(record["scope"]["parents"])
            == {impl["combined_ranges"]} | {k for triple in refs.values() for k in triple}
            and set(result["links"]) == set(refs)
            and result["verified"] is True
            and result["acceptance"] is None,
            "changed proposal review inventory",
        )
        for task, (_, proposal, verification) in refs.items():
            link = result["links"][task]
            require(
                (link["proposal"], link["verification"]) == (proposal, verification),
                "swapped proposal link",
            )
    for field, task, kind in [
        ("offline_report", "ozmaos:ozmads:D11", "operator-summary-check-v1"),
        ("write_prerequisites", "ozagia:ozagia-ui-001:G0", "write-gate-check-v1"),
    ]:
        row = impl["requirements"].get(task, {})
        expected = (
            row.get("scope") == "offline report only"
            if field == "offline_report"
            else bool(row.get("write_gate"))
        )
        require((field in queue) == expected, "missing or unexpected review link")
        if not expected:
            continue
        link = queue[field]
        check = read(link["verification"], kind)
        require(
            all(row[k] == link[k] for k in ("observation", "verification"))
            and link["observation"] in check["scope"]["parents"]
            and check["result"]["verified"] is True,
            "unbound review link",
        )
        if field == "write_prerequisites":
            require(
                check["result"]["gate"] == queue["write_gate"]["id"] == row["write_gate"]
                and check["result"]["missing_ci"] == link["missing_ci"] == row["missing_ci"],
                "changed write prerequisites",
            )
    classification = diagnoses.get("classification")
    require(not diagnoses.get("findings") or classification, "missing control classification")
    if classification:
        record = read(classification, "control-classification-v1")
        result = record["result"]
        require(
            set(record["scope"]["parents"]) == set(result["items"]) == set(diagnoses["findings"])
            and result["coverage_credit"] is False,
            "changed control classification",
        )
        for k, ref in diagnoses["findings"].items():
            require(
                all(result["items"][k][f] == v for f, v in ref.items()),
                "changed diagnostic reference",
            )
    return digest([impl, queue, diagnoses])


def frontier_index(state, graph, projected, impl, read):
    """Rebuild every ranking input and require its active observation chain."""
    from functools import lru_cache
    from ozagia.core.implementation import inspect_requirement
    from ozagia.core.media_delivery import git
    from ozagia.core.renewal_review import _read, _unique
    from ozagia.core.work_generation import evidence_requests, frontier, reconcile, trace

    snapshot = graph['snapshot_digest']
    raw = _read(state, 'frontier.json')
    published = json.loads(raw, object_pairs_hook=_unique)
    parents = {}
    traces, requests, matches = [], [], []
    inventories = {}

    def confirm(project, kind, inputs, previous, result):
        scope = dict(project=project, kind=kind, snapshot=snapshot, inputs=digest(inputs), parents=previous)
        key = digest(scope)
        row = read(key, kind)
        require(row['digest'] == digest(result), 'changed frontier observation')
        return key, row['digest']

    for member in graph['members']:
        project, revision = member['id'], member['revision']
        report = trace(graph, projected, project)
        first, proof = confirm(project, 'trace-v1', projected['verified_done'], {}, report)
        request = evidence_requests(graph, project, report)
        second, binding = confirm(project, 'requirements-v1', revision, {first: proof}, request)
        pin = (member['root'], revision)
        if pin not in inventories:
            tree = git(member['root'], 'ls-tree', '-rz', '--name-only', revision)
            inventories[pin] = set(tree.decode().split('\0'))
        match = reconcile(request['requests'], inventories[pin])
        third, resolved = confirm(project, 'references-v1', revision, {second: binding}, match)
        parents.update({first: proof, second: binding, third: resolved})
        traces.append(report)
        requests.append(request)
        matches.append(match)
    result = frontier(traces, requests, matches)
    key, _ = confirm('ozagia', 'frontier-v1', {}, parents, result)
    tasks = [row['task'] for row in result['ranked']]
    expected = dict(result, snapshot=snapshot, record=key)
    require(len(tasks) == len(set(tasks)) and set(tasks) == impl['requirements'].keys()
            and digest(published) == digest(expected) and raw == _read(state, 'frontier.json'),
            'changed ranked requirements')
    members = {member['id']: member for member in graph['members']}
    index = {task['id']: task for task in graph['tasks']}
    edges = {}
    for edge in graph['edges']:
        if edge['kind'] == 'depends_on':
            edges.setdefault(edge['from'], []).append(edge['to'])
    # Share pinned plan blobs only for this inspection, never across drains.
    pinned_git = lru_cache(maxsize=16)(git)
    for row in result['ranked']:
        task = row['task']
        project = index[task]['project']
        entry = impl['requirements'][task]
        checked = inspect_requirement(row, members[project], index, edges, pinned_git)
        check, _ = confirm(project, 'requirement-check-v1', row, {}, checked)
        require(entry['check'] == check and type(entry['affected']) is int
                and entry['affected'] == len(row['affected'])
                and digest(entry['dependencies']) == digest(checked['prerequisites']),
                'changed requirement decomposition')
    return digest(expected)


def control_audit(jobs, diagnoses, read):
    """Reconcile terminal diagnoses, including replacements for incomplete subtest traces."""
    from collections import Counter
    from ozagia.core.diagnostic_suite import classify

    kinds = ('diagnose-v1', 'subtest-replay-v2')
    rows = {key: read(key, job['kind']) for key, job in jobs.items() if job['kind'] in kinds}
    superseded = set()
    for key, row in rows.items():
        scope = row['scope']
        require(scope['project'] == jobs[key]['project'] and scope['kind'] == jobs[key]['kind'],
                'changed diagnostic scope')
        if scope['kind'] == 'diagnose-v1':
            require(not scope['parents'], 'unexpected diagnostic parent')
            continue
        require(len(scope['parents']) == 1, 'missing replay parent')
        parent, = scope['parents']
        require(parent in rows and parent not in superseded and rows[parent]['scope']['kind'] == 'diagnose-v1'
                and scope['parents'][parent] == rows[parent]['digest']
                and all(scope[k] == rows[parent]['scope'][k] for k in ('project', 'inputs')),
                'changed replay parent')
        original = rows[parent]['result']['observation']
        require(len(original.get('errors', [])) != len(original.get('details', [])), 'unnecessary diagnostic replay')
        superseded.add(parent)
    findings = diagnoses['findings']
    key = diagnoses.get('classification')
    classifications = {k for k, job in jobs.items() if job['kind'] == 'control-classification-v1'}
    require(set(rows) - superseded == set(findings)
            and classifications == ({key} if findings else set()), 'incomplete control diagnostics')
    if not findings:
        require(key is None, 'unexpected classification')
        return
    record = read(key, 'control-classification-v1')
    scope = record['scope']
    require(scope['project'] == 'ozagia' and scope['inputs'] == digest(findings)
            and scope['parents'] == {k: rows[k]['digest'] for k in findings}, 'changed diagnostic parents')
    items = {}
    for k, ref in findings.items():
        result = rows[k]['result']
        require(set(ref) == {'source', 'line', 'status'} and ref['status'] == result['status']
                and type(ref['line']) is int and ref['line'] > 0, 'changed diagnostic status')
        items[k] = dict(ref, **classify(result))
    expected = dict(items=items, counts=dict(Counter(v['category'] for v in items.values())),
                    coverage_credit=False, approval=None, dispatch_authorized=False)
    require(digest(record['result']) == digest(expected), 'changed diagnostic classification')


def gap_review(jobs, diagnoses, shared, load, read):
    """Match each storage follow-up to its owner probe and every surviving consumer."""
    import re
    from ozagia.core.selection_history import OWNER_TEST

    gaps = {key for key, job in jobs.items() if job['kind'] == 'consumer-gap-v1'}
    diagnostics = {}
    for key in diagnoses['findings']:
        job = jobs[key]
        if job['project'] == 'ozma-sdk':
            row = read(key, job['kind'])
            pin = row['scope']['inputs']
            require(pin not in diagnostics, 'duplicate storage diagnostic')
            diagnostics[pin] = (key, row)
    for key, item in shared.items():
        require(re.fullmatch('[0-9a-f]{64}', key), 'invalid shared key')
        record = load(key)
        outcome = record['outcome']
        require(outcome == item['outcome'], 'changed shared outcome')
        if outcome not in ('error_review', 'detected'):
            continue
        probe = record['probe']
        require(probe['test'] == OWNER_TEST and item['parents'], 'unbound owner probe')
        parents = {}
        status = 'assertion_failure'
        if outcome == 'error_review':
            pin = digest([record, load('storage-suite')])
            require(pin in diagnostics, 'missing storage diagnosis')
            parent, diagnostic = diagnostics.pop(pin)
            parents[parent] = diagnostic['digest']
            status = diagnostic['result']['status']
        inputs = digest([dict(probe=probe, parents=item['parents']), status])
        scope = dict(snapshot=diagnoses['snapshot'], project='ozma-sdk', kind='consumer-gap-v1',
                     inputs=inputs, parents=parents)
        gap = digest(scope)
        require(gap in gaps and jobs[gap]['project'] == 'ozma-sdk', 'missing consumer gap')
        gaps.remove(gap)
        expected = dict(consumers=item['parents'], owner=OWNER_TEST, line=probe['line'], owner_result=status,
                        action='review consumer coverage' if status == 'assertion_failure'
                        else 'review owner exception', approval=None)
        row = read(gap, 'consumer-gap-v1')
        require(digest(row['scope']) == gap and digest(row['result']) == digest(expected),
                'changed consumer gap')
    require(not gaps and not diagnostics, 'unmatched storage follow-up')


def work_status_index(state, snapshot, ranking, diagnoses, observed, read):
    """Verify the operator summary against the completed allocation and ranking."""
    from collections import Counter
    from ozagia.core.renewal_review import _read, _unique

    def load(name):
        return json.loads(_read(state, name + '.json'), object_pairs_hook=_unique)

    work = load('worklist')
    frontier = load('frontier')
    jobs = work['jobs']
    require(work['snapshot'] == snapshot and digest(frontier) == ranking
            and set(jobs) == set(observed) and not work.get('attention')
            and not work['deferred'] and all(job['status'] == 'observed' for job in jobs.values()),
            'incomplete operator worklist')
    counts = {'observed': len(observed)}
    findings = diagnoses['findings']
    control_audit(jobs, diagnoses, read)
    review = load('review')
    require(review['snapshot'] == snapshot, 'stale storage review')
    folder = state / ('shared-' + snapshot)
    gap_review(jobs, diagnoses, review['shared'],
               lambda key: json.loads(_read(folder, key + '.json'), object_pairs_hook=_unique), read)
    from ozagia.core import cursor_boundary, storage_boundaries, storage_combined
    cursor_boundary.audit(snapshot, jobs, read)
    storage_boundaries.audit(snapshot, jobs, read)
    storage_combined.audit(snapshot, jobs, read)
    require(digest(work['counts']) == digest(counts)
            and digest(diagnoses['counts']) == digest(Counter(v['status'] for v in findings.values())),
            'changed operator counts')
    proposals = [key for key, job in jobs.items() if job['kind'] == 'migration-proposal-v1']
    for key in proposals:
        read(key, 'migration-proposal-v1')
    expected = dict(snapshot=snapshot, reason='review or additional capabilities required',
                    counts=counts, blocked={}, diagnostics=len(findings),
                    next_requirements=frontier['ranked'][:10], proposals=proposals,
                    approval=None, dispatch_authorized=False)
    require(digest(load('work-status')) == digest(expected), 'changed operator work status')
    return digest(expected)


def audit(state, portfolio, snapshot, runtime, observed):
    from ozagia.core.renewal_review import _unique
    def load(root, name):
        return json.loads((root / (name + ".json")).read_bytes(), object_pairs_hook=_unique)

    def read(key, kind):
        record = read_record(state / ("generated-" + snapshot), key, snapshot)
        require(
            record["scope"]["kind"] == kind and observed.get(key) == record["digest"],
            "inactive review record",
        )
        return record

    latest, impl, queue, diagnoses, review = [
        load(state, name)
        for name in ("latest", "implementation", "decision-queue", "diagnoses", "handover-review")
    ]
    for report in (latest, impl, queue, diagnoses, review):
        require(
            report["snapshot"] == snapshot
            and report.get("approval") is None
            and report["dispatch_authorized"] is False
            and report.get("live_handover", False) is False,
            "unexpected authority or snapshot",
        )
    require(
        queue["pins"] == review["pins"]
        and review["pins"]["runtime"] == runtime
        and queue["packet_verified"] is review["packet_verified"]
        and queue["independent_review"] == review["gate_packet"]
        and queue["packet_check"] == review["packet_check"],
        "stale packet index",
    )
    graph, projected = load(portfolio, "graph"), load(portfolio, "queue")
    from ozagia.core.connected_fixture import HANDOVER
    if snapshot in HANDOVER:
        from ozagia.core.bootstrap_review import read_pair
        require(digest(read_pair(state)) == digest([queue, review]), 'uncommitted handover reports')
    selection = portfolio_index(graph, projected, latest)
    from ozagia.core import candidate_review, dependent_evidence, media_delivery, media_handoff
    from ozagia.core.connected_fixture import audit_link

    audit_link(state, snapshot, impl, queue, read)
    require(queue["packet_verified"] is True, "handover packet needs verification")
    ranking = frontier_index(state, graph, projected, impl, read)
    from ozagia.core import access_projection, prerequisite_suite
    prerequisite_suite.audit(graph, impl, queue, read)
    access_projection.audit(graph, impl, queue, read)
    selection = digest([selection, ranking])
    operator = work_status_index(state, snapshot, ranking, diagnoses, observed, read)
    from ozagia.core import owner_repair, receipt_repair, storage_bundle, storage_delivery, storage_owner
    active_jobs = load(state, 'worklist')['jobs']
    receipt_repair.audit(graph, active_jobs, read)
    storage_delivery.audit(state, graph, active_jobs, read)
    storage_owner.audit(graph, active_jobs, read)
    owner_repair.audit(graph, active_jobs, read)
    storage_bundle.audit(state, graph, active_jobs, read)
    from ozagia.core import bundle_regression
    bundle_regression.audit(graph, active_jobs, read)
    from ozagia.core import sdk_successor
    sdk_successor.audit(graph, active_jobs, read)
    from ozagia.core import sdk_delta
    sdk_delta.audit(graph, active_jobs, read)
    from ozagia.core import sdk_expiry
    sdk_expiry.audit(graph, active_jobs, read)
    from ozagia.core import sdk_lease_review
    sdk_lease_review.audit(state, active_jobs, impl, queue, read)
    from ozagia.core import sdk_integration
    sdk_integration.audit(graph, impl, queue, read)
    from ozagia.core import sdk_base_ci
    sdk_base_ci.audit(state, graph, impl, queue, read)
    from ozagia.core import sdk_minimum
    sdk_minimum.audit(graph, impl, queue, read)
    from ozagia.core import sdk_range
    sdk_range.audit(graph, impl, queue, read)
    from ozagia.core import sdk_provider_matrix
    sdk_provider_matrix.audit(graph, impl, queue, read)
    if not sdk_provider_matrix.current(state, queue):
        raise ValueError('SDK provider patch mismatch')
    from ozagia.core import sdk_tip
    sdk_tip.audit(graph, impl, queue, read, state)
    from ozagia.core import sdk_tracking
    sdk_tracking.audit(graph, impl, queue, read, state)
    from ozagia.core import sdk_history
    sdk_history.audit(graph, impl, queue, read, complete=True)
    from ozagia.core import sdk_successors
    sdk_successors.audit(graph, impl, queue, read, complete=True)
    from ozagia.core import sdk_local_dispatch
    sdk_local_dispatch.audit(graph, impl, queue, read)
    from ozagia.core import sdk_lost_ack
    sdk_lost_ack.audit(graph, impl, queue, read)
    from ozagia.core import console_contract
    console_contract.audit(graph, impl, queue, read)
    from ozagia.core import storage_review
    storage_review.audit(graph, impl, queue, read)
    from ozagia.core.bootstrap_review import audit_handover
    audit_handover(state / ('generated-' + snapshot), graph, load(state, 'bootstrap'),
                   impl, queue, review, read)
    candidate_review.audit(graph, projected, impl, queue, read)
    dependent_evidence.audit(state, graph, latest, impl, queue, read)
    from ozagia.core import sdk_dispatch_tests
    sdk_dispatch_tests.audit(state, graph, impl, queue, read)
    from ozagia.core import sdk_interaction_tests
    sdk_interaction_tests.audit(state, graph, impl, queue, read)
    from ozagia.core import sdk_receipt_tests
    sdk_receipt_tests.audit(state, graph, impl, queue, read)
    from ozagia.core import sdk_stack
    sdk_stack.audit(graph, impl, queue, read)
    from ozagia.core import sdk_meta_review
    sdk_meta_review.audit(graph, impl, queue, read)
    media_delivery.audit(state, graph, impl, queue, read)
    media_handoff.audit(state, impl, queue, read)
    from ozagia.core import delivery_ci, migration_delivery, plan_delivery, sdk_drift

    migration_delivery.audit(graph, impl, queue, read)
    delivery_ci.audit(state, graph, impl, queue, read)
    from ozagia.core import integration_results
    integration_results.audit(state, graph, impl, queue, read)
    sdk_drift.audit(state, graph, impl, queue, read)
    from ozagia.core import sdk_rollback
    sdk_rollback.audit(graph, impl, queue, read)
    plan_delivery.audit(graph, impl, queue, read)
    from ozagia.core import dependency_evidence, intent_review
    dependencies = intent_review.audit(state, graph, impl, queue, read)
    from ozagia.core import delta_portfolio
    delta_portfolio.audit(graph, impl, queue, read)
    if dependencies is not None:
        dependencies = dependency_evidence.audit_review(state, graph, impl, dependencies)
    from ozagia.core import consumer_intake, inventory_review, media_impact, media_regeneration, sdk_evidence

    sdk_evidence.audit(graph,impl,read)
    inventory_review.audit(graph,impl,read)
    media_impact.audit(graph,impl,queue,read)
    from ozagia.core import media_hls_review
    media_hls_review.audit(graph, impl, queue, read)
    from ozagia.core import controller_hls
    controller_hls.audit(graph, impl, queue, read)
    from ozagia.core import os_lease_review
    os_lease_review.audit(graph, impl, queue, read)
    media_regeneration.audit(state,graph,impl,queue,read)
    from ozagia.core import inventory_repair
    inventory_repair.audit(graph,impl,queue,read)
    from ozagia.core import openapi_repair
    openapi_repair.audit(state,graph,impl,queue,read)
    from ozagia.core import schema_repair
    schema_repair.audit(state,graph,impl,queue,read)
    from ozagia.core import mobile_projection
    mobile_projection.audit(graph,impl,queue,read)
    consumer_intake.audit(state, graph, impl, queue, read)
    check = read(queue["packet_check"], "gate-packet-check-v1")
    require(
        check["result"]["verified"] is True
        and check["result"]["packet"] == queue["independent_review"]
        and check["result"]["write_gate"] == queue["write_gate"]
        and queue["write_gate"]["id"] == review["write_gate"],
        "unbound packet",
    )
    from ozagia.core.stream_host import audit_plans
    from ozagia.core.schedule_review import audit_idle
    from ozagia.core.followup_history import audit as audit_followups
    from ozagia.core.selection_history import audit as audit_selections
    return dict(selection=selection, review=digest([review_index(impl, queue, diagnoses, read), operator]),
                plans=audit_plans(state, graph), dependencies=dependencies, resources=audit_idle(state,graph),
                followups=audit_followups(state,snapshot,latest), starts=audit_selections(state,graph))
