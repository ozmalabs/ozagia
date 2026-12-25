"""Exercise cleanup of a private checkout process when the cycle deadline expires."""
import os
import subprocess
import sys

import pytest

from ozagia.integrations.ozma import delivery_cycle


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux process group handling')
def test_cycle_timeout_reaps_child_without_a_second_launch(monkeypatch):
    children = []
    original = subprocess.Popen.communicate

    def expire(proc, *args, **kwargs):
        children.append(proc)
        assert kwargs['timeout'] == 9300
        assert os.getpgid(proc.pid) == proc.pid
        return original(proc, timeout=0)

    monkeypatch.setattr(subprocess.Popen, 'communicate', expire)
    with pytest.raises(subprocess.TimeoutExpired):
        delivery_cycle.execute([sys.executable, '-IB', '-c', 'import signal; signal.pause()'], False)
    child, = children
    assert child.returncode is not None and child.returncode < 0
    with pytest.raises(ChildProcessError):
        os.waitpid(child.pid, os.WNOHANG)
