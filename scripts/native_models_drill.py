"""Run a private CPU-only Ollama and exercise both native Qt residency actions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


MODEL = 'gemma3:4b'
MANIFEST = Path('manifests/registry.ollama.ai/library/gemma3/4b')
DIGEST = 'a2af6cc3eb7fa8be8504abaf9b04e88f17a119ec3f04a3addf55f92841195f5a'


def copy_model(source, dest):
    manifest = (source / MANIFEST).read_bytes()
    if sha256(manifest).hexdigest() != DIGEST:
        raise ValueError('expected the tested gemma3:4b manifest')
    (dest / MANIFEST).parent.mkdir(parents=True)
    (dest / MANIFEST).write_bytes(manifest)
    (dest / 'blobs').mkdir()
    info = json.loads(manifest)
    for item in [info['config'], *info['layers']]:
        if not re.fullmatch('sha256:[0-9a-f]{64}', item['digest']):
            raise ValueError('invalid blob')
        path = Path('blobs') / item['digest'].replace(':', '-')
        shutil.copyfile(source / path, dest / path)


def exercise():
    from ozagia import native_models as m
    for loaded, result in [(False, 'Verified loaded'), (True, 'Verified unloaded')]:
        with ThreadPoolExecutor(max_workers=1) as pool:
            controller = m.Models(pool)
            ws = m.ModelWorkspace(controller)
            if controller.choices != {MODEL: m.Choice(MODEL, DIGEST, loaded)}:
                raise RuntimeError('unexpected inventory')
            ws.open(next(row['id'] for row in ws.current['rows'] if row['label'] == MODEL))

            def keys():
                yield 'tab-space'
                yield 'tab-space'
                controller.job.result(timeout=100)
                if ws.current.get('watching'):
                    yield 'wait-refresh'
                yield 'render'

            m.run_native(ws, keys=keys())
            print(ws.current['title'], flush=True)
            if result not in ws.current['title'] or m.inventory()[MODEL].loaded == loaded:
                raise RuntimeError('unexpected lifecycle result')


def isolated():
    if os.readlink('/proc/self/ns/net') == os.environ['ORIGINAL_NET']:
        raise RuntimeError('need private network')
    subprocess.run(['ip', 'link', 'set', 'lo', 'up'], check=True)
    env = dict(PATH=os.environ['PATH'], HOME=os.environ['HOME'], OLLAMA_HOST='127.0.0.1:11434',
               OLLAMA_MODELS=str(Path.home() / 'models'), OLLAMA_NO_CLOUD='1', OLLAMA_NOPRUNE='1',
               CUDA_VISIBLE_DEVICES='-1', ROCR_VISIBLE_DEVICES='-1', GGML_VK_VISIBLE_DEVICES='-1')
    with subprocess.Popen(['ollama', 'serve'], env=env, start_new_session=True,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError('private Ollama exited')
                try:
                    with closing(HTTPConnection('127.0.0.1', 11434, timeout=1)) as client:
                        client.request('GET', '/api/version')
                        print(json.loads(client.getresponse().read(1024)))
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('startup timeout')
            exercise()
        finally:
            if server.poll() is None:
                os.killpg(server.pid, signal.SIGTERM)


if __name__ == '__main__':
    if sys.argv[1:] == ['--isolated']:
        isolated()
    elif os.getenv('OZAGIA_EVAL_LIVE') == '1' and len(sys.argv) == 1:
        with TemporaryDirectory() as home:
            copy_model(Path('/usr/share/ollama/.ollama/models'), Path(home) / 'models')
            env = dict(os.environ, HOME=home, ORIGINAL_NET=os.readlink('/proc/self/ns/net'), OZAGIA_NATIVE_TEST='1')
            subprocess.run(['unshare', '-Urn', 'xvfb-run', '-a', sys.executable, __file__, '--isolated'],
                           env=env, check=True)
    else:
        raise SystemExit('set OZAGIA_EVAL_LIVE=1 to run the isolated drill')
