from hashlib import sha256

import pytest

from ozagia.core import migration_delivery as m


@pytest.mark.parametrize(
    "fault", ["none", "extra", "parent", "bytes", "tests", "approval", "scope"]
)
def test_exact_migration_delivery(tmp_path, monkeypatch, fault):
    before = ("def " + m.OLD + "(self): pass").encode()
    after = before.replace(m.OLD.encode(), m.NEW.encode())

    def git(root, *args):
        assert root == tmp_path
        if args[0] == "diff-tree":
            return b"M\0" + m.FILE.encode() + b"\0" + (b"M\0other\0" if fault == "extra" else b"")
        if args[0] == "ls-tree":
            return b"100644 blob 1234"
        if args[1] == "-s":
            return (("other" if fault == "parent" else m.BASE) + " " + m.TREE).encode()
        if args[1] == m.BASE + ":" + m.FILE:
            return before
        assert args[1] == m.COMMIT + ":" + m.FILE
        return after + (b"\n" if fault == "bytes" else b"")

    monkeypatch.setattr(m, "original", git)
    member = dict(
        root=tmp_path,
        id="ozma-sdk-coherence",
        revision=m.BASE,
        observed=dict(head=m.BASE, state="clean"),
    )
    proof = dict(
        verified=True,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        links={m.RENAME: dict(revision=m.BASE)},
        files={m.FILE: sha256(after).hexdigest()},
    )
    proposal = dict(
        file=m.FILE,
        old=m.OLD,
        new=m.NEW,
        status="review_required",
        approval=True if fault == "approval" else None,
        dispatch_authorized=False,
        candidate=after.decode(),
        base=sha256(before).hexdigest(),
        sha256=proof["files"][m.FILE],
    )

    def run(method):
        return dict(
            count=4,
            tests=["a", "b", "c", "test_schema_migrations.SchemaMigrations." + method],
            errors=[],
            excluded=[],
            failed_tests=[],
            failures=0,
        )

    verification = dict(verified=True, scope="test name only", before=run(m.OLD), after=run(m.NEW))
    if fault == "tests":
        verification["after"]["tests"][0] = "unrelated"
    if fault == "scope":
        member["observed"]["head"] = m.COMMIT
    if fault != "none":
        with pytest.raises(ValueError, match="unbound SDK"):
            m.inspect(member, proof, proposal, verification)
    else:
        result = m.inspect(member, proof, proposal, verification)
        assert result["commit"] == m.COMMIT and result["verified"] is True
        assert result["approval"] is result["acceptance"] is None
        assert result["dispatch_authorized"] is result["live_handover"] is False


def test_delivery_must_be_present_only_on_bound_snapshot():
    with pytest.raises(ValueError):
        m.audit(dict(snapshot_digest=m.V76), {}, {}, None)
    stale = dict(migration_delivery={"verified": True})
    with pytest.raises(ValueError):
        m.audit(dict(snapshot_digest="other"), stale, stale, None)
