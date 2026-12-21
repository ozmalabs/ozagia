import json
from pathlib import Path

import pytest

from ozagia.core import bootstrap_evidence as evidence
from ozagia.core.work_generation import Worklist


def test_withdrawal_on_pin_or_packet_change(tmp_path):
    from ozagia.core.bootstrap_review import withdraw_stale

    queue = tmp_path / "decision-queue.json"
    review = tmp_path / "handover-review.json"
    common = dict(snapshot="s", pins=dict(runtime="r"), packet_verified=True, packet_check="check")
    for snap, runtime, packet in [
        ("s", "r", "other"),
        ("s", "new", "packet"),
        ("new", "r", "packet"),
        ("s", "r", "packet"),
    ]:
        queue.write_text(json.dumps(dict(common, independent_review=packet)))
        review.write_text(json.dumps(dict(common, gate_packet="packet", consistent=True)))
        withdraw_stale(tmp_path, snap, runtime)
        q, h = [json.loads(p.read_bytes()) for p in (queue, review)]
        if (snap, runtime, packet) == ("s", "r", "packet"):
            assert q["independent_review"] == h["gate_packet"] == "packet"
        else:
            assert q["independent_review"] is h["gate_packet"] is None
            assert not q["packet_verified"] and not h["live_handover"]


def test_pending_review_and_wrong_check_never_expose_packet(tmp_path):
    from ozagia.core.bootstrap_review import register, publish_review

    w = Worklist(tmp_path, "a" * 64, None)
    stages = dict(snapshot=w.snapshot, requirements={})
    report = dict(
        snapshot=w.snapshot, pins={"runtime": "r"}, checks={"inventory": dict(status="pending")}
    )
    for name, data in [
        ("implementation", stages),
        ("bootstrap", report),
        ("decision-queue", dict(independent_review="old")),
    ]:
        (tmp_path / (name + ".json")).write_text(json.dumps(data))
    register(w, {})
    read = lambda: json.loads((tmp_path / "decision-queue.json").read_bytes())
    assert read()["independent_review"] is None
    w.results["packet"] = {}
    w.results["check"] = dict(
        verified=True, packet="wrong", approval=None, dispatch_authorized=False, live_handover=False
    )
    assert not publish_review(w, stages, report, "packet", "check")
    assert read()["independent_review"] is None
    w.results["check"]["packet"] = "packet"
    assert publish_review(w, stages, report, "packet", "check")
    assert read()["independent_review"] == "packet" and read()["approval"] is None


@pytest.mark.parametrize(
    "fault",
    ["hold", "authority", "decision", "status", "count", "packet", "acceptance", "parent", "flag"],
)
def test_handover_report_drift(tmp_path, monkeypatch, fault):
    from ozagia.core import bootstrap_review as b

    snap = "a" * 64
    work = Worklist(tmp_path, snap, None)
    report = dict(
        snapshot=snap, pins=dict(runtime="r"), authority_required=["independent acceptance"]
    )
    stages = dict(requirements={"task": dict(stage="dependency_review")})
    verified = dict(
        packet="packet",
        verified=True,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
        write_gate={"id": b.WRITE_GATE},
    )
    work.results.update(packet={}, check=verified)
    assert b.publish_review(work, stages, report, "packet", "check")
    queue = json.loads((tmp_path / "decision-queue.json").read_bytes())
    summary = dict(
        snapshot=snap,
        pins=report["pins"],
        record="key",
        gate_packet="packet",
        candidate_packet="packet",
        packet_check="check",
        packet_verified=True,
        write_gate=b.WRITE_GATE,
        packet_status="observed",
        status="observed",
        consistent=True,
        unmet_checks=[],
        requirements={"dependency_review": 1},
        authority_required=["independent acceptance"],
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
    )
    rows = dict(
        key=dict(result=dict(failures=[]), digest="k"),
        packet=dict(result={}, digest="p"),
        check=dict(
            digest=b.digest(verified),
            scope=dict(
                project="ozagia-bootstrap",
                inputs=b.digest([report, "packet"]),
                parents={"key": "k", "packet": "p"},
            ),
        ),
    )
    monkeypatch.setattr(b, "verify_packet", lambda *args: verified)

    def audit():
        b.audit_handover(
            tmp_path,
            dict(snapshot_digest=snap),
            report,
            stages,
            queue,
            summary,
            lambda k, kind: rows[k],
        )

    audit()
    if fault == "hold":
        queue["deferred_decisions"] = []
    elif fault == "authority":
        summary["authority_required"] = []
    elif fault == "decision":
        queue["operator_decisions"] = [dict(action="approve")]
    elif fault == "status":
        summary["status"] = "accepted"
    elif fault == "count":
        summary["requirements"]["dependency_review"] = True
    elif fault == "packet":
        summary["candidate_packet"] = "other"
    elif fault == "parent":
        rows["check"]["scope"]["parents"].clear()
    elif fault == "flag":
        queue["dispatch_authorized"] = 0
    else:
        queue["acceptance"] = True
    with pytest.raises(ValueError, match="handover"):
        audit()


