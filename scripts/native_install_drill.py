"""Build, install and exercise the wheel and native host outside the source tree on Linux."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def check(repo, sdk, tmp):
    env = {k: v for k, v in os.environ.items() if k not in {
        'PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'OZAGIA_STATE_DIR', 'OZAGIA_NATIVE_TEST_PNG',
    }}
    env.update(OZAGIA_NATIVE_DIR=str(tmp / 'native'), CARGO_NET_OFFLINE='true', TMPDIR=str(tmp))
    bin_dir = tmp / 'venv/bin'

    def run(*args, capture=False):
        return subprocess.run(args, cwd=tmp, env=env, check=True, text=True,
                              stdout=subprocess.PIPE if capture else None).stdout

    run('uv', 'build', '--wheel', '--offline', '--out-dir', tmp, repo)
    wheel, = tmp.glob('*.whl')
    run('uv', 'venv', '--offline', '--python', sys.executable, tmp / 'venv')
    run('uv', 'pip', 'install', '--offline', '--python', bin_dir / 'python', str(wheel) + '[lang-python]')
    run(bin_dir / 'ozagia-build-native', sdk)
    if '--notification-preferences' not in run(bin_dir / 'ozagia-notify', '--help', capture=True):
        raise RuntimeError('missing delivery CLI')
    if '--ask' not in run(bin_dir / 'ozagia-local-read', '--help', capture=True):
        raise RuntimeError('missing local evaluation CLI')
    for tool in ('ozagia-chat', 'ozagia-local-models', 'ozagia-inference'):
        if '--live' not in run(bin_dir / tool, '--help', capture=True):
            raise RuntimeError('missing live local command')
    if '--socket' not in run(bin_dir / 'ozagia-worker-feed', '--help', capture=True):
        raise RuntimeError('missing worker feed CLI')
    if 'native-runtime.toml' not in run(bin_dir / 'ozagia-managed-workspace', '--help', capture=True):
        raise RuntimeError('missing managed runtime CLI')
    run(bin_dir / 'python', '-I', '-c', '''
from pathlib import Path
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ozagia import _runtime_helper as helper
key = Ed25519PrivateKey.generate()
Path('key').write_bytes(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
Path('key').chmod(0o600)
Path('pub').write_bytes(key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
Path('floor').write_bytes(bytes([48, 10]))
Path('floor').chmod(0o600)
helper.pack(Path('native'), Path('bundle'), Path('manifest'), version=1, signing_key=Path('key'), signature=Path('sig'))
Path('key').unlink()
helper.install(Path('bundle'), Path('signed'), Path('manifest'), public_key=Path('pub'), signature=Path('sig'), state=Path('floor'))
''')
    env['OZAGIA_NATIVE_DIR'] = str(tmp / 'signed')
    env.update({f'OZAGIA_RUNTIME_{key}': str(tmp / name) for key, name in (
        ('MANIFEST', 'manifest'), ('PUBLIC_KEY', 'pub'), ('SIGNATURE', 'sig'), ('STATE', 'floor'))})
    signed_menu = json.loads(run(bin_dir / 'ozagia-verified-workspace', '--demo', '--json', capture=True))
    if len(signed_menu['rows']) != 8:
        raise RuntimeError('unexpected signed workspace menu')
    run(bin_dir / 'ozagia-workspace', '--runtime-manifest', 'manifest', '--runtime-public-key', 'pub',
        '--runtime-signature', 'sig', '--runtime-state', 'floor', '--demo', '--section', 'settings', '--json', capture=True)
    menu = json.loads(run(bin_dir / 'ozagia-workspace', '--demo', '--json', capture=True))
    if len(menu['rows']) != 8:
        raise RuntimeError('unexpected initial menu')
    run('xvfb-run', '-a', bin_dir / 'python', '-I', '-c', '''
from contextlib import ExitStack
from ozagia.native_workspace import demo_workspace, run_native
with ExitStack() as stack:
    shell = demo_workspace(stack)
    for section in shell.sources:
        initial = shell.browse(section)
        if 'unavailable' in initial['title'].lower():
            raise RuntimeError(section)
        result = run_native(shell, keys=iter(['render']))
        print(section, result['surface'])
    def choose(label):
        match, = [row for row in shell.current['rows'] if row['label'] == label]
        shell.open(match['id'])
    shell.browse('projects')
    choose('Saved views and filters')
    choose('Save current view…')
    run_native(shell, keys=iter(['submit:My board', 'render']))
    choose('Saved views and filters')
    choose('Restore My board')
    shell.browse('sessions')
    choose('Inspect parser regression · issue 100')
    choose('Fork session')
    run_native(shell, keys=iter(['submit:Check a second parser', 'space', 'render']))
    choose('Deny tool')
    shell.browse('changes')
    choose('Shared review rehearsal')
    choose('Bea · Reviewer')
    choose('Add harvest instructions · open')
    choose('Approve')
    choose('Confirm · Approve')
    if '1/2 votes: bea' not in str(shell.current):
        raise RuntimeError('missing review process vote')
    shell.back()
    shell.back()
    print('installed review owner verified')
    shell.browse('delivery')
    for reviewer in ('Bea', 'Cy'):
        choose('Review as ' + reviewer)
        choose('Approve')
        choose('Confirm · Approve')
        shell.back()
    choose('Inspect integration')
    choose('Create new local Pack')
    choose('Confirm · Create new local Pack')
    shell.back()
    choose('Inspect Git publication')
    choose('Publish to disposable main')
    choose('Confirm · Publish to disposable main')
    shell.back()
    choose('Inspect disposable remote')
    choose('Push to disposable remote')
    choose('Confirm · Push to disposable remote')
    if 'Verified remote main' not in shell.current['title']:
        raise RuntimeError('missing remote readback')
    shell.back()
    choose('Local releases')
    run_native(shell, keys=iter(['submit:v1.2.3', 'space', 'tab-space', 'render']))
    if 'Verified release' not in shell.current['title']:
        raise RuntimeError('missing release receipt')
    print('saved view, fork and local release verified')
    shell = demo_workspace(stack)
    run_native(shell, keys=iter(['space','tab-space','tab-space','tab-space','space','render']))
    state = shell.controllers['decisions'].store.materialize()
    if len(state.decisions) != 1 or state.attempts:
        raise RuntimeError('unexpected decision readback')
''')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='native-wheel-') as directory:
        check(Path(__file__).resolve().parents[1], args.sdk.resolve(), Path(directory))
