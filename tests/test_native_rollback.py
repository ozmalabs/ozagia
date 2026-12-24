"""Opt in: needs a warm uv cache, pre-workspace Git history and loopback sockets."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.getenv('OZAGIA_ROLLBACK_DRILL') != '1', reason='offline two-wheel drill')
def test_native_rollback(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, repo / 'scripts/native_rollback.py'], cwd=repo,
                            env={**os.environ, 'TMPDIR': str(tmp_path)}, check=True,
                            stdout=subprocess.PIPE, text=True, timeout=300)
    print(result.stdout)
    assert result.stdout.splitlines()[-3:] == [
        'clean cursor 6 decisions 1 writes True POST 201 held 3, driver calls 1',
        'upgrade cursor 7 decisions 2 writes True POST 201 held 3, driver calls 1',
        'rollback cursor 7 decisions 2 writes False POST 403 held 3, driver calls 1',
    ]
