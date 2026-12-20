from hashlib import sha256
import json

import pytest

from ozagia.core import roadmap_review as review


def test_three_way_matrix_requires_all_rows_and_exact_semantics():
    raw = "".join(f"| Q{i:02d} | condition | refusal | D2 |\n" for i in range(1, 14)).encode()
    assert len(review.tables([raw] * 3)) == 13
    for changed in (
        raw.replace(b"refusal", b"allow"),
        raw.replace(b"Q01", b"Q02"),
        raw.split(b"| Q13")[0],
    ):
        with pytest.raises(ValueError):
            review.tables([raw, changed, raw])


def test_saved_suite_requires_approved_inventory_and_source_trees():
    common = dict(task=review.C3, snapshot="s", status="suite_passed", dispatch_authorized=False)
    names = [
        "test_authority_boundaries.AuthorityBoundaries.test_" + name
        for name in ("receipt", "release")
    ]
    result = dict(count=2, tests=names, excluded=[], failed_tests=[], failures=0, errors=[])
    inputs = {"spec": "tree"}
    row = dict(
        common,
        evidence=dict(
            common,
            revision=review.CURRENT,
            executed=True,
            approval=None,
            inputs=inputs,
            result=result,
        ),
    )

    def check(trees):
        raw = json.dumps(row).encode()
        link = dict(sha256=sha256(raw).hexdigest(), inputs=review.digest(inputs))
        return review.check_suite(raw, link, "s", trees)

    assert check(inputs) == names
    with pytest.raises(ValueError):
        check({"spec": "other"})
    result["tests"] = names[:1]
    with pytest.raises(ValueError):
        check(inputs)
