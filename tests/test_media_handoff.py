from hashlib import sha256

import pytest

from ozagia.core import media_handoff as h


@pytest.mark.parametrize(
    "fault",
    ["policy", "patch", "approval", "verification", "missing", "changed", "grant", "symlink"],
)
def test_contributor_hold(tmp_path, monkeypatch, fault):
    policy = b"All contributions must include a DCO sign-off"
    patch = b"review only"
    monkeypatch.setattr(h, "POLICY", sha256(policy).hexdigest())
    monkeypatch.setattr(h, "git", lambda root, op, *args: policy if op == "show" else patch)
    index = dict(base=h.BASE, tree=h.REVIEW_TREE, patch=sha256(patch).hexdigest(), **h.LIMITS)
    check = dict(index, verified=True)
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
    with pytest.raises(ValueError):
        audit()
