import pytest

import json

from ozagia.core.drain_review import audit, portfolio_index, review_index


@pytest.mark.parametrize('fault', ['rank', 'proposal', 'reason', 'blocked', 'count', 'diagnostics',
                                  'classification', 'missing', 'grant', 'duplicate', 'linked'])
def test_operator_work_status(tmp_path, fault):
    from ozagia.core.drain_review import work_status_index, digest

    frontier = dict(ranked=[dict(task=str(i)) for i in range(11)])
    jobs = {'p': dict(status='observed', kind='migration-proposal-v1')}
    work = dict(snapshot='s', jobs=jobs, counts=dict(observed=1), deferred={})
    diagnoses = dict(findings={}, classification=None, counts={})
    report = dict(snapshot='s', reason='review or additional capabilities required',
                  counts=dict(observed=1), blocked={}, diagnostics=0,
                  next_requirements=frontier['ranked'][:10], proposals=['p'],
                  approval=None, dispatch_authorized=False)
    for name, value in [('worklist', work), ('frontier', frontier), ('work-status', report),
                        ('review', dict(snapshot='s', shared={}))]:
        (tmp_path / (name + '.json')).write_text(json.dumps(value))
    path = tmp_path / 'work-status.json'

    def read(key, kind):
        assert key == 'p' and kind == 'migration-proposal-v1'

    def check():
        return work_status_index(tmp_path, 's', digest(frontier), diagnoses, {'p': 'd'}, read)

    assert check() == digest(report)
    if fault == 'rank':
        report['next_requirements'].reverse()
    if fault == 'proposal':
        report['proposals'] = ['other']
    if fault == 'reason':
        report['reason'] = 'complete'
    if fault == 'blocked':
        report['blocked'] = jobs
    if fault == 'count':
        report['counts']['observed'] = True
    if fault == 'diagnostics':
        report['diagnostics'] = 1
    if fault == 'classification':
        diagnoses['counts'] = {'other': 1}
    if fault == 'grant':
        report['dispatch_authorized'] = 0
    path.write_text(json.dumps(report))
    if fault == 'missing':
        path.unlink()
    if fault == 'linked':
        (tmp_path / 'other').hardlink_to(path)
    if fault == 'duplicate':
        path.write_text('{"approval":true,' + path.read_text()[1:])
    with pytest.raises(ValueError):
        check()


@pytest.mark.parametrize('fault', ['rank', 'omit', 'grant', 'parent', 'tree', 'plan', 'task', 'link', 'duplicate',
                                   'swapped', 'affected', 'dependency', 'observation'])
