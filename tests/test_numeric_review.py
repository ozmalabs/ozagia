import ast
import json

import pytest

from ozagia.core.numeric_review import additions, declaration_order, discover


SOURCE = """@dataclass(frozen=True)
class Sample:
    name: str
    limit: int = 7
    def __post_init__(self):
        if self.limit <= 3:
            raise ValueError()
"""
TEST = """import pytest
from controller.sample import Sample
def test_base():
    assert Sample("example").limit == 7
"""


def test_infers_unseen_bound_and_reuses_only_literal_arguments():
    (item,) = discover(SOURCE, TEST)
    assert item["minimum"] == 4 and item["seed"] == {"name": "example"}
    text = additions(TEST, [item])
    assert "limit=4" in text and "limit=3" in text
    assert len(ast.parse(text).body) == len(ast.parse(TEST).body) + 1
    with pytest.raises(ValueError):
        additions(text, [item])
    assert not discover(SOURCE, TEST.replace('"example"', "load()"))
    assert not discover(SOURCE, TEST.replace('"example"', '"https://example.invalid/?token=x"'))


def test_reopen_recovers_source_order_and_rejects_drift():
    source = SOURCE.replace('name: str', 'name: str\n    alias: str')
    test = TEST.replace('"example"', '"example", "second"')
    choices = discover(source, test)
    loaded = json.loads(json.dumps(choices, sort_keys=True))
    assert additions(test, loaded) != additions(test, choices)
    assert additions(test, declaration_order(source, test, loaded)) == additions(test, choices)
    with pytest.raises(ValueError):
        declaration_order(source, test, loaded * 2)
    loaded[0]['seed']['alias'] = 'different'
    with pytest.raises(ValueError):
        declaration_order(source, test, loaded)


def test_unreviewed_shapes_do_not_generate_cases():
    for changed in (
        SOURCE.replace("int =", "float ="),
        SOURCE.replace("<= 3", "<= other"),
        SOURCE.replace("raise ValueError()", "return"),
        SOURCE.replace("self.limit", "other.limit"),
    ):
        assert not discover(changed, TEST)


def test_required_integer_is_supplied_by_the_inferred_boundary():
    (item,) = discover(
        SOURCE.replace("int = 7", "int"), TEST.replace('Sample("example")', 'Sample("example", 8)')
    )
    assert item["seed"] == {"name": "example"} and item["minimum"] == 4


def test_control_review_preserves_existing_detections(monkeypatch):
    from ozagia.core import numeric_review as review

    raw = SOURCE.encode()
    candidate = additions(TEST, discover(raw, TEST))
    (item,) = discover(raw, TEST)
    source = review.SOURCES[0]
    monkeypatch.setattr(
        review, "projection", lambda *_: ("test.py", {source: raw, "test.py": TEST.encode()})
    )

    def run(*args, overlay):
        mutated = overlay[source] != raw
        names = ["test.py::test_base"]
        if overlay["test.py"] != TEST.encode():
            names.append("test.py::" + item["test_name"])
        return dict(
            result=dict(
                code=int(mutated), failed=names if mutated else [], passed=[] if mutated else names
            )
        )

    monkeypatch.setattr(review, "run", run)
    report = dict(
        candidate=candidate,
        base=review.sha256(TEST.encode()).hexdigest(),
        selected=[item],
        attempts=[dict(sha256=review.sha256(candidate.encode()).hexdigest())],
        approval=None,
    )
    report.update(revision="r", file="test.py", dispatch_authorized=False, status="review_required")
    result = review.verify(
        {"revision": "r"},
        0,
        None,
        None,
        None,
        dict(result=dict(passed=["test.py::test_base"])),
        report,
    )
    assert result["verified"] and all(
        x["baseline_failures"] == ["test.py::test_base"] for x in result["detected"]
    )
    report["candidate"] += "\nextra = True\n"
    report["attempts"][-1]["sha256"] = review.sha256(report["candidate"].encode()).hexdigest()
    with pytest.raises(ValueError, match="unbound candidate"):
        review.verify({"revision": "r"}, 0, None, None, None, {}, report)
