import pytest

from ozagia.core.selection_history import reconcile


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
