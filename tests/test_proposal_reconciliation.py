import pytest

from ozagia.core import proposal_reconciliation as review

SOURCE = "a\nb\nc\nd\ne\n"
PATCH = "--- x\n+++ x\n@@ -1,2 +1,3 @@\n a\n-b\n+B\n+extra\n@@ -4,2 +5,2 @@\n d\n-e\n+E\n"


def test_replay_checks_both_coordinate_systems():
    assert review.replay(SOURCE, PATCH, "x") == "a\nB\nextra\nc\nd\nE\n"
    with pytest.raises(ValueError):
        review.replay(SOURCE, PATCH, "x", True)


@pytest.mark.parametrize(
    "old,new",
    [
        ("+++ x", "+++ other"),
        (" a", " z"),
        ("-b", "-z"),
        ("-4,2", "-2,2"),
        ("+5,2", "+4,2"),
        ("+1,3", "+1,2"),
        ("+B", "!B"),
        ("@@ -4", "--- -4"),
    ],
)
def test_rejects_stale_or_malformed_diff(old, new):
    with pytest.raises(ValueError):
        review.replay(SOURCE, PATCH.replace(old, new), "x")


def test_review_requires_exact_task_inventory():
    assert len(review.TASKS) == 19
    with pytest.raises(ValueError, match="inventory"):
        review.reconcile(
            None, dict.fromkeys(review.TASKS - {"ozma-sdk:meta:G08"}), None, None, None
        )
