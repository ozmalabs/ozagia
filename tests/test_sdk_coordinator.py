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
