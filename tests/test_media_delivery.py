import pytest

from ozagia.core import media_delivery as m


def run(ids):
    return dict(collected=ids, passed=ids, failed=[], code=0)


@pytest.mark.parametrize(
    "fault", ["dropped", "duplicate", "failed", "wrong_suite", "skipped", "exit",
              "renamed_added", "renamed_baseline", "boolean_exit"]
)
def test_combined_inventory(fault, monkeypatch):
    ids = [str(i) for i in range(139)]
    extra = [
        f"{path}::{i}"
        for path, n in zip(m.TARGETS.values(), (2, 1, 2, 1, 3), strict=True)
        for i in range(n)
    ]
    before = run(ids)
    after = run(ids + extra)
    monkeypatch.setattr(m, 'BASELINE_IDS', m.digest(sorted(ids)))
    monkeypatch.setattr(m, 'ADDED_IDS', m.digest(sorted(extra)))
    assert m.compare(before, after)["passed"] == 148
    if fault == "dropped":
        after["passed"][0] = "different"
    if fault == "duplicate":
        after["passed"][-1] = extra[-2]
    if fault == "failed":
        after["failed"] = ["a"]
    if fault == "wrong_suite":
        after["passed"][-1] = "other::case"
    if fault == "skipped":
        after["collected"] = after["passed"] + ["x"]
    if fault == "exit":
        after["code"] = 1
    if fault == 'renamed_added':
        after['passed'][-1] += '_other'
    if fault == 'renamed_baseline':
        before['passed'][0] = after['passed'][0] = 'replacement'
    if fault == 'boolean_exit':
        before['code'] = False
    with pytest.raises(ValueError):
        m.compare(before, after)


def test_combined_drain_identity(monkeypatch):
    index = dict(tree=m.REVIEW_TREE, patch='p')
    added = [f'test.py::case{i}' for i in range(9)]
    monkeypatch.setattr(m, 'ADDED_IDS', m.digest(added))
    result = dict(verified=True, baseline=139, passed=148, added=added, **index, **m.LIMITS)
    m.check_combined(result, index)
    for change in (dict(added=added[:-1]+['test.py::other']), dict(added=added[::-1]),
                   dict(added=added+[added[0]]), dict(verified=1), dict(dispatch_authorized=0),
                   dict(patch='changed'), dict(approval=True)):
        with pytest.raises(ValueError):
            m.check_combined(dict(result, **change), index)


def test_private_review_index(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    m.git(source, "init", "-q", "--template=")
    files = {name: b"old = True\n" for name in m.TARGETS.values()}
    for name, data in files.items():
        path = source / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
    m.git(source, "add", "tests")
    m.git(
        source,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    monkeypatch.setattr(m, "BASE", m.git(source, "rev-parse", "HEAD").decode().strip())
    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    edits = dict.fromkeys(files, "old = False\n")
    root = tmp_path / "review"
    record = m.stage(root, source, files, edits)
    assert record["approval"] is None and not record["integrated"]
    assert not m.git(source, "status", "--porcelain")
    with pytest.raises(FileExistsError):
        m.stage(root, source, files, edits)
    path = root / next(iter(files))
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        m.inspect_index(root, files, edits, record["tree"])
    m.git(root, "add", "tests")
    with pytest.raises(ValueError):
        m.inspect_index(root, files, edits, record["tree"])


def test_no_implicit_scope_or_approval(tmp_path):
    with pytest.raises(ValueError):
        m.stage(tmp_path / "review", None, {}, dict(other="x"))
    with pytest.raises(ValueError):
        m.audit(tmp_path, dict(snapshot_digest=m.SNAPSHOT), {}, {}, None)
    with pytest.raises(ValueError):
        m.audit(tmp_path, dict(snapshot_digest="other"), {}, dict(media_change={}), None)
    with pytest.raises(ValueError):
        m.prepare(
            dict(id=m.PROJECT, revision=m.PINS[m.PROJECT][1]),
            dict(verified=True, approval="unexpected"),
            {},
        )


def test_receipt_refresh_does_not_reuse_old_proposal(monkeypatch):
    from ozagia.core import connected_fixture

    assert m.REVIEWED_SNAPSHOTS <= connected_fixture.BINDINGS.keys()
    assert connected_fixture.SNAP not in m.REVIEWED_SNAPSHOTS
    other = "a" * 64
    member = dict(id=m.PROJECT, revision=m.PINS[m.PROJECT][1], root=".")
    task = next(iter(m.TARGETS))
    link = dict(proposal="p", verification="v", revision=member["revision"])
    proof = dict(verified=True, approval=None, acceptance=None, dispatch_authorized=False,
                 links={task: link})
    with pytest.raises(ValueError, match="unbound media"):
        m.prepare(member, proof, {}, snapshot=other)
    monkeypatch.setattr(m, "REVIEWED_SNAPSHOTS", m.REVIEWED_SNAPSHOTS | {other})
    old = dict(task=task, snapshot=m.SNAPSHOT, revision=member["revision"])
    with pytest.raises(ValueError, match="unbound media"):
        m.prepare(member, proof, {"p": old, "v": {}}, snapshot=other)
