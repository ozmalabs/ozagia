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
