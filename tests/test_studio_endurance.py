import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.version_info < (3, 11), reason='qualification uses asyncio.TaskGroup')
def test_disposable_endurance_observations(tmp_path):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'qualify_studio_fleet.py'
    env = dict(os.environ, TMPDIR=str(tmp_path))
    env.pop('OZAGIA_STATE_DIR', None)
    run = subprocess.run([sys.executable, str(script), '--workers', '8', '--seconds', '1'],
                         capture_output=True, text=True, env=env, check=True, timeout=30)
    result = json.loads(run.stdout)
    assert result['synthetic'] and result['projects'] == 8
    assert result['elapsed_seconds'] >= 1
    assert result['active']['running'] == 8 and result['finished']['running'] == 0
    assert result['rounds'] == len(result['samples']) > 0
    assert all(s['running'] == 8 and s['event_projection_seconds'] >= 0 for s in result['samples'])
    assert 'fixture-worker-' not in run.stdout
    assert not list(tmp_path.glob('ozagia-qualification-*'))
