import json
from hashlib import sha256

from ozagia.core.implementation import implement, prerequisite
from ozagia.core.work_generation import Worklist


def test_range_verifier_rejects_missing_middle_and_unrelated_edits():
    from ozagia.core.implementation import propose_ranges, verify_ranges

    raw = b"| G | I1-I3 |\n"
    member = dict(root=".", revision="r")
    index = {"a:p:" + n: dict(local_id=n, project="a", plan="p") for n in ("G", "I1", "I2", "I3")}
    index["a:p:G"].update(line=1, source="plan", needs=["I1-I3"], unknown_dependencies=["I1-I3"])
    checked = dict(
        task="a:p:G",
        line=1,
        source="plan",
        prerequisites={"I1-I3": prerequisite("I1-I3", "a:p:G", index, {})},
    )

    def git(*args):
        return raw

    p = propose_ranges(checked, member, git)
    assert verify_ranges(p, member, git, index, {})["verified"]
    assert not verify_ranges(dict(p, replacement="other"), member, git, index, {})["verified"]
    p["changes"]["I1-I3"].pop(1)
    assert not verify_ranges(p, member, git, index, {})["verified"]
    assert (
        prerequisite("I0g–I0i", "a:p:G", {"a:p:I0" + c: None for c in "ghi"}, {})["status"]
        == "proposed"
    )


def test_prerequisite_range_is_local_complete_and_acyclic():
    index = {k: None for k in ("a:p:I1", "a:p:I2", "a:p:I3", "b:p:I2")}
    assert prerequisite("I1–I3", "a:p:G", index, {})["depends_on"] == ["a:p:I1", "a:p:I2", "a:p:I3"]
    assert prerequisite("I1–I3", "a:p:G", index, {"a:p:I2": ["a:p:G"]})["status"] == "cycle"
    del index["a:p:I2"]
    assert prerequisite("I1–I3", "a:p:G", index, {})["status"] == "incomplete"
    assert prerequisite("I1 review", "a:p:G", index, {})["status"] == "manual"


def test_proposal_needs_independent_check_and_never_approves(tmp_path):
    task = "a:p:G"
    ranked = {"ranked": [dict(task=task, line=1, references=[], suggestions={}, affected=[task])]}
    graph = dict(
        tasks=[dict(id=task, project="a", source="plan", line=1, plan="p")],
        edges=[],
        members=[
            dict(
                id="a",
                root=str(tmp_path),
                revision="rev",
                plans=[dict(id="p", digest=sha256(b"G").hexdigest())],
            )
        ],
    )

    def allocate(items, done):
        return dict(
            selected=[x["id"] for x in items if set(x["needs"]) <= done],
            deferred={},
            next_ms=None,
            dispatch_authorized=False,
        )

    for expected in (True, True, True, False):
        work = Worklist(tmp_path, "a" * 64, allocate)
        implement(
            work,
            ranked,
            graph,
            lambda *_: b"G",
            {task: ("1", lambda c: dict(text=c["anchor"]), lambda p: dict(verified=False))},
        )
        assert work.execute() is expected
    report = json.loads((tmp_path / "implementation.json").read_bytes())
    assert report["requirements"][task]["stage"] == "verification_failed"
    assert report["approval"] is None and not report["dispatch_authorized"]
