from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

from scripts import native_local_read as probe


@pytest.fixture
def tmp_path():
    # TMPDIR may be group-writable. Exercise the file checks under a trusted
    # ancestor so negative tests cannot succeed merely because of TMPDIR.
    with TemporaryDirectory(prefix='.ozagia-probe-test-', dir=Path.home().resolve()) as folder:
        yield Path(folder)


FAKE = '''
import os, sys
from scripts import native_local_read as p

mode = sys.argv.pop(1)
if mode == 'scope':
    p.PROMPT += ' changed'

def request(path, body=None):
    if path == '/api/tags':
        digest = 'b' if mode == 'model' else 'a'
        return dict(models=[dict(name=p.MODEL, digest=digest * 64)])
    assert path == '/api/generate'
    print('GENERATE', flush=True)
    if mode == 'during':
        os._exit(71)
    return dict(model=p.MODEL, done=mode != 'lost', done_reason='stop', response='Atlas',
                prompt_eval_count=20, eval_count=3)

p.request = request
if mode == 'after':
    p.LocalAssignmentOwner.reconcile = lambda *args, **kwargs: os._exit(72)
sys.exit(p.main())
'''


def run(root, mode='ok', commands='1\n2\nq\n'):
    return subprocess.run([sys.executable, '-c', FAKE, mode, '--live', '--state-dir', str(root)],
                          env=dict(os.environ, OZAGIA_EVAL_LIVE='1'), cwd=Path(probe.__file__).parents[1],
                          input=commands, text=True, capture_output=True, timeout=30)


@pytest.mark.parametrize('mode,code,settled', [('ok', 0, True), ('during', 71, False),
                                               ('after', 72, True), ('lost', 1, False)])
def test_restart(tmp_path, mode, code, settled):
    root = tmp_path / 'evaluation'
    first = run(root, mode)
    assert first.returncode == code, first.stderr
    assert first.stdout.count('GENERATE') == 1
    assert root.stat().st_mode & 0o777 == 0o700
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in root.iterdir())
    again = run(root)
    assert again.returncode == (0 if settled else 1), again.stderr
    assert 'GENERATE' not in again.stdout and 'Run one local question' not in again.stdout
    assert ('settled 23' if settled else 'Unknown · no retry') in again.stdout
    with closing(sqlite3.connect(root / 'probe.db')) as db:
        assert db.execute('SELECT amount FROM budget_reservations').fetchall() == [('23' if settled else '256',)]


def test_scope_and_lock(tmp_path):
    root = tmp_path / 'evaluation'
    assert run(root, commands='q\n').returncode == 1
    with probe.private_directory(root):
        blocked = run(root)
        assert blocked.returncode == 2 and 'busy' in blocked.stderr
    for mode in ('model', 'scope'):
        blocked = run(root, mode)
        assert blocked.returncode == 2 and 'GENERATE' not in blocked.stdout
    assert run(root).returncode == 0
    assert run(root, 'model').returncode == 2


@pytest.mark.parametrize('change', ['link', 'hardlink', 'directory', 'permissions', 'missing', 'journal'])
def test_private_files(tmp_path, change):
    root = tmp_path / 'evaluation'
    root.mkdir(mode=0o700)
    db = root / 'probe.db'
    db.touch(mode=0o600)
    (root / 'scope').touch(mode=0o600)
    if change == 'link':
        db.unlink()
        db.symlink_to(tmp_path / 'outside')
    elif change == 'hardlink':
        (tmp_path / 'copy').hardlink_to(db)
    elif change == 'directory':
        root.chmod(0o755)
    elif change == 'permissions':
        db.chmod(0o640)
    elif change == 'missing':
        db.unlink()
    else:
        (root / 'probe.db-journal').symlink_to(tmp_path / 'outside')
    with pytest.raises(ValueError), probe.private_directory(root):
        pytest.fail('unsafe directory accepted')


def test_unsafe_parents(tmp_path):
    link = tmp_path / 'link'
    link.symlink_to(tmp_path)
    public = tmp_path / 'public'
    public.mkdir()
    public.chmod(0o777)
    for root in (Path('relative'), link, link / 'evaluation', public / 'evaluation', tmp_path / '..' / 'other'):
        with pytest.raises((ValueError, OSError)), probe.private_directory(root):
            pytest.fail('unsafe path accepted')


def test_changed_evidence_never_settles(tmp_path):
    root = tmp_path / 'evaluation'
    assert run(root, 'after').returncode == 72
    with closing(sqlite3.connect(root / 'probe.db')) as db, db:
        db.execute('UPDATE usage SET output = 9')
    again = run(root)
    assert again.returncode == 2 and 'GENERATE' not in again.stdout
    with closing(sqlite3.connect(root / 'probe.db')) as db:
        assert db.execute('SELECT amount FROM budget_reservations').fetchall() == [('256',)]
