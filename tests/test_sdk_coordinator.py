import subprocess
from types import SimpleNamespace

import pytest

from ozagia.integrations.ozma import sdk_coordinator as intake, sdk_events


def test_coordinator_ref(tmp_path, monkeypatch):
    source = tmp_path / "worker"
    dest = tmp_path / "coordinator"

    def git(root, *args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "commit.gpgSign=false",
                    *args,
                ],
                cwd=root,
            )
            .decode()
            .strip()
        )

    source.mkdir()
    git(source, "init", "-q")
    git(source, "commit", "--allow-empty", "-qm", "base")
    base = git(source, "rev-parse", "HEAD")
    git(tmp_path, "clone", "-q", "--no-hardlinks", str(source), str(dest))
    dest.chmod(0o700)
    git(dest, "remote", "remove", "origin")
    (source / "case").write_text("test")
    git(source, "add", "case")
    git(source, "commit", "-qm", "candidate")
    commit = git(source, "rev-parse", "HEAD")
    report = dict(status="reported", reviewer="local")
    prepared = dict(
        base=base,
        candidate=commit,
        tree=git(source, "rev-parse", "HEAD^{tree}"),
        review_checkout=dict(path=source),
        review_packet={},
        advisory=report,
    )
    monkeypatch.setattr(intake.sdk_review_packet, "packet", lambda _: {})
    monkeypatch.setattr(intake.sdk_review_packet, "advisory", lambda *_: dict(report, reused=True))

    def stage():
        return intake.transfer(prepared, dest, SimpleNamespace(reviewer_id="local"), lambda: None)

    with sdk_events.owner(dest), pytest.raises(ValueError):
        stage()
    (dest / "STOP").touch()
    with pytest.raises(PermissionError):
        stage()
    (dest / "STOP").unlink()
    result = stage()
    assert not result["published"] and not result["reused"] and stage()["reused"]
    assert (
        git(dest, "rev-parse", "HEAD") == base and git(dest, "rev-parse", result["ref"]) == commit
    )
    git(dest, "update-ref", result["ref"], base, commit)
    with pytest.raises(PermissionError):
        stage()
    assert git(dest, "rev-parse", result["ref"]) == base


def test_reconcile_coordinator_ref(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir(mode=0o700)
    (dest / ".git").mkdir()
    base = "a" * 40
    revision = "b" * 40
    commit = "c" * 40
    tree = "d" * 40
    ref = "refs/ozagia/review/" + base

    def git(root, command, *args):
        if command == "rev-parse":
            return (revision if args[0] == "HEAD" else tree).encode()
        if command == "for-each-ref":
            return (commit + " " + ref).encode()
        if command == "remote":
            return b""
        assert command == "rev-list"
        return (args[-1] + " " + base).encode()

    monkeypatch.setattr(intake, "git", git)
    monkeypatch.setattr(sdk_events, "git_inputs", lambda _: set())
    candidate = dict(commit=commit, assessment_digest="e" * 64)
    match = dict(
        private_candidate=candidate,
        revision=revision,
        base=base,
        integrated_tree=tree,
        candidate_tree_match=True,
        exact_single_file=True,
    )
    event = dict(status="passed", revision=revision, proposal=dict(readback=match))

    def read():
        return intake.reconcile(source, dest, event)["coordinator_readback"]

    assert read()["status"] == "matched" and read()["hosted_capture"] is None
    event["hosted_ci"] = dict(verified=True, revision=base, capture="f" * 64)
    assert read()["hosted_capture"] is None
    event["hosted_ci"]["revision"] = revision
    assert read()["hosted_capture"] == "f" * 64
    successor = tmp_path / "portfolio"
    staged = dict(status="staged", base=base, commit=commit, tree=tree, ref=ref)
    hosted = dict(event["hosted_ci"], private_commit=commit, tree=tree)
    tracked = dict(
        event,
        revision=base,
        prepared=dict(candidate=commit, coordinator=staged),
        tracking_comparison=dict(
            verified=True, integration=dict(match, status="matched", tree=tree), hosted=hosted
        ),
    )

    def tracked_git(root, command, *args):
        if command == "rev-parse" and args[0] == "HEAD":
            return base.encode()
        if command == "rev-list" and args[-1] == revision:
            assert root == successor
        return git(root, command, *args)

    monkeypatch.setattr(intake, "git", tracked_git)

    def compare():
        return intake.reconcile(
            source, dest, tracked, successor=successor, checkpoint=lambda: None
        )["coordinator_readback"]

    assert compare()["hosted_capture"] == "f" * 64
    tracked["tracking_comparison"]["hosted"] = {}
    assert compare()["status"] == "held"
    tracked["tracking_comparison"]["hosted"] = hosted
    for key, value in [("verified", False), ("revision", base), ("capture", None)]:
        original = hosted[key]
        hosted[key] = value
        assert compare()["status"] == "held"
        hosted[key] = original
    for obj, key in [
        (staged, "ref"),
        (staged, "tree"),
        (staged, "base"),
        (staged, "commit"),
        (hosted, "private_commit"),
        (hosted, "tree"),
    ]:
        old = obj[key]
        obj[key] = "changed"
        assert compare()["status"] == "held"
        obj[key] = old
    monkeypatch.setattr(intake, "git", git)
    candidate["commit"] = "0" * 40
    assert read()["status"] == "held"
