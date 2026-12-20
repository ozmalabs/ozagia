from hashlib import sha256

import pytest

from ozagia.core import suite_selection as suites


def test_closed_projection_refuses_unreviewed_module_and_preserves_class_names():
    assert suites.dependencies("from .formats import X", "controller.routing.other") == {
        "routing.formats"
    }
    with pytest.raises(ValueError):
        suites.dependencies("from controller.api import X", None)
    assert suites.test_names("class TestX:\n def test_a(self): pass\ndef test_b(): pass") == {
        "TestX::test_a",
        "test_b",
    }


def test_verify_checks_collection_and_outcome_against_independent_inventory(monkeypatch):
    raw = b"class TestX:\n def test_a(self): pass\n"
    monkeypatch.setattr(suites, "projection", lambda *_: ("test.py", {"test.py": raw}))
    member = dict(revision="r")
    names = ["test.py::TestX::test_a[" + str(i) + "]" for i in range(3)]
    record = dict(
        test="test.py",
        revision="r",
        approval=None,
        dispatch_authorized=False,
        inputs={"test.py": sha256(raw).hexdigest()},
        result=dict(collected=names, passed=names.copy(), code=0, failed=[]),
    )
    assert suites.verify(member, 5, None, record)["verified"]
    record["result"]["passed"].pop()
    assert not suites.verify(member, 5, None, record)["verified"]
    names.pop()
    assert not suites.verify(member, 5, None, record)["verified"]
