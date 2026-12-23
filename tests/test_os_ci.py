import pytest
from ozagia.integrations.ozma import os_ci as ci


@pytest.mark.parametrize(
    "fault", ["none", "paused", "moved", "local", "cancelled", "timeout", "invalid_run"]
)
def test_event_inventory(tmp_path, monkeypatch, fault):
    import subprocess
    from ozagia.integrations.ozma import sdk_events
    from ozagia.core import media_delivery

    root = tmp_path / "sdk"
    root.mkdir()
    osroot = tmp_path / "os"
    osroot.mkdir()
    calls = []
    event = dict(
        revision="a" * 40,
        status="passed",
        ozmaos=dict(status="held" if fault == "local" else "passed", revision="b" * 40),
    )

    def git(path, *args):
        if path == root:
            return b"a" * 40
        return b"c" * 40 if calls and fault == "moved" else b"b" * 40

    def read(cmd, **kwargs):
        assert (
            cmd[:6] == ["gh", "run", "view", "123", "-R", "github.com/ozmalabs/ozmaos"]
            and kwargs["timeout"] == 45
        )
        calls.append(cmd)
        if fault == "timeout":
            raise subprocess.TimeoutExpired(cmd, 45)
        return b"{}"

    monkeypatch.setattr(subprocess, "check_output", read)
    monkeypatch.setattr(media_delivery, "git", git)
    monkeypatch.setattr(sdk_events, "git_inputs", lambda path: {path / "PAUSE"})
    monkeypatch.setattr(ci, "inspect", lambda row, **kwargs: dict(verified=fault != "cancelled"))
    if fault == "paused":
        (osroot / "PAUSE").touch()
    result = sdk_events._os_inventory(
        root, event, osroot, ["main", "push", "-x" if fault == "invalid_run" else "123", "1"]
    )
    assert result["os_ci"]["verified"] == (fault == "none") and result["status"] == "passed"
    assert bool(calls) == (fault not in ("paused", "local", "invalid_run"))


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "duplicate",
        "partial",
        "expired",
        "wrong_run",
        "wrong_rev",
        "diagnostic",
        "missing",
        "size",
    ],
)
def test_matrix_inventory(fault):
    from ozagia.integrations.ozma import os_matrix as m

    rows = [
        dict(
            name=m.PREFIX + c,
            id=i,
            size_in_bytes=1,
            digest="sha256:" + "1" * 64,
            expired=False,
            workflow_run=dict(id=1, head_sha="rev"),
        )
        for i, c in enumerate(ci.CASES, 1)
    ]
    if fault == "duplicate":
        rows.append(rows[0])
    if fault == "expired":
        rows[0]["expired"] = True
    if fault == "wrong_run":
        rows[0]["workflow_run"]["id"] = 2
    if fault == "wrong_rev":
        rows[0]["workflow_run"]["head_sha"] = "other"
    if fault == "missing":
        rows.pop()
    if fault == "diagnostic":
        rows.append(dict(name="ozmaos-incomplete-status-read-mapping-ready-1"))
    if fault == "size":
        rows[0]["size_in_bytes"] = 1_000_000_000
    data = dict(artifacts=rows, total_count=len(rows) + int(fault == "partial"))
    if fault in ("none", "diagnostic"):
        assert len(m.inventory(data, 1, "rev")) == 9
    else:
        with pytest.raises(ValueError):
            m.inventory(data, 1, "rev")


@pytest.mark.parametrize(
    "fault", ["none", "digest", "size", "parent", "absolute", "alias", "symlink"]
)
def test_matrix_extract(tmp_path, fault):
    import io
    import zipfile
    import stat
    import hashlib
    from ozagia.integrations.ozma import os_matrix as m

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        name = {"parent": "../outside", "absolute": "/outside"}.get(fault, "report")
        entry = zipfile.ZipInfo(name)
        if fault == "symlink":
            entry.external_attr = stat.S_IFLNK << 16
        z.writestr(entry, b"content")
        if fault == "alias":
            z.writestr("./report", b"other")
    raw = out.getvalue()
    checksum = "sha256:" + hashlib.sha256(raw).hexdigest()
    folder = tmp_path / "case"
    if fault == "none":
        m.extract(raw, folder, len(raw), checksum)
        assert (folder / "report").read_bytes() == b"content"
    else:
        with pytest.raises(ValueError):
            m.extract(
                raw,
                folder,
                len(raw) + int(fault == "size"),
                "wrong" if fault == "digest" else checksum,
            )
        assert not folder.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "cancelled",
        "missing",
        "duplicate",
        "wrong_attempt",
        "wrong_revision",
        "skipped",
        "diagnostics",
        "aggregate",
        "failed",
    ],
)
def test_rust_core_inventory(fault):
    revision = "a" * 40
    url = "https://github.com/ozmalabs/ozmaos/actions/runs/123"
    jobs = []
    for i, (name, count) in enumerate(ci.COUNTS.items(), 1):
        case = name.startswith("Signed app StatusRead (")
        skips = {12} if case else ci.SKIPS.get(name, set())
        steps = [
            dict(
                number=n,
                name="step",
                status="completed",
                conclusion="skipped" if n in skips else "success",
            )
            for n in range(1, count + 1)
        ]
        if case:
            steps[9]["name"] = "Run isolated signed app StatusRead case"
            steps[10]["name"] = "Upload isolated StatusRead case evidence"
            steps[11]["name"] = "Retain incomplete StatusRead case diagnostics"
        if name == ci.MATRIX:
            steps[3]["name"] = "Require every strict StatusRead case report exactly once"
        jobs.append(
            dict(
                name=name,
                status="completed",
                conclusion="success",
                databaseId=i,
                url=f"{url}/job/{i}",
                steps=steps,
            )
        )
    row = dict(
        headSha=revision,
        headBranch="main",
        event="push",
        databaseId=123,
        url=url + "/attempts/1",
        attempt=1,
        name="Rust Core",
        workflowDatabaseId=446026362,
        jobs=jobs,
        status="completed",
        conclusion="success",
    )
    if fault == "cancelled":
        jobs[5].update(conclusion="cancelled", steps=[])
    if fault == "missing":
        jobs.pop()
    if fault == "duplicate":
        jobs[-1] = jobs[-2]
    if fault == "wrong_attempt":
        row["url"] = url + "/attempts/2"
    if fault == "wrong_revision":
        row["headSha"] = "b" * 40
    if fault == "skipped":
        jobs[-1]["steps"][10]["conclusion"] = "skipped"
    if fault == "diagnostics":
        jobs[-1]["steps"][11]["name"] = "different"
    if fault == "aggregate":
        jobs[7]["steps"][3]["name"] = "different"
    if fault == "failed":
        row["conclusion"] = "failure"

    def check():
        return ci.inspect(
            row, revision=revision, branch="main", event="push", number=123, attempt=1
        )

    if fault in ("none", "cancelled", "failed"):
        result = check()
        assert result["verified"] == (fault == "none")
        if fault == "none":
            assert (result["jobs"], result["successful_steps"], result["expected_skips"]) == (
                17,
                280,
                36,
            )
        if fault == "cancelled":
            assert result["held_jobs"][0]["name"] == ci.MAC
    else:
        with pytest.raises(ValueError):
            check()
