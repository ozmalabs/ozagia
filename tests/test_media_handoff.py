from hashlib import sha256

import pytest

from ozagia.core import media_delivery as delivery, media_handoff as h


def evidence(monkeypatch):
    policy = b"All contributions must include a DCO sign-off"
    patch = b"review only"
    added = [f"test.py::case{i}" for i in range(9)]
    monkeypatch.setattr(delivery, "ADDED_IDS", h.digest(added))
    monkeypatch.setattr(h, "POLICY", sha256(policy).hexdigest())
    files = {path: sha256(path.encode()).hexdigest() for path in delivery.TARGETS.values()}
    index = dict(base=h.BASE, tree=h.REVIEW_TREE, patch=sha256(patch).hexdigest(), files=files, **h.LIMITS)
    check = dict(tree=h.REVIEW_TREE, patch=index['patch'], verified=True, baseline=139,
                 passed=148, added=added, **h.LIMITS)
    return policy, patch, index, check


@pytest.mark.parametrize('fault', ['substitution', 'missing_test', 'count', 'extra_grant', 'file', 'extra_file'])
def test_export_refuses_before_creation(tmp_path, monkeypatch, fault):
    policy, patch, index, check = evidence(monkeypatch)
    def git(root, op, *args):
        if op == 'diff':
            return patch
        return policy if args[0].endswith(':CONTRIBUTING.md') else args[0].split(':', 1)[1].encode()
    monkeypatch.setattr(h, 'git', git)
    if fault == 'substitution':
        check['added'][-1] = 'test.py::other'
    if fault == 'missing_test':
        check['added'].pop()
    if fault == 'count':
        check['passed'] = 147
    if fault == 'extra_grant':
        check['publication_authorized'] = True
    if fault == 'file':
        index['files'][next(iter(index['files']))] = '0' * 64
    if fault == 'extra_file':
        index['files']['extra'] = '0' * 64
    path = tmp_path / 'review.patch'
    with pytest.raises(ValueError):
        h.export(path, tmp_path, index, check)
    assert not path.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "policy",
        "patch",
        "approval",
        "verification",
        "missing",
        "changed",
        "grant",
        "symlink",
        "hardlink",
        "mode",
        "special",
        "numeric",
        "record",
        "fifo",
        "replaced",
    ],
)
def test_contributor_hold(tmp_path, monkeypatch, fault):
    policy, patch, index, check = evidence(monkeypatch)
    def git(root, op, *args):
        if op == 'diff':
            return patch
        return policy if args[0].endswith(':CONTRIBUTING.md') else args[0].split(':', 1)[1].encode()
    monkeypatch.setattr(h, 'git', git)
    path = tmp_path / "media-key.patch"
    result = h.export(path, tmp_path, index, check)
    assert result["publication_authorized"] is False and result["status"] == "awaiting_contributor"
    with pytest.raises(FileExistsError):
        h.export(path, tmp_path, index, check)
    rows = {
        "i": dict(result=index, digest="a"),
        "v": dict(result=check, digest="b"),
        "key": dict(result=result, scope=dict(parents={"i": "a", "v": "b"})),
    }
    queue = dict(
        media_change=dict(index="i", verification="v"),
        media_handoff=dict(record="key", file=path.name, **result),
    )

    def audit():
        h.audit(tmp_path, queue, queue, lambda k, kind: rows[k])

    audit()
    if fault == "replaced":
        original = path.stat()
        path.rename(tmp_path / "first")
        path.write_bytes(patch)
        path.chmod(0o600)
        with pytest.raises(ValueError):
            h.verify_patch(path, patch, created=original)
    if fault == "policy":
        policy += b"!"
    if fault == "patch":
        patch += b"!"
    if fault == "approval":
        index["approval"] = "unexpected"
    if fault == "verification":
        check["verified"] = False
    if fault == "missing":
        del queue["media_handoff"]
    if fault == "changed":
        path.write_bytes(b"changed")
    if fault == "grant":
        queue["media_handoff"]["publication_authorized"] = True
    if fault == "symlink":
        path.symlink_to(path.rename(tmp_path / "other"))
    if fault == "hardlink":
        (tmp_path / "other").hardlink_to(path)
    if fault == "mode":
        path.chmod(0o640)
    if fault == "special":
        path.chmod(0o1600)
    if fault == "numeric":
        queue["media_handoff"]["publication_authorized"] = 0
    if fault == "record":
        rows["key"]["result"]["live_handover"] = 0
    if fault == "fifo":
        path.unlink()
        h.os.mkfifo(path)
    if fault == "replaced":
        real_open = h.os.open

        def swap(name, *args, **kwargs):
            fd = real_open(name, *args, **kwargs)
            if name == path:
                path.rename(tmp_path / "old")
                path.write_bytes(patch)
                path.chmod(0o600)
            return fd

        monkeypatch.setattr(h.os, "open", swap)
    with pytest.raises(ValueError):
        audit()