def test_writer_boundary_requires_append_under_lock():
    from ozagia.core.writer_review import inspect_boundary

    raw = b"class OutcomeStore:\n def _execute(self):\n  with _locked(self):\n   replay()\n   append()\n"
    spec = {"OutcomeStore._execute": ("_locked", "replay", "append")}
    assert inspect_boundary(raw, spec)["anchors"]["OutcomeStore._execute"][-1]["line"] == 5
    with pytest.raises(ValueError):
        inspect_boundary(raw.replace(b"   append()", b"  append()"), spec)


def test_triage_reserves_operator_decisions_for_conflicts(tmp_path):
    from ozagia.core.bootstrap_review import triage

    w = Worklist(tmp_path, "a" * 64, None)
    stages = dict(requirements={"t": dict(stage="adapter_required")}, combined_ranges="batch")
    report = triage(stages, None, w)
    assert not report["operator_decisions"] and report["engineering"]["adapter_required"] == ["t"]
    assert not report["dispatch_authorized"] and report["approval"] is None
    w.results["batch"] = dict(verified=False, cycle=["x", "y", "x"])
    assert triage(stages, None, w)["operator_decisions"][0]["tasks"] == ["x", "y", "x"]


def test_gate_packet_never_promotes_a_blocked_task():
    from ozagia.core.bootstrap_review import GATES, gate_packet

    tasks = [
        dict(
            id="ozagia-bootstrap:ozma-bootstrap-01:" + name,
            local_id=name,
            project="ozagia-bootstrap",
            plan="ozma-bootstrap-01",
            source="plan.md",
            line=i,
            owner="unknown",
            summary=name,
            needs=["B0"],
            blockers=["B0"],
            readiness="blocked",
        )
        for i, name in enumerate(GATES, 1)
    ]
    graph = dict(snapshot_digest="s", tasks=tasks)
    labels = {label for names, _ in GATES.values() for label in names}
    report = dict(snapshot="s", pins={}, checks={k: dict(record=k) for k in labels})
    review = dict(consistent=True, observations={k: "digest" for k in labels})
    packet = gate_packet(graph, report, review)
    assert not packet["live_handover"] and not packet["dispatch_authorized"]
    assert all(
        g["readiness"] == "blocked" and g["acceptance"] is None for g in packet["gates"].values()
    )
    assert not packet["gates"][tasks[-1]["id"]]["evidence"]
    with pytest.raises(ValueError):
        gate_packet(graph, report, dict(review, consistent=False))


@pytest.mark.parametrize('fault', ['module', 'duplicate', 'scope', 'returncode', 'failed', 'live', 'verified'])
def test_regression_identity(monkeypatch, fault):
    from ozagia.core import bootstrap_review as b
    names = ['tests/one.py::first', 'tests/two.py::second']
    monkeypatch.setitem(b.REQUIRED, 'sample', ['first'])
    monkeypatch.setitem(b.INVENTORIES, 'sample', b.digest(sorted(names)))
    data = dict(tests=names, verified=True, live_handover=False, returncode=0, failed=[],
                scope='offline regression only', log_sha256='a' * 64)
    assert b.regression_valid('sample', data, 2)
    names.reverse()
    assert b.regression_valid('sample', data, 2)
    if fault == 'module':
        names[0] = 'tests/other.py::second'
    elif fault == 'duplicate':
        names[0] = names[1]
    else:
        data[{'live': 'live_handover'}.get(fault, fault)] = {
            'scope': 'live', 'returncode': False, 'failed': None, 'live': 0, 'verified': 1,
        }[fault]
    assert not b.regression_valid('sample', data, 2)


