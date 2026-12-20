import pytest

from ozagia.core import disposition_review as review


def test_missing_receipt_never_implies_rollback():
    evidence = {
        "lost": review.expected(),
        **{cut: review.expected_cut(cut) for cut in ("insert", "commit")},
    }
    result = review.inspect(evidence)
    assert result["retry_authorized"] is False and result["live_handover"] is False
    outcomes = result["decisions"]
    assert outcomes["lost_reply"] == outcomes["after_head_advance"] == "committed"
    assert outcomes["changed_body"] == outcomes["changed_precondition"] == "conflict"
    for cut in ("insert", "commit"):
        assert outcomes[cut + "_before"] == "unknown"
        assert outcomes[cut + "_after"] == "committed"
    assert (
        outcomes["other_owner"]
        == outcomes["new_generation"]
        == outcomes["other_authority"]
        == "unknown"
    )


@pytest.mark.parametrize(
    "fault", ["duplicate", "byte", "hash", "integrity", "revision", "missing", "generation"]
)
def test_ambiguous_or_inconsistent_observations(fault):
    row = review.expected()["before"]
    identity = review.ORIGINAL
    if fault == "duplicate":
        row["receipts"] *= 2
    elif fault == "byte":
        row["revisions"][0][3] = "00"
    elif fault == "hash":
        row["receipts"][0][5] = "0" * 64
    elif fault == "integrity":
        row["integrity"] = []
    elif fault == "revision":
        row["revisions"][0][2] = True
    elif fault == "missing":
        row["revisions"].clear()
    else:
        identity = ("sqlite-reference", True)
    request = ("vector-owner", "vector-note", "vector-put-1", 0, b"alpha")
    assert review.disposition(row, request, authority=identity) == "unknown"
