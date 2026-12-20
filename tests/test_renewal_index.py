from datetime import datetime, timedelta, timezone
import json

import pytest

from ozagia.core.renewal_checks import check_batches
from ozagia.core.renewal_index import verify, inventory
from ozagia.core.receipt_refresh import renewal_plan
from ozagia.core.renewal_review import renewal_diff


def fixture(state):
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    key = "sdk:plan:a"
    pin = "a" * 64
    receipt = dict(
        state="passed",
        observed_at=(now - timedelta(hours=23)).isoformat(),
        revision="r",
        observed_revision="r",
        max_age_seconds=86400,
    )
    graph = dict(
        ok=True,
        snapshot_digest="s",
        members=[dict(id="sdk", revision="r", observed=dict(state="clean", head="r"))],
        ci_evidence={key: receipt},
    )
    previous = [dict(receipt, task=key)]
    plan = renewal_plan(graph, "s", now)
    bindings = {"sdk": ("r", [key], pin)}
    checks = check_batches(
        state, plan, "s", {"sdk": (*bindings["sdk"], lambda: {key: "b" * 64})}, clock=lambda: now
    )
    row = checks["sdk"]
    data = json.loads((state / row["record"]).read_bytes())
    proof = dict(
        status="integrity_checked",
        scope=data["scope"],
        finished_at=data["finished_at"],
        approval=None,
        dispatch_authorized=False,
        manifest_sha256="b" * 64,
        checked_counts={"tests": 1},
    )
    row.update(integrity=proof.copy(), artifacts="sdk-revalidation-s-" + pin)
    plan.update(sdk_verification=row, preview=renewal_diff(previous, plan, checks, now))
    return state, graph, previous, plan, now, bindings, lambda *_: proof