@pytest.mark.parametrize('fault', ['task', 'path', 'counts', 'verified', 'imports', 'grant', 'checks',
                                   'parent', 'extra', 'client', 'graph'])
def test_import_identity(fault):
    from ozagia.core import bootstrap_review as b

    graph = dict(edges=[{'from': name, 'kind': kind} for name, kind in (
        ('ozma-sdk:a', 'depends_on'), ('other:b', 'impacts'), ('ozma-sdk:c', 'impacts'),
        ('ozma-sdk:d', 'impacts'))], counts={'tasks': 4}, critical_path={'state': 'partial'})
    parents = {'inventory': 'observed'}
    data = dict(verified=True, checks=dict(queue=True, brief=True, impact=True, critical_path=True),
                task='ozma-sdk:c', imports=2, graph=b.digest(graph), client='client', counts={'tasks': 4},
                critical_path_state='partial')

    def valid():
        return b.import_valid(graph, 'client', 'inventory', 'observed', parents, data)

    assert valid()
    if fault == 'parent':
        parents['other'] = parents.pop('inventory')
    elif fault == 'extra':
        parents['other'] = 'observed'
    elif fault == 'checks':
        data['checks']['queue'] = 1
    else:
        data.update({
            'task': dict(task='ozma-sdk:d'), 'path': dict(critical_path_state='complete'),
            'counts': dict(counts={}), 'verified': dict(verified=False), 'imports': dict(imports=2.0),
            'grant': dict(dispatch_authorized=True), 'client': dict(client='other'), 'graph': dict(graph='other'),
        }[fault])
    assert not valid()


@pytest.mark.parametrize('fault', ['tasks', 'rejected', 'removed', 'grant', 'parent', 'extra',
                                   'candidate', 'edge', 'line', 'approval'])
def test_reimport_identity(monkeypatch, fault):
    import difflib
    from ozagia.core import bootstrap_review as b, media_delivery, proposal_reconciliation as p

    task = p.PLAN + ':C'
    monkeypatch.setattr(p, 'TASKS', {task})
    raw, candidate = 'A–B\nA\nB\n', 'A, B\nA\nB\n'
    monkeypatch.setattr(media_delivery, 'git', lambda *_: raw.encode())
    base = p.fingerprint(raw)
    graph = dict(members=[dict(id='ozagia', root='.', revision='pin', plans=[
        dict(id='ozagia-ui-001', digest=base, task_count=3)])],
        tasks=[dict(id=p.PLAN + ':' + k, project='ozagia', plan='ozagia-ui-001', line=i,
                    needs=['A–B'] if k == 'C' else []) for i, k in enumerate('CAB', 1)],
        rejected_rows=[dict(project='other', plan='other')])
    edges = [[task, p.PLAN + ':' + k] for k in 'AB']
    plan = dict(project='ozagia', path=p.DOC, revision='pin', base=base, candidate_sha256=p.fingerprint(candidate),
                diff=''.join(difflib.unified_diff(raw.splitlines(True), candidate.splitlines(True),
                                                  'a/' + p.DOC, 'b/' + p.DOC)))
    edit = dict(task=task, line=1, changes={'A–B': ['A', 'B']}, replacement='A, B\n', approval=None,
                source=p.DOC, revision='pin', base=base)
    bundle = dict(verified=True, plans={p.PLAN: plan}, proposed_edges=edges.copy(), approval=None,
                  dispatch_authorized=False)
    parents = dict(batch=dict(scope=dict(kind='combined-ranges-v1', project='ozagia', parents={'edit':'pin'}),
                              result=bundle), edit=dict(scope=dict(kind='implementation-v1', project='ozagia'),
                                                        digest='pin', result=edit))
    data = dict(tasks=3, rejected=0, removed_ranges=[[task, 'A–B']], added_edges=edges,
                verified=True, applied=False, base=base, candidate=p.fingerprint(candidate))
    assert b.reimport_valid(graph, parents, data)
    if fault == 'parent':
        del parents['edit']
    elif fault == 'extra':
        parents['other'] = parents['edit']
    elif fault == 'line':
        edit['line'] = 2
    elif fault == 'approval':
        edit['approval'] = True
    else:
        data.update({'tasks': dict(tasks=0), 'rejected': dict(rejected=False), 'removed': dict(removed_ranges=[]),
                     'grant': dict(dispatch_authorized=True), 'candidate': dict(candidate='wrong'),
                     'edge': dict(added_edges=edges[:-1])}[fault])
    assert not b.reimport_valid(graph, parents, data)


