import fcntl
import os
import subprocess
import pytest
from ozagia.integrations.ozma.sdk_events import _capacity


@pytest.mark.parametrize("mode", ["free", "wait", "cancel", "replace", "error"])
def test_capacity_covers_only_the_assessment(tmp_path, mode, monkeypatch):
    path = tmp_path / "heavy.lock"
    path.touch()
    binding = path, path.stat()
    read, write = os.pipe()
    with (
        os.fdopen(read, "rb") as stream,
        os.fdopen(write, "wb") as events,
        path.open("rb") as other,
    ):
        if mode == "replace":
            path.unlink()
            path.touch()
            with pytest.raises(PermissionError), _capacity(binding, stream):
                pytest.fail("replaced lock")
            return
        if mode in ("wait", "cancel"):
            fcntl.flock(other, fcntl.LOCK_EX)
            launch = subprocess.Popen

            def start(*args, **kwargs):
                proc = launch(*args, **kwargs)
                if mode == "wait":
                    fcntl.flock(other, fcntl.LOCK_UN)
                else:
                    events.write(b"STOP")
                    events.flush()
                return proc

            monkeypatch.setattr(subprocess, "Popen", start)
        try:
            with _capacity(binding, stream) as acquired:
                if mode == "cancel":
                    assert not acquired and stream.read(4) == b"STOP"
                    return
                assert acquired
                with pytest.raises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if mode == "error":
                    raise ValueError("assessment error")
        except ValueError:
            assert mode == "error"
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
