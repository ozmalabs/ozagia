from hashlib import sha256

import pytest

from ozagia.core import qualification_review as review


def fixture():
    labels = [
        "D2",
        "D3",
        "D3, D10",
        "D4",
        "D5",
        "D6, D9",
        "D7",
        "D8",
        "D9",
        "D10",
        "D10",
        "D11",
        "D12–D13",
    ]
    header = "## Qualification matrix\n\n| ID | Test or fault | Required observation | Gate |\n|---|---|---|---|\n"
    raw = (
        header
        + "".join(
            f"| Q{i:02d} | fault | observation | {label} |\n" for i, label in enumerate(labels, 1)
        )
    ).encode()
    criteria = dict(
        digest=sha256(raw).hexdigest(),
        sections={review.PREFIX + x: {} for x in ["D1–D2", *[f"D{i}" for i in range(3, 14)]]},
    )
    return raw, criteria


def test_grouped_and_shared_gates_remain_open():
    raw, criteria = fixture()
    rows = review.matrix(raw, criteria)
    mapped = review.verify(raw, rows)
    assert len(mapped) == 12 and sum(map(len, mapped.values())) == 16
    assert mapped[review.PREFIX + "D1–D2"] == ["Q01"]
    assert mapped[review.PREFIX + "D12"] == mapped[review.PREFIX + "D13"] == ["Q13"]
    assert all(r["qualified"] is False for r in rows.values())


@pytest.mark.parametrize(
    "field,value",
    [("qualified", True), ("tasks", []), ("gate", "D3"), ("required", "weakened"), ("line", 0)],
)
def test_modified_qualification_evidence_refused(field, value):
    raw, criteria = fixture()
    rows = review.matrix(raw, criteria)
    rows["Q04"][field] = value
    with pytest.raises(ValueError):
        review.verify(raw, rows)


def test_missing_and_duplicate_cases_refused():
    raw, criteria = fixture()
    for changed in (raw.replace(b"Q03", b"Q02"), raw.split(b"| Q13")[0]):
        with pytest.raises(ValueError):
            review.matrix(changed, dict(criteria, digest=sha256(changed).hexdigest()))