@pytest.mark.parametrize('fault', ['before', 'after', 'attempts', 'repair', 'verifier', 'timeout',
                                   'receipt', 'workspace', 'reopen', 'outage', 'report', 'grant',
                                   'cost', 'missing_usage', 'negative', 'requests', 'tokens', 'boolean'])
def test_recovery_witness(fault):
    from ozagia.core import recovery_witness as r

    a, b, c = ('a' * 64, 'b' * 64, 'c' * 64)
    transitions = []
    for name, start, end, status, error, intervention in [
        ('interrupted', a, b, 'interrupted', 'lost_edit_reply', 'reconciled_committed_no_replay'),
        ('resumed', b, c, 'completed', None, 'fresh_recovery_brief'),
        ('cancelled', c, c, 'cancelled', None, 'scripted_sigint_before_commit'),
        ('outage', c, c, 'provider_outage', 'http_503', None),
    ]:
        transitions.append([name + ':start', start, None, None, None])
        transitions.append([name + ':finish', end, status, error, intervention])
    first = ['resumed:review-1', 'accepted', None, c]
    w = dict(initial=a, reconciled=b, source_report='d' * 64, scope=['calculator.py'],
             provider='scripted loopback fixture',
             measurements={name: r.usage(name, 100, [1]*steps, [2]*calls)
                           for name, (_, steps, calls, _) in r.ATTEMPTS.items()},
             transitions=transitions, checks=[[b, 1, False], [c, 0, False]],
             receipts=[dict(workspace=pin, runner='sandbox_python', suite='developer_unittest',
                            exit_code=code, timed_out=False) for pin, code in [(b, 1), (c, 0)]],
             reviews=[first, first, ['resumed:reopen', 'reopened', first[0], c],
                      ['resumed:review-2', 'accepted', 'resumed:reopen', c]],
             tools=dict(read=1, edit=1, run_tests=2), stopped='done', exit_code=0)
    data = dict(witness=w, before=1, after=0, verified=True, tests=['fixture'], failed=[], returncode=0,
                live_handover=False, log_sha256='e' * 64, scope='offline regression only',
                verifier=r.VERIFIER, interruption='lost_edit_reply', reconciliation='committed_no_replay',
                report_digest=w['source_report'], witness_digest=r.digest(w))
    assert r.valid(data)
    if fault == 'attempts':
        transitions.pop()
    elif fault == 'repair':
        w['tools']['edit'] = 2
    elif fault == 'timeout':
        w['checks'][1][2] = True
    elif fault == 'receipt':
        w['receipts'][0]['exit_code'] = 0
    elif fault == 'workspace':
        transitions[2][1] = a
    elif fault == 'reopen':
        w['reviews'].pop(2)
    elif fault == 'outage':
        transitions[-1][1] = b
    elif fault == 'cost':
        w['measurements']['resumed']['cost_usd'] = 0
    elif fault == 'missing_usage':
        del w['measurements']['cancelled']
    elif fault == 'negative':
        w['measurements']['interrupted']['wall_us'] = -1
    elif fault == 'requests':
        w['measurements']['outage']['provider_requests'] = 1
    elif fault == 'tokens':
        w['measurements']['outage']['tokens_in'] = 0
    elif fault == 'boolean':
        w['measurements']['resumed']['model_steps_us'][0] = True
    data['witness_digest'] = r.digest(w)
    data.update({'before': dict(before=True), 'after': dict(after=False), 'verifier': dict(verifier='f' * 64),
                 'report': dict(report_digest='0' * 64), 'grant': dict(dispatch_authorized=True)}.get(fault, {}))
    assert not r.valid(data)


