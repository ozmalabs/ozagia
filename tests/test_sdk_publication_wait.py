import fcntl
import os
import select

import pytest

from ozagia.integrations.ozma import sdk_events as events
from ozagia.core.bootstrap_review import PAIR


@pytest.mark.parametrize(
    "fault", ["none", "timeout", "STOP", "PAUSE", "changed", "busy", "already"]
)
def test_publication_event(tmp_path, monkeypatch, fault):
    lock = tmp_path / "capacity"
    lock.touch()
    hosted = tmp_path, tmp_path / "review", "pin"
    pair = tmp_path / PAIR
    controls = {tmp_path / name for name in ("STOP", "PAUSE")}
    r, w = os.pipe()
    calls = []
    if fault in ("already", "busy"):
        pair.touch()
    with (
        os.fdopen(r, "rb", buffering=0) as stream,
        os.fdopen(w, "wb", buffering=0) as out,
        lock.open("rb") as other,
    ):
        if fault == "busy":
            fcntl.flock(other, fcntl.LOCK_EX)
        else:

            def wake(*args):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(other, fcntl.LOCK_UN)
                if fault == "timeout":
                    return [], [], []
                pair.touch(exist_ok=False)
                if fault in ("STOP", "PAUSE"):
                    (tmp_path / fault).touch()
                out.write(b"publication\0")
                return [stream], [], []

            monkeypatch.setattr(select, "select", wake)

        def verify():
            if fault == "changed" and pair.exists():
                raise PermissionError()

        def retry():
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            calls.append("retry")
            return True

        def run():
            return events._await_publication(
                hosted, stream, (lock, lock.stat()), controls, verify, retry, timeout=0.2
            )

        if fault == "changed":
            with pytest.raises(PermissionError):
                run()
        else:
            assert run() is (True if fault in ("none", "already") else None)
        assert calls == (["retry"] if fault in ("none", "already") else [])


@pytest.mark.parametrize("mode", ["return", "missing", "wrong_plan", "changed_plan"])
def test_once_retries_only_hosted(tmp_path, monkeypatch, capsys, mode):
    import json
    import subprocess
    import sys
    from ozagia.core import sdk_tracking_ci

    root = tmp_path / "sdk"
    state = tmp_path / "rounds"
    state.mkdir()
    plan = tmp_path / "plan"
    plan.write_text("{}")
    subprocess.run(["git", "init", "-q", "--template=", str(root)], check=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args]).decode().strip()

    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "test",
        "--allow-empty",
    )
    rev = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", rev)
    git("remote", "add", "origin", "https://github.com/ozmalabs/ozma-sdk.git")
    calls = []

    def wake(path):
        calls.append("local")
        return dict(status="passed", revision=rev)

    def discover(tip, guard):
        guard()
        calls.append("discovery")
        return dict(status="review_required", runs={"example": 1})

    def hosted(*args, **options):
        calls.append("hosted")
        return dict(verified=True, revision=rev, runs=[1])

    def wait(coords, stream, binding, paths, verify, retry):
        calls.append("wait")
        if mode == "missing":
            return None
        if mode == "changed_plan":
            plan.write_text("changed")
        (state / PAIR).touch()
        verify()
        return retry()

    def reviewed(*args):
        if mode == "wrong_plan":
            raise ValueError("invalid pin")

    # This test drives publication explicitly. Supply only the monitor's
    # readiness handshake on hosts without the inotify-tools package.
    launch = subprocess.Popen

    def start(cmd, *args, **kwargs):
        if cmd[:5] == ['setpriv', '--pdeathsig', 'TERM', '--', 'inotifywait']:
            cmd = [sys.executable, '-IB', '-c', 'import sys; print("Watches established.", file=sys.stderr)']
        return launch(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'Popen', start)
    monkeypatch.setattr(events, "wake", wake)
    monkeypatch.setattr(events, "_await_publication", wait)
    monkeypatch.setattr(sdk_tracking_ci, "discover_revision", discover)
    monkeypatch.setattr(sdk_tracking_ci, "hosted", hosted)
    monkeypatch.setattr(sdk_tracking_ci, "reviewed_input", reviewed)

    def run():
        return events.watch(
            root, discover=True, hosted=(state, plan, "pin"), once=True, wait_publication=True,
            handoff_report=True,
        )

    if mode == "changed_plan":
        with pytest.raises(PermissionError):
            run()
        partial=json.loads(capsys.readouterr().out)
        assert partial['publication_interrupted']=='PermissionError'
        assert partial['hosted_ci']['verified'] is False
    else:
        assert run() == (0 if mode == "return" else 2)
        report = json.loads(capsys.readouterr().out)
        assert report["hosted_ci"]["verified"] == (mode == "return")
    assert calls.count("local") == 1 and calls.count("wait") == int(mode != "wrong_plan")
    assert calls.count("hosted") == int(mode == "return")
