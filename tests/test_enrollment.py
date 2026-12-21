import json
from hashlib import sha256

import pytest

from ozagia.core import enrollment as e
from ozagia.core.control_history import control_path
from ozagia.core.round_loop import save
from ozagia.core.stream_host import project_checks
from ozagia.core.work_generation import Worklist


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "orphan",
        "missing_join",
        "duplicate",
        "wrong_version",
        "wrong_parent",
        "lost_control",
        "lost_followup",
        "lost_generated",
        "ambiguous",
        "partial",
        "grant",
    ],
)
def test_new_enrollment(tmp_path, fault, monkeypatch):
    snap = "a" * 64
    task = e.PREFIX + "C0"
    project = task.split(":")[0]
    source = tmp_path / "plan.md"
    source.write_text("plan")
    plan = dict(
        id="plan", path=str(source), digest=sha256(source.read_bytes()).hexdigest(), task_count=1
    )
    graph = dict(
        snapshot_digest=snap,
        members=[dict(id=project, root=str(tmp_path), plans=[plan])],
        tasks=[dict(id=task, plan="plan", project=project, needs=[])],
        edges=[],
    )
    log = tmp_path / "stream-events.jsonl"
    log.touch()
    events = []

    def event(key, stream, owner=project):
        row = dict(
            snapshot=snap,
            selected=[key],
            dispatch_authorized=False,
            deferred={},
            next_ms=None,
            remaining={f"stream/{owner}/{stream}": dict(slots=0, heavy=0)},
        )
        events.append(row)
        with log.open("a") as out:
            out.write(json.dumps(row) + "\n")
        return row

    def schedule(jobs, done):
        job = jobs[0]
        return event(job["id"], job["stream"], job["project"])

    def audit():
        return e.inspect_enrollment(tmp_path, graph)

    assert audit()["starts"] == 0
    project_checks(tmp_path, graph, schedule)
    assert audit()["starts"] == 1 and not audit()["joined"]
    project_checks(tmp_path, graph, schedule)
    assert audit()["joined"]
    controls = e.Controls(tmp_path, snap, e.BASE)
    controls.initialize()
    candidates = e.CandidateHistory(tmp_path, snap, save)

    def candidate(version):
        name = e.candidate_id(snap, task, version)
        event(name, "suite")
        key = name.split("!")[1]
        candidates.reserve(task, version, e.BASE)
        running = dict(snapshot=snap, task=task, dispatch_authorized=False, status="running")
        save(tmp_path / (key + ".json"), running)
        evidence = dict(
            running,
            status="suite_passed",
            revision=e.BASE,
            executed=True,
            approval=None,
            inputs={"sdk": "pin"},
            result=dict(count=4, failures=0, errors=[]),
        )
        candidates.complete(key, dict(running, status="suite_passed", evidence=evidence))
        return key

    key = candidate("v1")
    assert audit()["starts"] == 3
    probe = {"id": "test"}
    path = control_path(tmp_path, task, e.BASE, snap, probe)
    event(path.stem.removeprefix("probe-"), "coverage")
    controls.reserve(path)
    save(
        path,
        dict(
            probe=probe,
            outcome="interrupted: inspect before retry",
            task=task,
            revision=e.BASE,
            snapshot=snap,
        ),
    )
    controls.complete(
        path,
        dict(
            probe=probe,
            outcome="detected",
            task=task,
            revision=e.BASE,
            snapshot=snap,
            approval=None,
            dispatch_authorized=False,
        ),
        lambda: None,
    )
    assert audit()["starts"] == 4
    save(
        tmp_path / "latest.json",
        dict(
            snapshot=snap,
            candidates={
                task: dict(record=key + ".json", disposition="suite_passed", revision=e.BASE)
            },
        ),
    )
    shared = tmp_path / ("shared-" + snap)
    shared.mkdir()
    event("C0", "suite")
    followup = shared / "followup-C0.json"
    save(
        followup,
        dict(
            task=task,
            revision=e.BASE,
            snapshot=snap,
            status="interrupted",
            approval=None,
            dispatch_authorized=False,
        ),
    )
    assert audit()["starts"] == 5 and audit()["held_followups"] == ["C0"]
    work = Worklist(tmp_path, snap, schedule, require_journal=True)
    generated = work.add(project, "review", [], lambda: dict(value=1))
    work.execute()
    assert audit()["starts"] == 6
    if fault == "valid":
        save(tmp_path/'review.json',dict(snapshot=snap,coverage={},shared={}))
        assert audit() == audit() and audit()["live_handover"] is False
        from ozagia.core import selection_history as selections

        with pytest.raises(ValueError):
            selections.audit(tmp_path, graph, recover_owner=lambda: None)
        monkeypatch.setattr(e, "compatible", lambda *_: True)
        assert selections.audit(tmp_path, graph, recover_owner=lambda: None) == audit()["selection"]
        with pytest.raises(ValueError):
            selections.audit(tmp_path, graph)
        return
    if fault == "orphan":
        events.pop(2)
    if fault == "missing_join":
        (tmp_path / ("plans-" + snap) / "shared.json").unlink()
    if fault == "duplicate":
        events.append(events[-1])
    if fault == "wrong_version":
        events[2]["selected"] = [task]
    if fault == "wrong_parent":
        events[2], events[3] = events[3], events[2]
    if fault == "lost_control":
        path.unlink()
    if fault == "lost_followup":
        followup.unlink()
    if fault == "lost_generated":
        (work.folder / (generated + ".json")).unlink()
        (work.history.folder / generated).unlink()
    if fault == "ambiguous":
        candidate("v2")
    if fault == "grant":
        events[0]["dispatch_authorized"] = 0
    log.write_text(
        "".join(json.dumps(row) + "\n" for row in events) + ("{" if fault == "partial" else "")
    )
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        audit()
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}