@pytest.mark.parametrize('fault', ['command', 'tool', 'candidate', 'anchor', 'blob', 'journal',
                                   'scope', 'grant', 'member', 'count'])
def test_writer_inventory(monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import bootstrap_review as b, media_delivery

    raw = b'fixture'
    runtime = 'a' * 40
    member = dict(revision=b.WRITER_TREE, plans=[], omissions=[])
    graph = dict(members=[dict(member, id='ozagia-bootstrap', root='.')], rejected_rows=[],
                 unresolved_dependencies=['range'])
    boundary = dict(path='writer.py', sha256=sha256(raw).hexdigest(), anchors={'write': [1]})
    journal = dict(path='README.md', sha256=sha256(raw).hexdigest(), authority=None, production_writer='unverified')
    evidence = dict(boundaries={'source edits': boundary}, project_journal=journal, scope='static')
    data = dict(revision=b.WRITER_TREE, authority='inventory only; writer ownership unverified',
                members={'ozagia-bootstrap': member}, unresolved=1, rejected=0, commands={'cli': 'main'},
                tools=['tool.py'], writer_candidates=['writer.py'], writer_evidence=evidence)
    monkeypatch.setattr(b, 'WRITER_PINS', {key: b.digest(data[key]) for key in b.WRITER_PINS})
    changed = False

    def git(root, op, kind, ref):
        assert (op, kind) == ('cat-file', 'blob')
        return b'changed' if changed and ref == runtime + ':writer.py' else raw

    monkeypatch.setattr(media_delivery, 'git', git)
    assert b.writer_valid(graph, runtime, data)
    if fault == 'command':
        data['commands']['cli'] = 'other'
    elif fault == 'tool':
        data['tools'].clear()
    elif fault == 'candidate':
        data['writer_candidates'].clear()
    elif fault == 'anchor':
        boundary['anchors']['write'][0] += 1
    elif fault == 'blob':
        changed = True
    elif fault == 'journal':
        journal['authority'] = 'claimed'
    elif fault == 'scope':
        evidence['scope'] = 'live'
    elif fault == 'grant':
        data['dispatch_authorized'] = True
    elif fault == 'member':
        member['revision'] = runtime
    else:
        data['unresolved'] = True
    assert not b.writer_valid(graph, runtime, data)


@pytest.mark.parametrize('fault', ['valid', 'missing', 'extra', 'cycle', 'grant', 'owner', 'pilot',
                                   'approval', 'link', 'wrong_stage'])
def test_external_reviews(fault):
    from ozagia.core import bootstrap_review as b

    prefix = 'ozagia-bootstrap:ozma-bootstrap-01:'
    start = prefix + 'B0'
    entry = dict(stage='evidence_review', gate_packet='packet')
    stages = dict(requirements={start: entry})
    gates = {}
    for n, needs in enumerate([[], ['B0'], ['B0'], ['B1', 'B2', 'G2 for writes'], ['B1'],
                               ['B3', 'B4'], ['B5', 'operator-approved live pilot']]):
        name = 'B' + str(n)
        labels, remaining = b.GATES[name]
        gates[prefix + name] = dict(owner='unknown', acceptance=None, source='plan', line=n + 1,
                                    needs=needs, blockers=[prefix + k if k.startswith('B') else k for k in needs],
                                    evidence={k: dict(record=k) for k in labels}, remaining=remaining)
    if fault == 'missing':
        del gates[prefix + 'B2']
    elif fault == 'extra':
        gates['other'] = gates[start]
    elif fault == 'cycle':
        gates[start]['needs'] = ['B6']
    elif fault == 'grant':
        gates[start]['dispatch_authorized'] = True
    elif fault == 'owner':
        gates[start]['owner'] = 'inferred'
    elif fault == 'pilot':
        gates[prefix + 'B6']['evidence']['fixture'] = {}
    elif fault == 'approval':
        gates[start]['acceptance'] = True
    elif fault == 'link':
        entry['gate_packet'] = 'old'
    elif fault == 'wrong_stage':
        entry['stage'] = 'done'
    if fault != 'valid':
        with pytest.raises(ValueError):
            b.external_reviews(stages, 'packet', gates)
        return
    result = b.external_reviews(stages, 'packet', gates)
    assert result['first_review'] == start and not result['dispatch_authorized']
    assert result['gates'][prefix + 'B3']['awaiting_acceptance'] == [prefix + 'B1', prefix + 'B2']
    assert result['gates'][prefix + 'B6']['conditions'] == ['operator-approved live pilot']
    assert all(v['acceptance'] is v['owner'] is None for v in result['gates'].values())


@pytest.mark.parametrize('fault', ['valid', 'grant', 'missing', 'extra', 'changed', 'owner', 'duplicate',
                                   'source', 'drift'])
def test_inventory_brief(fault):
    from ozagia.core import inventory_brief as m

    graph = dict(snapshot_digest='s', manifest_digest='manifest', counts={'tasks': 1},
                 tasks=[dict(id=m.TASK, source='plan', line=2, summary='inventory', owner='unknown')],
                 edges=[dict(kind='depends_on'), dict(kind='impacts', state='unresolved')],
                 unresolved_dependencies=[], rejected_rows=[])
    results = dict(inventory=dict(writer_evidence=dict(project_journal=dict(authority=None))),
                   parity=dict(verified=True, graph=m.digest(graph), counts={'tasks': 1}),
                   portfolio=dict(verified=True, tests=['a']), writers=dict(verified=True, tests=['b']))
    if fault == 'grant':
        results['writers']['dispatch_authorized'] = True
    refs = {k: dict(record=k, sha256=m.digest(v)) for k, v in results.items()}
    gate = dict(evidence=refs, source='plan', line=2, requirement='inventory', owner='unknown', acceptance=None)
    if fault == 'missing':
        del refs['parity']
    elif fault == 'extra':
        refs['other'] = refs['writers']
    elif fault == 'changed':
        results['portfolio']['tests'] = []
    elif fault == 'owner':
        gate['owner'] = 'assumed'
    elif fault == 'duplicate':
        refs['writers'] = refs['portfolio']
    elif fault == 'source':
        gate['line'] = 1
    elif fault == 'drift':
        graph['manifest_digest'] = 'other'
    if fault != 'valid':
        with pytest.raises(ValueError):
            m.build(graph, 'packet', gate, results)
        return
    brief = m.build(graph, 'packet', gate, results)
    assert brief['unresolved_links'] == [graph['edges'][1]] and brief['owner'] is brief['acceptance'] is None
    assert brief['tests'] == {'portfolio': ['a'], 'writers': ['b']}


@pytest.mark.parametrize('fault', ['valid', 'run', 'writer', 'tests', 'scope', 'grant', 'replay'])
def test_inventory_subject(fault):
    from ozagia.core import inventory_brief as m

    inventory = dict(revision='base', writer_evidence=dict(project_journal=dict(authority=None),
                                                          boundaries={'journal': 'path'}))
    brief = dict(task=m.TASK, packet='one', snapshot='v76', owner=None, acceptance=None, approval=None,
                 dispatch_authorized=False, live_handover=False, inventory=inventory, tests=['test_a'],
                 evidence={label: label for label in m.LABELS})

    def review(packet):
        return m.review_subject(brief, dict(record=packet, sha256=m.digest(brief)), packet, 'check', {'runtime': packet})

    before = review('one')
    if fault == 'run':
        brief['packet'] = 'two'
        brief['evidence']['writers'] = 'fresh'
    elif fault == 'writer':
        inventory['writer_evidence']['boundaries']['journal'] = 'changed'
    elif fault == 'tests':
        brief['tests'].append('test_b')
    elif fault == 'scope':
        brief['snapshot'] = 'other'
    elif fault == 'grant':
        brief['acceptance'] = True
    if fault in ('grant', 'replay'):
        with pytest.raises(ValueError):
            review('two' if fault == 'replay' else 'one')
        return
    after = review(brief['packet'])
    assert (after['subject'] == before['subject']) == (fault in ('valid', 'run'))
    assert (after['run'] == before['run']) == (fault == 'valid')
    assert after['owner'] is after['acceptance'] is None and not after['dispatch_authorized']


@pytest.mark.parametrize('fault', ['valid', 'pending', 'packet', 'brief', 'grant', 'owner', 'check',
                                   'summary', 'missing', 'pin'])
def test_review_withdrawal(tmp_path, fault, monkeypatch):
    # This fixture exercises report-pair consistency without a generated portfolio.
    monkeypatch.setattr('ozagia.core.bootstrap_review.handover_current', lambda *args: True)
    from ozagia.core import bootstrap_review as b
    from ozagia.core.connected_fixture import V76

    limits = dict(approval=None, dispatch_authorized=False, live_handover=False)
    common = dict(snapshot=V76, pins=dict(runtime='r'), packet_verified=True, packet_check='check', **limits)
    q = dict(common, independent_review='packet', inventory_brief=dict(record='a' * 64, sha256='b' * 64),
             external_reviews=dict(packet='packet', gates={'B0': dict(owner=None)}, **limits))
    h = dict(common, gate_packet='packet', candidate_packet='packet', consistent=True,
             status='observed', packet_status='observed', queue_digest=b.digest(q))
    if fault == 'pending':
        q['independent_review'] = h['gate_packet'] = None
        q['packet_verified'] = h['packet_verified'] = False
    if fault == 'packet':
        q['external_reviews']['packet'] = 'old'
        h['queue_digest'] = b.digest(q)
    if fault == 'brief':
        q['inventory_brief']['record'] = 'c' * 64
    if fault == 'grant':
        q['dispatch_authorized'] = True
        h['queue_digest'] = b.digest(q)
    if fault == 'owner':
        q['external_reviews']['gates']['B0']['owner'] = 'other'
    if fault == 'check':
        h['packet_check'] = 'old'
    if fault == 'summary':
        h['status'] = 'pending'
    if fault == 'missing':
        del q['inventory_brief']
        h['queue_digest'] = b.digest(q)
    queue, review = tmp_path / 'decision-queue.json', tmp_path / 'handover-review.json'
    queue.write_text(json.dumps(q))
    review.write_text(json.dumps(h))
    (tmp_path / b.PAIR).write_text(json.dumps(dict(queue=q, summary=h)))
    for _ in range(2):
        b.withdraw_stale(tmp_path, V76, 'new' if fault == 'pin' else 'r')
        actual, summary = json.loads(queue.read_bytes()), json.loads(review.read_bytes())
        if fault == 'valid':
            assert actual == q and summary == h
        else:
            assert actual['independent_review'] is summary['gate_packet'] is None
            assert 'inventory_brief' not in actual and 'external_reviews' not in actual
            assert actual['dispatch_authorized'] is summary['packet_verified'] is False
    work = Worklist(tmp_path, V76, None)
    work.results.update(packet={}, check=dict(verified=True, packet='packet', **limits))
    pending = b.publish_queue(work, dict(requirements={}), common, 'packet', 'check')
    assert pending['independent_review'] is None and pending['packet_verified'] is False


def test_review_refuses_changed_observation_and_handover_claim(tmp_path):
    from ozagia.core.bootstrap_review import read_record, reconcile
    from ozagia.core.work_generation import digest

    scope = dict(snapshot="s")
    key = digest(scope)
    path = tmp_path / (key + ".json")
    row = dict(
        scope=scope,
        result={"ok": True},
        digest=digest({"ok": True}),
        approval=None,
        dispatch_authorized=False,
        status="observed",
    )
    path.write_text(json.dumps(row))
    assert read_record(tmp_path, key, "s") == row
    path.write_text(json.dumps(dict(row, result={"ok": False})))
    with pytest.raises(ValueError):
        read_record(tmp_path, key, "s")
    with pytest.raises(ValueError):
        reconcile(tmp_path, dict(snapshot="s", live_handover=True), dict(snapshot_digest="s"))


def test_nested_rust_test_does_not_inflate_parent_totals():
    text = """test helper ... ok
test parent ...{space}
running 1 test
test helper ... ok
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out;
ok
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;
"""
    text = text.format(space=" ")
    assert evidence.rust_inventory(text) == ["helper", "parent"]
    assert not evidence.rust_inventory(text.replace("2 passed", "3 passed"))


def test_producer_predicate_repair_is_review_only(tmp_path):
    from ozagia.core.identity_review import FILE, OLD, repair

    target = tmp_path / FILE
    target.parent.mkdir()
    raw = f'def test_native_order():\n    producer = "producer"\n    return lambda: {OLD}\n'
    target.write_text(raw)
    report, candidate = repair(tmp_path, "revision", "snapshot")
    assert report["status"] == "review_required" and len(report["baseline"]) == 2
    assert len(report["attempts"]) == 1 and not report["attempts"][0]["failed"]
    assert target.read_text() == raw and candidate != raw and report["approval"] is None


def test_reimport_rejects_hidden_approval_or_missing_edges():
    tasks = [dict(id="a:p:" + key, status="open", needs=[]) for key in ["I1", "I2", "G"]]
    before = ([*tasks[:2], dict(tasks[2], needs=["I1–I2"])], [])
    after = ([*tasks[:2], dict(tasks[2], needs=["I1", "I2"])], [])
    edges = [["a:p:G", t["id"]] for t in tasks[:2]]
    assert evidence.compare_rows(before, after, edges)["removed_ranges"] == [["a:p:G", "I1–I2"]]
    with pytest.raises(ValueError):
        evidence.compare_rows(before, after, edges[:1])
    after[0][2]["status"] = "done"
    with pytest.raises(ValueError):
        evidence.compare_rows(before, after, edges)


def test_bootstrap_restart_never_replays_or_confers_handover(tmp_path, monkeypatch):
    from ozagia.core import bootstrap_review, candidate_review

    monkeypatch.setattr(candidate_review, "register", lambda *_: None)

    monkeypatch.setattr(
        bootstrap_review, "reconcile", lambda *_: dict(consistent=False, failures=["recovery"])
    )
    snap = "a" * 64
    (tmp_path / "implementation.json").write_text(json.dumps(dict(snapshot=snap, requirements={})))

    def allocate(items, done):
        return dict(
            selected=[item["id"] for item in items[:1]],
            deferred={},
            next_ms=None,
            dispatch_authorized=False,
        )

    calls = []

    def check(name, *args):
        calls.append(name)
        return dict(verified=name != "recovery")

    monkeypatch.setattr(evidence, "inventory", lambda *args: dict(commands=["a"]))
    monkeypatch.setattr(evidence, "parity", lambda *args: dict(verified=True))
    monkeypatch.setattr(evidence, "offline_check", check)
    # One slot: inventory, parity, every suite, reconciliation, then drain.
    for _ in range(len(evidence.SUITES) + 4):
        work = Worklist(tmp_path, snap, allocate)
        evidence.bootstrap(
            work,
            dict(snapshot_digest=snap),
            dict(snapshot_digest=snap),
            lambda *_: b"pin",
            tmp_path,
            Path("src"),
            None,
            None,
            "hash",
            tmp_path,
        )
        advanced = work.execute()
    assert not advanced
    result = json.loads((tmp_path / "bootstrap.json").read_bytes())
    assert sorted(calls) == sorted(evidence.SUITES)
    assert json.loads((tmp_path / "handover-review.json").read_bytes())["consistent"] is False
    assert result["review_required"] == ["recovery"]
    assert (
        result["approval"] is None
        and not result["live_handover"]
        and not result["dispatch_authorized"]
    )
