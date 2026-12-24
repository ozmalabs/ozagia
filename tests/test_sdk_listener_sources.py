import shutil
import subprocess

import pytest

from ozagia.integrations.ozma import sdk_events as events


@pytest.mark.parametrize("fault", ["write", "replace", "delete"])
def test_listener_rejects_source_change_before_selection(tmp_path, monkeypatch, fault):
    path = tmp_path / "worker.py"
    path.write_text("a")
    monkeypatch.setattr(events, "_listener_sources", lambda: (path,))
    with events._stable_listener() as guard:
        guard()
        if fault == "write":
            path.write_text("b")
        elif fault == "delete":
            path.unlink()
        else:
            other = tmp_path / "next"
            other.write_text("a")
            other.replace(path)
        with pytest.raises(OSError):
            events.wake(tmp_path)
        assert not (tmp_path / ".ozagia/sdk-events").exists()
    assert events._listener_guard.get() is None


@pytest.mark.skipif(
    not all(shutil.which(c) for c in ("inotifywait", "setpriv")), reason="Linux monitor required"
)
def test_changed_listener_releases_checkout(tmp_path, monkeypatch):
    root = tmp_path / "sdk"
    root.mkdir()
    source = tmp_path / "worker.py"
    source.write_text("one")

    def commit(message):
        subprocess.check_call(
            [
                "git",
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                message,
            ],
            cwd=root,
        )

    subprocess.check_call(["git", "init", "-q", "--template="], cwd=root)
    commit("first")
    monkeypatch.setattr(events, "_listener_sources", lambda: (source,))
    calls = []

    def wake(folder):
        calls.append(folder)
        source.write_text("two")
        commit("next")
        return dict(status="passed")

    monkeypatch.setattr(events, "wake", wake)
    with pytest.raises(PermissionError, match="source changed"):
        events.watch(root)
    assert calls == [root]
    with events.owner(root) as claimed:
        assert claimed == root
