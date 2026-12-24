import json
import shutil
import subprocess
import pytest
from ozagia.integrations.ozma import supervised_ref as ref


@pytest.mark.skipif(
    not all(shutil.which(cmd) for cmd in ("setpriv", "inotifywait")),
    reason="Linux event tools required",
)
@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "wrong_base",
        "tree",
        "pause",
        "changed",
        "busy",
        "wait",
        "wait_stop",
        "wait_pause",
        "remote",
        "follow",
        "packed",
        "packed_follow",
        "held",
        "early",
        "pause_after",
        "tests",
        "tests_held",
        "moved_during_tests",
    ],
)
def test_ref_rechecks_local_and_hosted(tmp_path, monkeypatch, fault):
    root = tmp_path / "observer"
    root.mkdir()
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return (
            subprocess.check_output(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                cwd=root,
                input=b"",
            )
            .decode()
            .strip()
        )

    git("init", "-q")
    git("remote", "add", "origin", "https://github.com/ozmalabs/ozagia.git")
    tree = git("mktree")
    base = git("commit-tree", tree, "-m", "base")
    head = git("commit-tree", tree, "-p", base, "-m", "reviewed")
    if fault == "tree":
        (root / "file").write_text("extra")
        git("add", "file")
        tree = git("write-tree")
    merge = git("commit-tree", tree, "-p", base, "-p", head, "-m", "integration")
    follow = fault in ("follow", "held", "early", "pause_after", "packed_follow")
    git("update-ref", ref.REF, base if follow else merge)
    if fault.startswith('packed'):
        git('pack-refs', '--all')
        folder = (root / '.git' / ref.REF).parent
        while folder.name != 'refs':
            if folder.exists():
                folder.rmdir()
            folder = folder.parent
        assert not (folder / 'remotes').exists()
    plan = dict(
        base_branch="dev/supervised-execution",
        base_revision=head if fault == "wrong_base" else base,
        revision=head,
    )
    path = tmp_path / "plan"
    path.write_text(json.dumps(plan))
    lock = tmp_path / "lock"
    lock.touch()

    def hosted(*a, checkpoint, **kw):
        if kw.get("save"):
            if fault == "early":
                git("update-ref", ref.REF, merge)
            checkpoint()
            return dict(
                ready_for_review=fault != "held",
                run_file="saved-run",
                jobs_file="saved-jobs",
                capture_digest="digest",
            )
        if follow:
            assert kw["merged"] == (tmp_path / "saved-run", tmp_path / "saved-jobs", "digest")
        if fault == "changed":
            git("update-ref", ref.REF, base)
        checkpoint()
        return dict(merge=base if fault == "remote" else merge, tree=tree)

    monkeypatch.setattr(ref, "hosted", hosted)
    from ozagia.integrations.ozma import merge_tests

    def verify(repo, reviewed, merged, path, pin, checkpoint):
        assert repo == root and reviewed == plan and merged["merge"] == merge
        assert (path, pin) == ("report", "pin")
        checkpoint()
        if fault == "tests_held":
            raise PermissionError()
        if fault == "moved_during_tests":
            git("update-ref", ref.REF, base)
        return dict(status="matched")

    monkeypatch.setattr(merge_tests, "verify", verify)
    if fault == "pause":
        (root / "PAUSE").touch()
    with lock.open("rb") as busy:
        if fault.startswith("wait"):
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX)
            start = subprocess.Popen

            def launch(*args, **kwargs):
                proc = start(*args, **kwargs)
                if "/usr/bin/flock" in args[0]:
                    if fault == "wait":
                        ref.fcntl.flock(busy, ref.fcntl.LOCK_UN)
                    else:
                        (tmp_path / fault.split("_")[1].upper()).touch()
                return proc

            monkeypatch.setattr(subprocess, "Popen", launch)
        if fault == "busy":
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX)

        def captured(row):
            assert row["ready_for_review"]
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX | ref.fcntl.LOCK_NB)
            ref.fcntl.flock(busy, ref.fcntl.LOCK_UN)
            if fault == "pause_after":
                (root / "PAUSE").touch()
            git("update-ref", ref.REF, merge)

        def check():
            return ref.observe(
                root,
                path,
                ref.digest(plan),
                None if follow else ("run", "jobs", "pin"),
                lock,
                tmp_path,
                on_capture=captured,
                wait_capacity=fault.startswith("wait") or fault == "follow",
                tests=("report", "pin") if "tests" in fault else None,
            )

        if fault == "held":
            assert not check()["ready_for_review"]
        elif fault in ("tests", "tests_held"):
            result = check()
            assert result["merge"] == merge and result["local_tests"]["status"] == (
                "held" if fault == "tests_held" else "matched"
            )
        elif fault in ("none", "follow", "wait", "packed", "packed_follow"):
            assert check()["merge"] == merge
        else:
            with pytest.raises((PermissionError, BlockingIOError)):
                check()
