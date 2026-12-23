from hashlib import sha256
import json
import pytest
from ozagia.integrations.ozma import merge_tests as m


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "pin",
        "missing",
        "replaced",
        "wrong_head",
        "wrong_test",
        "skip",
        "changed_files",
        "public",
        "paused",
        "existing",
    ],
)
def test_merge_report_retention(tmp_path, monkeypatch, fault):
    base, head, merge = ("a" * 40, "b" * 40, "c" * 40)
    file = "tests/test_example.py"

    def report(rev):
        return dict(
            integration=dict(base=base, head=rev, ozagia_source="src/ozagia/__init__.py"),
            verification="self-check",
            independent_review=False,
            ok=True,
            status="passed",
            timed_out=False,
            exit_code=0,
            collection_errors=[],
            unsupported_files=[],
            unreported_files=[],
            reported_files=[file],
            selection=dict(
                selected_files=[file],
                changed_files=[file],
                refused=False,
                range=dict(base=base, head=rev),
            ),
            counts=dict(passed=1, skipped=0, failed=0, error=0),
            tests=[dict(nodeid=file + "::test_one", file=file, outcome="passed")],
        )

    branch = tmp_path / "branch.json"
    branch.write_text(json.dumps(report(head)))
    args = (
        tmp_path,
        dict(base_revision=base, revision=head),
        dict(merge=merge, tree="d" * 40),
        branch,
        sha256(branch.read_bytes()).hexdigest(),
        lambda: None,
    )
    raw = json.dumps(report(merge)).encode()
    pin = sha256(raw).hexdigest()
    monkeypatch.setattr(m, "execute", lambda *args: raw)
    dest = tmp_path / (pin + "-tests.json")
    if fault == "public":
        tmp_path.chmod(0o755)
    if fault == "paused":
        (tmp_path / "PAUSE").touch()
    if fault == "existing":
        dest.write_bytes(b"other")
    if fault in ("public", "paused", "existing"):
        with pytest.raises(PermissionError):
            m.verify(*args, save=tmp_path)
        assert not dest.exists() or dest.read_bytes() == b"other"
        return
    first = m.verify(*args, save=tmp_path)
    assert first["report_file"] == dest.name and first["after"] == pin and not first["reused"]
    assert dest.stat().st_mode & 0o777 == 0o600 and dest.read_bytes() == raw
    assert m.verify(*args, save=tmp_path) == first
    monkeypatch.setattr(m, "execute", lambda *args: pytest.fail("executed during replay"))
    if fault == "pin":
        pin = "0" * 64
    if fault == "missing":
        dest.unlink()
    if fault == "replaced":
        dest.write_bytes(b"other")
    if fault in ("wrong_head", "wrong_test", "skip", "changed_files"):
        bad = report(head if fault == "wrong_head" else merge)
        if fault == "wrong_test":
            bad["tests"][0]["nodeid"] += "[other]"
        if fault == "skip":
            bad["tests"][0]["outcome"] = "skipped"
        if fault == "changed_files":
            bad["selection"]["changed_files"] = []
        dest.write_text(json.dumps(bad))
        pin = sha256(dest.read_bytes()).hexdigest()
    if fault == "none":
        first.pop("report_file")
        assert m.verify(*args, replay=(dest, pin)) == dict(first, reused=True)
    else:
        with pytest.raises(OSError):
            m.verify(*args, replay=(dest, pin))
