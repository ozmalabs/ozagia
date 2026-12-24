"""Run the wheel's managed launcher in a disposable Linux user/mount namespace."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


SIGN = '''
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ozagia import _runtime_helper as helper
key = Ed25519PrivateKey.generate()
private = Path('private')
private.touch(mode=0o600)
from cryptography.hazmat.primitives import serialization as ser
private.write_bytes(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
Path('pub').write_bytes(key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
floor = Path('installer-floor')
floor.write_bytes(b'0\\n')
floor.chmod(0o600)
for v in ('1', '2'):
    manifest, sig = Path(v+'.json'), Path(v+'.sig')
    bundle = Path(v+'.tar')
    helper.pack(Path('native'), bundle, manifest, version=int(v), signing_key=private, signature=sig)
    helper.install(bundle, Path(v), manifest, public_key=Path('pub'), signature=sig, state=floor)
private.unlink()
'''


WINDOW = '''
import re, subprocess, sys, time
with subprocess.Popen([sys.argv[1], '--demo', '--section', 'settings']) as app:
    try:
        for _ in range(150):
            if app.poll() is not None:
                raise RuntimeError('early exit: ' + str(app.returncode))
            tree = subprocess.check_output(['xwininfo', '-root', '-tree'], text=True)
            for wid in re.findall(r'^\\s+(0x[0-9a-f]+) ', tree, re.M):
                pid = subprocess.check_output(['xprop', '-id', wid, '_NET_WM_PID'], text=True)
                if pid.strip().endswith('= ' + str(app.pid)):
                    info = subprocess.check_output(['xwininfo', '-id', wid], text=True)
                    if 'Map State: IsViewable' in info:
                        print('Mapped Qt window:', info.splitlines()[1], flush=True)
                        sys.exit(0)
            time.sleep(.1)
        raise RuntimeError(tree)
    finally:
        app.terminate()
        try:
            app.wait(5)
        except subprocess.TimeoutExpired:
            app.kill()
'''


def build(tmp, sdk):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    env = dict(os.environ, CARGO_NET_OFFLINE='true', TMPDIR=str(tmp), OZAGIA_NATIVE_DIR=str(tmp / 'native'))
    for name in ('PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV'):
        env.pop(name, None)

    def run(*args):
        subprocess.run(args, cwd=tmp, check=True, env=env)

    repo = Path(__file__).resolve().parents[1]
    run('uv', 'build', '--wheel', '--offline', '--out-dir', tmp, repo)
    wheel, = tmp.glob('*.whl')
    # Independent producer-side wheel check; the launcher authenticates the runtime only.
    signer = Ed25519PrivateKey.generate()
    verifier = signer.public_key()
    signature = signer.sign(wheel.read_bytes())
    del signer
    try:
        verifier.verify(signature, wheel.read_bytes() + b'!')
    except InvalidSignature:
        pass
    else:
        raise RuntimeError('modified wheel accepted')
    verifier.verify(signature, wheel.read_bytes())
    print('Wheel verified:', wheel.name, hashlib.sha256(wheel.read_bytes()).hexdigest(), flush=True)
    python = tmp / 'venv/bin/python'
    run('uv', 'venv', '--offline', '--python', Path(sys.executable).resolve(), tmp / 'venv')
    run('uv', 'pip', 'install', '--offline', '--link-mode', 'copy', '--python', python, str(wheel) + '[lang-python]')
    run(python.parent / 'ozagia-build-native', sdk)
    run(python, '-I', '-c', SIGN)


def exercise(bin_dir):
    policy = Path('/etc/ozagia/native-runtime.toml')
    floor = Path('/state/user/floor')
    floor.parent.mkdir(mode=0o700)
    floor.write_bytes(b'0\n')
    floor.chmod(0o600)
    for path in (floor, floor.parent):
        os.chown(path, 1000, 1000)

    launcher = bin_dir / 'ozagia-managed-workspace'
    user = ['setpriv', '--reuid=1000', '--regid=1000', '--clear-groups', '--no-new-privs']
    env = dict(PATH='/usr/bin:/bin', HOME='/tmp/home', XDG_RUNTIME_DIR='/tmp/home', LANG='C.UTF-8')

    def select(version):
        policy.write_text(f'''directory = "/runtime/{version}"
manifest = "/runtime/{version}.json"
signature = "/runtime/{version}.sig"
public_key = "/runtime/pub"
state = "{floor}"
''')

    def check(version, error=None):
        expected = f'{version} {hashlib.sha256(Path(f"/runtime/{version}.json").read_bytes()).hexdigest()}\n'
        result = subprocess.run([*user, launcher, '--demo', '--json'], env=env, text=True,
                                capture_output=True, timeout=45)
        if error:
            if result.returncode != 2 or error not in result.stderr or result.stdout:
                raise RuntimeError(result)
        elif result.returncode or len(json.loads(result.stdout)['rows']) != 8:
            raise RuntimeError(result)
        if floor.read_text() != expected or floor.stat().st_uid != 1000:
            raise RuntimeError('unexpected floor')

    select(1)
    subprocess.run([*user, bin_dir / 'python', '-I', '-c', '''
import sys
for path in sys.argv[1:]:
    try:
        with open(path, 'r+b'):
            raise RuntimeError('unexpected write access to ' + path)
    except PermissionError:
        pass
''', policy, '/runtime/2/host.so', '/runtime/pub'], check=True, env=env)
    check(1)
    select(2)
    subprocess.run([*user, 'xvfb-run', '-a', bin_dir / 'python', '-I', '-c', WINDOW, launcher],
                   env=env, check=True, timeout=60)
    if floor.read_text().split()[0] != '2':
        raise RuntimeError('Qt launch did not advance floor')
    check(2)
    for path in (policy, Path('/runtime/2/host.so')):
        os.chown(path, 1000, 1000)
        check(2, 'unsafe managed runtime policy')
        os.chown(path, 0, 0)
    for path in (Path('/runtime/2.sig'), Path('/runtime/2/host.so')):
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        check(2, 'native runtime verification failed')
        path.write_bytes(data)
    select(1)
    check(2, 'native runtime verification failed')
    select(2)
    check(2)
    print('UID 0 operator / UID 1000 workspace: 1 -> 2, ownership, signature, host, rollback, recovery passed')


def isolated(tmp):
    if os.getuid() != 0 or Path('/proc/self/uid_map').read_text().split()[1] == '0':
        raise RuntimeError('requires a private user namespace')
    os.umask(0o022)
    root = tmp / 'root'
    root.mkdir()

    def mount(source, dest, *args):
        target = root / dest.relative_to('/')
        target.mkdir(parents=True, exist_ok=True)
        subprocess.run(['mount', *args, source, target], check=True)

    mount('tmpfs', Path('/tmp'), '-t', 'tmpfs', '-o', 'mode=1777')
    interpreter = (tmp / 'venv/bin/python').readlink()
    for directory in ('/usr', '/proc', '/dev', '/sys', '/etc/fonts', tmp / 'venv'):
        mount(directory, Path(directory), '--rbind')
    (root / 'etc/alternatives').mkdir()
    (root / 'etc/alternatives/awk').symlink_to(Path('/usr/bin/awk').resolve())
    if not interpreter.is_relative_to('/usr'):
        mount(interpreter.resolve().parents[1], interpreter.parents[1], '--bind')
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        (root / name).symlink_to('usr/' + name)
    for name in ('passwd', 'group', 'ld.so.cache', 'nsswitch.conf'):
        shutil.copyfile('/etc/' + name, root / 'etc' / name)
    mount('tmpfs', Path('/etc/ozagia'), '-t', 'tmpfs', '-o', 'mode=755')
    mount('tmpfs', Path('/state'), '-t', 'tmpfs', '-o', 'mode=755')
    (root / 'tmp/home').mkdir(mode=0o700)
    os.chown(root / 'tmp/home', 1000, 1000)
    mount('tmpfs', Path('/runtime'), '-t', 'tmpfs', '-o', 'mode=755')
    for version in ('1', '2'):
        shutil.copytree(tmp / version, root / 'runtime' / version)
        (root / 'runtime' / version).chmod(0o755)
        for suffix in ('.json', '.sig'):
            shutil.copyfile(tmp / (version + suffix), root / 'runtime' / (version + suffix))
    shutil.copyfile(tmp / 'pub', root / 'runtime/pub')
    os.chroot(root)
    os.chdir('/')
    exercise(tmp / 'venv/bin')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sdk', type=Path)
    mode.add_argument('--isolated', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.isolated:
        isolated(args.isolated)
    else:
        if os.getuid() == 0:
            parser.error('run as an ordinary user')
        with TemporaryDirectory(prefix='managed-') as directory:
            tmp = Path(directory).resolve()
            build(tmp, args.sdk.resolve())
            subprocess.run(['unshare', '--map-root-user', '--map-auto', '--mount', '--net',
                            '--propagation', 'private', sys.executable, '-I', __file__, '--isolated', tmp], check=True)
