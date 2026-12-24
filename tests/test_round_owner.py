import fcntl
import os
import select
import subprocess
import sys
from unittest.mock import Mock

import pytest

from ozagia.core.round_owner import RoundOwner, check_lock
from ozagia.core.work_generation import Worklist

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux flock and procfs")


@pytest.mark.parametrize("when", [0, 1, 2])
def test_fenced_before_allocation_reservation_or_callback(tmp_path, when):
    check = Mock(side_effect=[None] * when + [RuntimeError("lost watcher")])
    allocate = Mock(
        side_effect=lambda items, done: dict(
            selected=[items[0]["id"]], dispatch_authorized=False, next_ms=None, deferred={}
        )
    )
    work = Worklist(tmp_path, "a" * 64, allocate, check_owner=check)
    callback = Mock()
    key = work.add("ozagia", "unit", {}, callback)
    if when < 2:
        with pytest.raises(RuntimeError, match="lost watcher"):
            work.execute()
        assert not (work.folder / (key + ".json")).exists()
    else:
        assert work.execute() and work.records[key]["status"] == "blocked"
        assert key not in work.results
    assert allocate.call_count == int(when > 0)
    callback.assert_not_called()


def test_refuse_unlocked_shared_wrong_description_and_replacement(tmp_path):
    path = tmp_path / "event.lock"
    with path.open("a") as f, path.open("a") as other:
        for mode in (fcntl.LOCK_UN, fcntl.LOCK_SH):
            fcntl.flock(f, mode)
            with pytest.raises(RuntimeError):
                check_lock(path, f.fileno())
        fcntl.flock(f, fcntl.LOCK_EX)
        check_lock(path, f.fileno(), pid=os.getpid())
        with pytest.raises(RuntimeError):
            check_lock(path, other.fileno())
        with pytest.raises(RuntimeError):
            RoundOwner(tmp_path, f.fileno(), os.getpid())
        guard = RoundOwner(tmp_path, f.fileno(), os.getppid())
        path.rename(tmp_path / "old")
        path.symlink_to(tmp_path / "old")
        with pytest.raises(RuntimeError):
            guard.check()
        path.unlink()
        path.touch()
        with pytest.raises(RuntimeError):
            guard.check()


def test_watcher_death_fences_round_until_exit(tmp_path):
    # A separate watcher starts a round and dies abruptly. The test process
    # controls the round through pipes, without sleeps or timing assumptions.
    child = """
import os,sys
from pathlib import Path
from ozagia.core.round_owner import RoundOwner
fd,pid=map(int,sys.argv[1:])
guard=RoundOwner(Path.cwd(),fd,pid)
assert not os.get_inheritable(fd)
print('ready',flush=True)
assert sys.stdin.readline()=='check\\n'
try: guard.check()
except RuntimeError as e: print(str(e),flush=True)
else: raise AssertionError('orphan admitted')
assert sys.stdin.readline()=='exit\\n'
os.close(fd)
print('released',flush=True)
"""
    parent = """
import fcntl,os,sys,subprocess,signal
lock=open('event.lock','a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
subprocess.Popen([sys.executable,'-IB','-c',sys.argv[1],str(lock.fileno()),str(os.getpid())],pass_fds=(lock.fileno(),))
signal.pause()
"""
    with subprocess.Popen(
        [sys.executable, "-IB", "-c", parent, child],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as watcher:

        def read():
            assert select.select([watcher.stdout], [], [], 10)[0]
            return watcher.stdout.readline().strip()

        try:
            assert read() == "ready"
            watcher.kill()
            watcher.wait(timeout=5)
            with (tmp_path / "event.lock").open("a") as rival:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(rival, fcntl.LOCK_EX | fcntl.LOCK_NB)
                watcher.stdin.write("check\n")
                watcher.stdin.flush()
                assert read() == "round lost its watcher"
                watcher.stdin.write("exit\n")
                watcher.stdin.flush()
                assert read() == "released"
                fcntl.flock(rival, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            if watcher.poll() is None:
                watcher.kill()


@pytest.mark.parametrize('code', [0, 75, True])
def test_audit_failure_skips_success_and_capacity(code):
    from ozagia.core.round_owner import audit_failure
    with pytest.raises(ValueError):
        audit_failure(subprocess.CompletedProcess([],code))


@pytest.mark.parametrize('message,category', [(b'', 'no stderr'), (b'private text', 'unclassified'),
    (b'ValueError: portfolio changed during audit', 'source changed'),
    (b'ValueError: round ledger snapshot mismatch', 'ledger mismatch')])
def test_audit_failure_keeps_only_fixed_diagnostics(message,category):
    from ozagia.core.round_owner import audit_failure
    import hashlib
    import json
    stderr = b'  File "/private/dir/offline_round_audit.py", line 70, in audit\n'+message if message else b''
    row = audit_failure(subprocess.CompletedProcess([],1,stdout=b'private output',stderr=stderr))
    assert row['exit_code']==1 and row['category']==category
    assert row['audit_line']==(70 if message else None)
    assert row['stderr_sha256']==hashlib.sha256(stderr).hexdigest()
    assert 'private' not in json.dumps(row)
