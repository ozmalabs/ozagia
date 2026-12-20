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
def test_new_enrollment(tmp_path, fault):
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
        assert audit() == audit() and audit()["live_handover"] is False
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
