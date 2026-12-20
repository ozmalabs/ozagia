from hashlib import sha256

import pytest

from ozagia.core import suite_selection as suites


def test_comparison_requires_both_pins_and_missing_schemas(monkeypatch):
    member = dict(
        id="ozma-media",
        revision=suites.PINS["ozma-media"][1],
        root="media",
        comparison_sdk=dict(id="ozma-sdk", revision=suites.SDK, root="sdk"),
    )
    monkeypatch.setattr(suites, "SCHEMAS", {"schema": sha256(b"{}").hexdigest()})

    def git(root, cmd, rev, *args):
        if str(root) == "media":
            return f"160000 commit {suites.GITLINK}\tsdk\n".encode()
        if cmd == "ls-tree":
            assert rev == suites.GITLINK
            return b""
        assert rev == suites.SDK + ":schema"
        return b"{}"

    assert suites.comparison(member, git) == {"sdk/schema": b"{}"}
    with pytest.raises(ValueError, match="unexpected schema"):
        suites.comparison(
            member, lambda root, *args: b"present" if str(root) == "sdk" else git(root, *args)
        )
    with pytest.raises(ValueError, match="changed comparison"):
        suites.comparison(
            member, lambda root, cmd, *args: b"bad" if cmd == "show" else git(root, cmd, *args)
        )
    with pytest.raises(ValueError, match="changed controller"):
        suites.comparison(member, lambda *_: b"wrong")
    member["comparison_sdk"]["revision"] = "alternate"
    with pytest.raises(ValueError, match="unreviewed"):
        suites.comparison(member, git)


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
