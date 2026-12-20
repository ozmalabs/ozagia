from copy import deepcopy

import pytest

from ozagia.core import heading_review as review


def fixture():
    tasks = []
    sections = {}
    for i, (local, ref) in enumerate(review.EXPECTED.items(), 1):
        phrase = {
            "D0": "first",
            "D5": "D3, D4 for alpha",
            "D9": "D3, D5; integrate D8",
            "D10": "D6–D9",
        }.get(local, ref.replace(" ", ", "))
        key = "ozmaos:ozmads:" + local
        summary = f"Work (team; {phrase})"
        tasks.append(
            dict(
                project="ozmaos",
                plan="ozmads",
                local_id=local,
                id=key,
                summary=summary,
                line=i,
                source="plan",
                needs=[],
            )
        )
        sections[key] = dict(task=key, heading=f"### {local} — {summary}", source="plan")
    return tasks, dict(revision=review.PINS["ozmaos"][1], digest="pin", sections=sections)


def test_qualifiers_and_grouped_targets_are_review_only(monkeypatch):
    tasks, criteria = fixture()
    before = deepcopy(tasks)
    report = review.trace(tasks, criteria)
    monkeypatch.setattr(review, "inspect_sections", lambda *_: criteria)

    def check():
        return review.verify(dict(revision=criteria["revision"]), tasks, None, report)

    assert check()["reference_count"] == 21 and tasks == before and not report["applied"]
    assert report["rows"]["ozmaos:ozmads:D3"]["references"][0]["target"].endswith(":D1–D2")
    ref = report["rows"]["ozmaos:ozmads:D9"]["references"][-1]
    assert ref["qualifier"] == "integration"
    ref["qualifier"] = "plain"
    with pytest.raises(ValueError):
        check()


def test_changed_import_and_ambiguous_or_missing_phases_are_refused():
    tasks, criteria = fixture()
    for changed in (tasks + [tasks[0]], tasks[1:], tasks[:-1] + [dict(tasks[-1], needs=["D12"])]):
        with pytest.raises(ValueError):
            review.trace(changed, criteria)
    for ref in ("D9–D6", "D1–D99", "D1 or D2"):
        with pytest.raises(ValueError):
            review.expand(ref)
