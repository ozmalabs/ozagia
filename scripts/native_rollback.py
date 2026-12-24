"""Offline pre-workspace wheel → working tree → pre-workspace wheel rehearsal."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

REPO = Path(__file__).resolve().parents[1]
BASELINE = 'addab0ec95635c08068ab6a13d0a12e8bb677101'


def rehearse(tmp):
    # Only the fake identity service lives across package changes. All Ozagia
    # state and HTTP requests are exercised by fresh installed interpreters.
    sys.path.insert(0, str(REPO / 'tests'))
    from test_console_oidc import FakeIdp

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=REPO).decode().strip()

    head = git('rev-parse', '--verify', BASELINE + '^{commit}')
    print('baseline', head, flush=True)
    old = tmp / 'archive'
    git('archive', '--output', tmp / 'head.tar', head, '--', 'src', 'pyproject.toml',
        'README.md', 'LICENSE', '.gitignore')
    with tarfile.open(tmp / 'head.tar') as archive:
        archive.extractall(old, filter='data')
    cache = subprocess.check_output(['uv', 'cache', 'dir'], text=True).strip()
    env = dict(PATH=os.environ['PATH'], HOME=str(tmp), TMPDIR=str(tmp), UV_CACHE_DIR=cache,
               UV_OFFLINE='1', UV_NO_CONFIG='1', UV_PYTHON_DOWNLOADS='never')

    def run(*args):
        subprocess.run(args, cwd=tmp, env=env, check=True, timeout=180)

    def build(source, dest):
        run('uv', 'build', '--wheel', '--offline', '--out-dir', dest, source)
        wheel, = dest.glob('*.whl')
        print(dest.name, wheel.name, sha256(wheel.read_bytes()).hexdigest(), flush=True)
        return wheel

    baseline = build(old, tmp / 'old')
    candidate = build(REPO, tmp / 'candidate')
    python = tmp / 'env/bin/python'
    run('uv', 'venv', '--offline', '--python', sys.executable, tmp / 'env')
    shutil.copy(REPO / 'tests/test_console_oidc.py', tmp)
    shutil.copy(REPO / 'tests/webauthn_authenticator.py', tmp)
    shutil.copy(REPO / 'scripts/native_rollback_probe.py', tmp)

    class Claims:
        def pop(self, code, default):
            path = tmp / 'claims.json'
            if code != 'code-1' or not path.exists():
                return default
            claims = json.loads(path.read_text())
            path.unlink()
            return claims

    with closing(FakeIdp()) as provider:
        provider.codes = Claims()
        for stage, wheel in [('clean', baseline), ('upgrade', candidate), ('rollback', baseline)]:
            # Same version: force artifact replacement both ways.
            run('uv', 'pip', 'install', '--offline', '--python', python,
                '--reinstall-package', 'ozagia', wheel, 'pytest')
            run('uv', 'pip', 'check', '--python', python)
            run(python, '-I', 'native_rollback_probe.py', stage, provider.issuer)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='ozagia-rollback-') as directory:
        rehearse(Path(directory))
