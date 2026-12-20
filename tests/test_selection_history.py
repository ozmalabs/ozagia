import pytest
import json

from ozagia.core.selection_history import reconcile


@pytest.mark.parametrize(
    "fault",
    [
        "later_reuse",
        "early_baseline",
        "early_check",
        "same_batch",
        "no_survivor",
        "wrong_inputs",
        "lost_link",
        "extra_link",
        "changed_outcome",
        "missing_shared",
    ],
)
def test_storage_trigger(fault):
    from ozagia.core import selection_history as m

    probe = dict(
        source="tools/storage_reference.py", modules=["consumer"], inputs={"pin": "a"}, test="test"
    )
    owner = dict(
        probe,
        modules=["test_storage_reference"],
        exclude=[],
        test=m.OWNER_TEST,
        test_sha256=m.OWNER_SHA,
    )
    key = m.sha256(json.dumps(owner, sort_keys=True).encode()).hexdigest()
    rows = {
        "probe-a.json": dict(task="first", outcome="survived", probe=probe),
        "probe-b.json": dict(task="later", outcome="survived", probe=probe),
        "shared/storage-suite.json": dict(inputs={"pin": "a"}),
        "shared/" + key + ".json": dict(probe=owner, outcome="detected"),
    }
    events = [dict(selected=[name]) for name in ["a", m.BASELINE, key, "b"]]
    parents = [
        dict(task=rows[name]["task"], record=name) for name in rows if name.startswith("probe-")
    ]
    report = {key: dict(parents=parents, outcome="detected")}
    if fault == "early_baseline":
        events[0], events[1] = events[1], events[0]
    if fault == "early_check":
        events[0], events[2] = events[2], events[0]
    if fault == "same_batch":
        events[2]["selected"].append(events.pop(0)["selected"][0])
    if fault == "no_survivor":
        rows["probe-a.json"]["outcome"] = "error_review"
    if fault == "wrong_inputs":
        rows["shared/storage-suite.json"]["inputs"] = {}
    if fault == "lost_link":
        parents.pop()
    if fault == "extra_link":
        parents.append(parents[0])
    if fault == "changed_outcome":
        report[key]["outcome"] = "survived"
    if fault == "missing_shared":
        rows.pop("shared/" + key + ".json")
    if fault == "later_reuse":
        assert m.storage_parents(rows, events, review=report) == {m.BASELINE: ["a"], key: ["a"]}
    else:
        with pytest.raises(ValueError):
            m.storage_parents(rows, events, review=report)


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "missing",
        "duplicate",
        "wrong_version",
        "wrong_stream",
        "stale",
        "grant",
        "other_task",
        "legacy",
        "lost_row",
    ],
)
def test_candidate_event_version(tmp_path, monkeypatch, fault):
    from ozagia.core import selection_history as m

    snap = "a" * 64
    task = "sdk:plan:Q1"
    old = m.identity(snap, task, "old")
    new = m.identity(snap, task, "new")
    rows = {old: dict(task=task, version="old")}
    prior = dict(snapshot=snap, selected=[task], dispatch_authorized=False)
    monkeypatch.setattr(m, "LEGACY_ROWS", m.digest(rows))
    monkeypatch.setattr(m, "LEGACY_EVENTS", m.digest([prior]))
    log = tmp_path / "stream-events.jsonl"
    log.touch()
    events = [prior]

    def allocate(items, done):
        assert items == [dict(id=task + "!" + new)]
        result = dict(
            snapshot=snap,
            selected=[items[0]["id"]],
            dispatch_authorized=False,
            remaining={"stream/sdk/suite": dict(slots=0, heavy=0)},
        )
        if fault == "grant":
            result["dispatch_authorized"] = 0
        if fault == "wrong_version":
            result["selected"] = [task + "!" + old]
        if fault == "wrong_stream":
            result["remaining"]["stream/sdk/suite"]["slots"] = 1
        if fault != "missing":
            events.append(result)
        if fault == "duplicate":
            events.append(result)
        if fault == "stale":
            events.append(prior)
        log.write_text("".join(json.dumps(e) + "\n" for e in events))
        return result

    def select():
        return m.select_candidate(
            tmp_path, snap, [dict(id=task)], set(), {task: ("new", None)}, allocate
        )

    if fault in ("missing", "duplicate", "wrong_version", "wrong_stream", "stale", "grant"):
        with pytest.raises(ValueError):
            select()
        return
    assert select() == [task]
    with pytest.raises(ValueError):
        m.select_candidate(
            tmp_path,
            snap,
            [dict(id=task)],
            set(),
            {task: ("new", None)},
            lambda *args: pytest.fail("repeated debit"),
        )
    if fault != "lost_row":
        rows[new] = dict(task=task, version="new")
    if fault == "other_task":
        events[-1]["selected"] = ["other!" + new]
    if fault == "legacy":
        events[-1]["selected"] = [task]
    if fault == "valid":
        assert set(m.candidate_groups(snap, rows, events)) == {task, task + "!" + new}
    else:
        with pytest.raises(ValueError):
            m.candidate_groups(snap, rows, events)


@pytest.mark.parametrize(
    "fault",
    [
        "versions",
        "missing_start",
        "extra_start",
        "duplicate",
        "unselected",
        "parent",
        "same_batch",
        "stream",
        "authority",
        "lost_version",
        "missing_control",
        "unknown",
    ],
)
def test_selection_inventory(fault):
    def item(stream, *parents, count=1):
        return dict(streams=["stream/" + stream], parents=list(parents), count=count)

    def event(ids, *streams):
        return dict(
            selected=ids,
            remaining={"stream/" + s: dict(slots=0) for s in streams},
            dispatch_authorized=False,
        )

    expected = {
        "plan": item("a/plan"),
        "join": item("b/join", "plan"),
        "candidate": item("a/suite", "join", count=2),
        "control": item("a/coverage", "candidate"),
        "generated": item("c/review", "control"),
    }
    events = [
        event(["plan"], "a/plan"),
        event(["join"], "b/join"),
        event(["candidate"], "a/suite"),
        event(["control"], "a/coverage"),
        event(["generated"], "c/review"),
        event(["candidate"], "a/suite"),
    ]
    if fault == "versions":
        assert reconcile(expected, events) == reconcile(expected, events + [event([])])
        return
    if fault == "missing_start":
        del expected["generated"]
    if fault == "extra_start":
        events.append(events[2])
    if fault == "duplicate":
        events[2]["selected"].append("candidate")
    if fault == "unselected":
        events.pop(4)
    if fault == "parent":
        events[3], events[4] = events[4], events[3]
    if fault == "same_batch":
        events[3:5] = [event(["control", "generated"], "a/coverage", "c/review")]
    if fault == "stream":
        events[4] = event(["generated"], "a/review")
    if fault == "authority":
        events[0]["dispatch_authorized"] = 0
    if fault == "lost_version":
        expected["candidate"]["count"] = 1
    if fault == "missing_control":
        del expected["control"]
    if fault == "unknown":
        events.append(event(["unknown"], "a/coverage"))
    with pytest.raises(ValueError):
        reconcile(expected, events)