def test_frontier_reconstruction(tmp_path, monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import media_delivery, work_generation as w
    from ozagia.core.drain_review import frontier_index

    plan = tmp_path / 'plan.md'
    plan.write_text('A `a.py`\nB `b.py`\n')
    member = dict(id='p', root=str(tmp_path), revision='r', plans=[dict(
        id='plan', path=str(plan), digest=sha256(plan.read_bytes()).hexdigest())])
    tasks = [dict(id=k, local_id=k, project='p', plan='plan', line=i, source='plan.md', summary=k)
             for i, k in enumerate(('a', 'b'), 1)]
    snap = 'a' * 64
    graph = dict(snapshot_digest=snap, members=[member], tasks=tasks, edges=[])
    queue = dict(snapshot_digest=snap, verified_done=[])
    impl = dict(requirements={'a': {}, 'b': {}})
    tree = b'a.py\0b.py\0'
    def git(root, op, *args):
        if op == 'ls-tree':
            return tree
        if op == 'cat-file':
            return b'0'
        return plan.read_bytes() if args[-1] == 'r:plan.md' else b''
    monkeypatch.setattr(media_delivery, 'git', git)
    work = w.Worklist(tmp_path, snap, lambda jobs, done: dict(
        selected=[j['id'] for j in jobs], dispatch_authorized=False, next_ms=None, deferred={}))
    for _ in range(4):
        w.portfolio(work, graph, queue, lambda _: {'a.py', 'b.py'})
        assert work.execute()
    w.portfolio(work, graph, queue, lambda _: {'a.py', 'b.py'})
    path = tmp_path / 'frontier.json'
    saved = json.loads(path.read_bytes())
    from ozagia.core.implementation import inspect_requirement
    index = {t['id']: t for t in tasks}
    for row in saved['ranked']:
        key = work.add('p', 'requirement-check-v1', row,
                       lambda item=row: inspect_requirement(item, member, index, {}, git))
        impl['requirements'][row['task']] = dict(check=key, affected=1, dependencies={})
    assert work.execute()

    def read(key, kind):
        assert work.records[key]['kind'] == kind
        return dict(digest=w.digest(work.results[key]))

    def check():
        return frontier_index(tmp_path, graph, queue, impl, read)

    assert check() == w.digest(saved)
    first = impl['requirements']['a']
    if fault == 'swapped':
        first['check'] = impl['requirements']['b']['check']
    if fault == 'affected':
        first['affected'] = True
    if fault == 'dependency':
        first['dependencies'] = {'b': {'status': 'proposed'}}
    if fault == 'observation':
        work.results[first['check']]['anchor'] = 'different'
    if fault == 'rank':
        saved['ranked'].reverse()
    if fault == 'omit':
        saved['ranked'].pop()
    if fault == 'grant':
        saved['dispatch_authorized'] = 0
    if fault == 'parent':
        work.results[next(k for k, v in work.records.items() if v['kind'] == 'trace-v1')] = {}
    if fault == 'tree':
        tree = b'a.py\0'
    if fault == 'plan':
        plan.write_text('changed')
    if fault == 'task':
        del impl['requirements']['a']
    if fault == 'link':
        (tmp_path / 'other').hardlink_to(path)
    path.write_text(json.dumps(saved))
    if fault == 'duplicate':
        path.write_text('{"approval":true,' + path.read_text()[1:])
    with pytest.raises(ValueError):
        check()


def fixture():
    task = dict(
        id="a",
        project="p",
        source_revision_state="current",
        status="planned",
        blockers=[],
        readiness="unknown",
    )
    graph = dict(snapshot_digest="s", tasks=[task], members=[dict(id="p", revision="r")])
    queue = dict(
        snapshot_digest="s",
        blocked=[],
        unknown=[],
        candidates=[task.copy()],
        verified_done=[],
        ambiguous=[],
    )
    report = dict(
        task=task.copy(),
        snapshot="s",
        ok=True,
        mode="review only",
        revision="r",
        dispatch_authorized=False,
        blockers=[],
    )
    latest = dict(
        snapshot="s",
        dispatch_authorized=False,
        selected=None,
        candidates={"a": report},
        queue=dict(blocked=0, unknown=0, candidates=1, verified_done=0),
    )
    return graph, queue, latest


@pytest.mark.parametrize(
    "mutation",
    ["id", "revision", "dispatch", "mode", "source", "blockers", "selected", "duplicate"],
)
def test_same_size_queue_cannot_mask_drift(mutation):
    g, q, latest = fixture()
    assert portfolio_index(g, q, latest)
    row = latest["candidates"]["a"]
    if mutation == "id":
        latest["candidates"]["b"] = latest["candidates"].pop("a")
    elif mutation == "revision":
        row["revision"] = "new"
    elif mutation == "dispatch":
        row["dispatch_authorized"] = True
    elif mutation == "mode":
        row["mode"] = "live"
    elif mutation == "source":
        row["task"]["source_revision_state"] = "stale"
    elif mutation == "blockers":
        q["candidates"][0]["blockers"] = ["other"]
    elif mutation == "selected":
        latest["selected"] = "a"
    else:
        g["tasks"] *= 2
    with pytest.raises(ValueError):
        portfolio_index(g, q, latest)


def test_proposal_must_match_published_link_and_verifier():
    impl = dict(
        requirements={
            "a": dict(stage="review_required", check="c", proposal="p", verification="v")
        },
        proposal_reconciliation="key",
        combined_ranges="batch",
    )
    queue = dict(engineering={"review_required": ["a"]}, proposal_reconciliation="key")
    link = dict(proposal="p", verification="v")
    record = dict(
        scope=dict(parents=["c", "p", "v", "batch"]),
        result=dict(links={"a": link}, verified=True, acceptance=None),
    )

    def check():
        return review_index(impl, queue, {}, lambda key, kind: record)

    assert check()
    link["verification"] = "other"
    with pytest.raises(ValueError, match="swapped"):
        check()
    queue.pop("proposal_reconciliation")
    with pytest.raises(ValueError, match="stale"):
        check()
    impl.pop("proposal_reconciliation")
    with pytest.raises(ValueError, match="missing proposal"):
        check()


def test_missing_classification():
    with pytest.raises(ValueError, match="missing control"):
        review_index(dict(requirements={}), dict(engineering={}), dict(findings={"x": {}}), None)


def test_unverified_packet_needs_attention(tmp_path):
    graph, queue, latest = fixture()
    common = dict(snapshot="s", dispatch_authorized=False, pins=dict(runtime="r"),
                  independent_review=None, gate_packet=None, packet_verified=False, packet_check=None)
    for name, value in {"graph": graph, "queue": queue, "latest": latest, "implementation": common,
                        "diagnoses": common, "decision-queue": common, "handover-review": common}.items():
        (tmp_path / (name + ".json")).write_text(json.dumps(value))
    with pytest.raises(ValueError, match="needs verification"):
        audit(tmp_path, tmp_path, "s", "r", {})


def test_no_studio_promotion():
    task = "ozmastudio:delivery:R03"
    with pytest.raises(ValueError, match="Studio"):
        review_index(dict(requirements={task: dict(stage="evidence_review")}), {}, {}, None)