def test_enrollment_never_reclassifies_history(tmp_path):
    for snap in (e.SNAP, e.REFRESH, e.V76):
        with pytest.raises(ValueError, match="inconsistent portfolio"):
            e.inspect_enrollment(tmp_path, dict(snapshot_digest=snap))
    with pytest.raises(ValueError):
        e.StartHistory(tmp_path, "b" * 64, readonly=True)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('fault', ['valid', 'graph', 'queue', 'media', 'history', 'followup', 'unknown'])
def test_receipt_successor(monkeypatch, fault):
    from ozagia.core import connected_fixture as fixture, media_delivery as media
    snap = fixture.V77
    graph, queue = fixture.BINDINGS[snap]
    assert snap in fixture.HANDOVER and fixture.V76 in fixture.HANDOVER
    if fault == 'graph':
        graph = '0' * 64
    elif fault == 'queue':
        queue = '0' * 64
    elif fault == 'media':
        monkeypatch.setattr(media, 'REVIEWED_SNAPSHOTS', media.REVIEWED_SNAPSHOTS - {snap})
    elif fault == 'history':
        monkeypatch.delitem(e.SUCCESSORS, snap)
    elif fault == 'followup':
        monkeypatch.setattr(e, 'FOLLOWUP_SNAPSHOTS', frozenset())
    elif fault == 'unknown':
        snap = '0' * 64
    assert e.compatible(snap, (graph, queue)) == (fault == 'valid')


def test_successor_binding_is_explicit(monkeypatch):
    from ozagia.core import connected_fixture as fixture, media_delivery as media

    snapshot = "f" * 64
    pair = ("a" * 64, "b" * 64)
    monkeypatch.setitem(fixture.BINDINGS, snapshot, pair)
    monkeypatch.setattr(media, "REVIEWED_SNAPSHOTS", media.REVIEWED_SNAPSHOTS | {snapshot})
    assert not e.compatible(snapshot, pair)
    monkeypatch.setitem(e.SUCCESSORS, snapshot, pair)
    assert not e.compatible(snapshot, pair)
    monkeypatch.setattr(e, "FOLLOWUP_SNAPSHOTS", frozenset({snapshot}))
    assert e.compatible(snapshot, pair) and not e.compatible(snapshot, pair[::-1])


def test_unreviewed_rollover_before_admission(tmp_path):
    from ozagia.core.receipt_refresh import confirm_publication

    for version in (76, 77):
        folder = tmp_path / f"portfolio-v{version}"
        folder.mkdir()
        for name in ("portfolio", "graph", "queue"):
            save(folder / (name + ".json"), {})
    with pytest.raises(ValueError, match="unreviewed successor history"):
        confirm_publication(folder, "a" * 64)


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "missing_suite",
        "count",
        "missing_probe",
        "extra_probe",
        "held",
        "pending",
        "missing_followup",
        "wrong_task",
        "no_join",
    ],
)
def test_complete_inventory(monkeypatch, fault):
    report = dict(joined=True, pending_followups=[], held_followups=[])
    probes = [[str(i), "probe"] for i in range(66)]
    monkeypatch.setattr(e, "CONTROL_SET", e.digest(sorted(probes)))
    inventory = {}
    for task in e.SUITES.keys() | e.PROBES:
        status = "suite_passed" if task in e.SUITES else "review_required"
        inventory[task] = (
            dict(status=status),
            dict(task=task, status=status, evidence=dict(result=dict(count=e.SUITES.get(task)))),
        )
    followups = set(e.COUNTS)
    if fault == "missing_suite":
        inventory.pop(e.PREFIX + "C1")
    if fault == "count":
        inventory[e.PREFIX + "C2"][1]["evidence"]["result"]["count"] = 17
    if fault == "missing_probe":
        probes.pop()
    if fault == "extra_probe":
        probes.append(["other", "probe"])
    if fault == "held":
        report["held_followups"] = ["C0"]
    if fault == "pending":
        report["pending_followups"] = ["C3"]
    if fault == "missing_followup":
        followups.pop()
    if fault == "wrong_task":
        inventory[e.PREFIX + "Q1"][1]["task"] = "other"
    if fault == "no_join":
        report["joined"] = False
    if fault == "valid":
        e.require_complete(report, inventory, probes, followups)
    else:
        with pytest.raises(ValueError):
            e.require_complete(report, inventory, probes, followups)