def test_reinspection_never_reissues_or_rewrites(tmp_path):
    args = fixture(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    verify(*args)
    verify(*args)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize('fault',['before','due','after','expiry','authority','preview','bad_deadline'])
def test_renewal_window_crossing(tmp_path,fault):
    from ozagia.core.renewal_index import RenewalDue
    _,graph,receipts,_,now,bindings,_=fixture(tmp_path)
    due=now-timedelta(hours=1)
    before=due-timedelta(microseconds=1)
    plan=renewal_plan(graph,'s',before)
    rev,tasks,pin=bindings['sdk']
    checks=check_batches(tmp_path,plan,'s',{'sdk':(rev,tasks,pin,lambda:pytest.fail('unexpected verifier'))},clock=lambda:before)
    checks['sdk']['artifacts']=None
    plan.update(sdk_verification=checks['sdk'],preview=renewal_diff(receipts,plan,checks,before))
    if fault=='authority':
        plan['dispatch_authorized']=0
    if fault=='preview':
        plan['preview']['dispatch_authorized']=0
    if fault=='bad_deadline':
        plan['next_event']=None
    saved={p:p.read_bytes() for p in tmp_path.iterdir()}
    def audit(at):
        verify(tmp_path,graph,receipts,plan,at,bindings,lambda *_:pytest.fail('unexpected inspection'))
    if fault=='before':
        audit(before)
    elif fault in ('due','after'):
        with pytest.raises(RenewalDue):
            audit(due if fault=='due' else now)
    else:
        with pytest.raises(ValueError):
            audit(due+timedelta(hours=2) if fault=='expiry' else due)
    assert saved=={p:p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize('fault', ['none', 'digest', 'unknown', 'pause', 'queue', 'evidence', 'timestamp', 'record', 'prepared', 'review',
                                   'permissions', 'truncate', 'alias', 'duplicate_queue', 'duplicate_manifest',
                                   'lost_confirmation', 'stage_swap'])
def test_reviewed_publication_rechecks_evidence_before_rename(tmp_path, monkeypatch, fault):
    from hashlib import sha256
    from ozagia.core import receipt_refresh as refresh

    state = tmp_path / 'ozagia-rounds'
    prior = tmp_path / 'portfolio-v1'
    staged = tmp_path / '.stage'
    ledger = tmp_path / 'ledger'
    for path in (state, prior, staged):
        path.mkdir(mode=0o700)
    args = fixture(state)
    _, graph, previous, report, now, _, _ = args
    monkeypatch.setattr(refresh, '_now', lambda: now)
    (state / 'renewal.json').write_text(json.dumps(report))
    (prior / 'portfolio.json').write_text(json.dumps({'ci': previous}))
    (prior / 'graph.json').write_text(json.dumps(graph))
    (prior / 'queue.json').write_text(json.dumps({'snapshot_digest': 's'}))
    record_hash = sha256((state / report['sdk_verification']['record']).read_bytes()).hexdigest()
    reviewed = {'sdk': ('b' * 64, record_hash)}
    def audit(folder):
        assert folder == prior
        verify(*args)
        frozen = {k: v for k, v in report.items() if k != 'evaluated_at'}
        return sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()

    def load(path):
        if path.parent == prior:
            return graph
        return dict(snapshot_digest='new', ok=True, tasks=[], members=[], counts=dict(stale_ci=0, rejected_ci=0))

    def project(source):
        if source['snapshot_digest'] == 'new':
            return dict(snapshot_digest='new', candidates=[], blocked=[], unknown=[], ambiguous=[], verified_done=[])
        return dict(snapshot_digest=source['snapshot_digest'])

    rows = refresh.reviewed_rows(tmp_path, 2, reviewed, audit, load, project)
    assert rows == [dict(previous[0], observed_at=now.isoformat())]
    if fault == 'timestamp':
        rows[0]['observed_at'] = (now - timedelta(seconds=1)).isoformat()
    if fault == 'digest':
        reviewed['sdk'] = ('c' * 64, record_hash)
    if fault == 'record':
        reviewed['sdk'] = ('b' * 64, 'c' * 64)
    if fault == 'prepared':
        ledger.write_text('Prepared receipt refresh v2 earlier; publication pending.')
    if fault == 'unknown':
        reviewed['other'] = reviewed['sdk']
    (staged / 'portfolio.json').write_text(json.dumps({'ci': rows}))
    fresh_graph = load(staged / 'portfolio.json')
    (staged / 'queue.json').write_text(json.dumps(project(fresh_graph)))
    if fault == 'duplicate_queue':
        path = staged / 'queue.json'
        path.write_text('{"snapshot_digest":"other",' + path.read_text()[1:])
    if fault == 'duplicate_manifest':
        path = staged / 'portfolio.json'
        path.write_text('{"ci":[],' + path.read_text()[1:])
    (staged / 'graph.json').write_text(json.dumps(fresh_graph))
    review = refresh._review(fresh_graph, project(fresh_graph))
    if fault == 'review':
        review['approval'] = True
    (staged / 'review.json').write_text(json.dumps(review))
    original = refresh._note
    def note(out, text):
        original(out, text)
        if text.startswith('Published') and fault == 'lost_confirmation':
            ledger.write_text('lost')
        if text.startswith('Prepared'):
            if fault == 'permissions':
                staged.chmod(0o755)
            elif fault == 'truncate':
                ledger.write_text('')
            elif fault == 'alias':
                (tmp_path/'alias').hardlink_to(ledger)
            elif fault == 'stage_swap':
                import shutil
                shutil.copytree(staged.rename(tmp_path/'original'), staged)
            if fault == 'pause':
                (state / 'PAUSE').touch()
            elif fault == 'queue':
                (prior / 'queue.json').write_text('{}')
            elif fault == 'evidence':
                (state / report['sdk_verification']['record']).with_suffix('.finished').unlink()

    monkeypatch.setattr(refresh, '_note', note)
    def run():
        return refresh.publish(tmp_path, 2, staged, ledger, reviewed, load, project, audit=audit)

    if fault == 'none':
        assert run() == 'new'
        assert 'Published' in ledger.read_text()
    elif fault == 'lost_confirmation':
        with pytest.raises(RuntimeError, match='already renamed'):
            run()
        assert (tmp_path/'portfolio-v2').exists() and not staged.exists()
        assert ledger.read_text() == 'lost'
    else:
        with pytest.raises(ValueError):
            run()
        assert staged.exists() and not (tmp_path / 'portfolio-v2').exists()
        assert not ledger.exists() or 'Published' not in ledger.read_text()


def test_equal_count_duplicate_cannot_replace_missing_task():
    with pytest.raises(ValueError, match="inventory"):
        inventory([{"task": "a"}] * 2, dict(ci_evidence={"a": {}, "b": {}}))


@pytest.mark.parametrize(
    "fault",
    [
        "marker",
        "confirmation",
        "boolean_count",
        "record",
        "scope",
        "adapter",
        "preview",
        "count",
        "deadline",
        "outside",
        "authority",
    ],
)
def test_stale_review_rejected(tmp_path, fault):
    args = fixture(tmp_path)
    report = args[3]
    row = report["sdk_verification"]
    path = tmp_path / row["record"]
    if fault == "marker":
        path.with_suffix(".started").write_text("{}")
    elif fault == "confirmation":
        path.with_suffix(".finished").write_text("{}")
    elif fault == "boolean_count":
        row["integrity"]["checked_counts"] = {"tests": True}
    elif fault == "record":
        path.unlink()
    elif fault == "scope":
        row["artifacts"] = "elsewhere"
    elif fault == "adapter":
        row["verifier"] = "c" * 64
    elif fault == "preview":
        report["preview"]["changes"].clear()
    elif fault == "count":
        row["integrity"]["checked_counts"] = {"tests": 2}
    elif fault == "deadline":
        report["next_event"] = None
    elif fault == "outside":
        row["status"] = "outside_window"
    else:
        report["approval"] = "yes"
    with pytest.raises(ValueError):
        verify(*args)
