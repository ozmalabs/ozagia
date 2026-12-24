"""Exercise an offline wheel and pinned native package outside the checkout."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

SMOKE = """
import os, sys
from pathlib import Path
os.environ['PATH'] = '/nonexistent'
from ozagia import native_host as host
root = Path(os.environ['OZAGIA_NATIVE_DIR'])
if not Path(host.__file__).is_relative_to(sys.prefix) or host._Host().directory != root:
    raise RuntimeError('unexpected wheel or host')
if host.SDK != '00f7f426a5f4f604c73494000abb641896a26715':
    raise RuntimeError('wheel SDK mismatch')
view = dict(title='Offline', watching=True, rows=[dict(id='old', label='Before', detail='')])
def refresh():
    return dict(title='Updated', rows=[dict(id='new', label='After', detail='')])
result = host._run(view, on_tick=refresh, keys=iter(['wait-refresh', 'render']))
if (result['surface'], result['generation'], result['focus']) != ('qt', 2, 'new'):
    raise RuntimeError(result)
print(root.name, result)
"""


def drill(tmp, wheel, archive, manifest, pin):
    env = dict(
        PATH=os.environ["PATH"],
        HOME=str(tmp),
        TMPDIR=str(tmp),
        XDG_RUNTIME_DIR=str(tmp),
        QT_QPA_PLATFORM="xcb",
        LANG="C.UTF-8",
    )
    python = tmp / "venv/bin/python"
    installer = shutil.copyfile(Path(__file__).with_name("native_runtime.py"), tmp / "installer.py")

    def run(*args, reject=None):
        result = subprocess.run(
            args,
            cwd=tmp,
            env=env,
            timeout=90,
            text=True,
            stderr=subprocess.PIPE if reject else None,
            check=not reject,
        )
        if reject:
            if result.returncode != 2 or reject not in result.stderr:
                raise RuntimeError(f"expected {reject}: {result.stderr}")
            print("rejected:", reject)

    # uv may use its existing offline dependency cache; the wheel subprocesses
    # run with a disposable home and no inherited Python, loader or SDK settings.
    env["UV_CACHE_DIR"] = subprocess.check_output(["uv", "cache", "dir"], text=True).strip()
    run("uv", "venv", "--offline", "--python", sys.executable, tmp / "venv")
    run("uv", "pip", "install", "--offline", "--no-build", "--python", python, wheel)
    del env["UV_CACHE_DIR"]
    tool = (python, "-I", installer)
    trust = (manifest, "--sha256", pin)
    previous, candidate = tmp / "previous", tmp / "candidate"

    def smoke(root):
        env["OZAGIA_NATIVE_DIR"] = str(root)
        run(*tool, "check", root, *trust)
        run("xvfb-run", "-a", python, "-I", "-c", SMOKE)

    run(*tool, "install", previous, archive, *trust)
    smoke(previous)
    broken = tmp / "broken.tar"
    shutil.copyfile(archive, broken)
    with broken.open("r+b") as stream:
        stream.seek(512)
        stream.write(b"!")
    run(*tool, "install", candidate, broken, *trust, reject="archive digest mismatch")
    run(*tool, "install", candidate, archive, *trust)
    moved = candidate.rename(tmp / "relocated candidate")
    smoke(moved)
    with (moved / "ozagia-resolve").open("ab") as stream:
        stream.write(b"!")
    run(*tool, "check", moved, *trust, reject="runtime does not match pinned manifest")
    smoke(previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wheel", "archive", "manifest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="n8-") as directory:
        drill(
            Path(directory).resolve(),
            args.wheel.absolute(),
            args.archive.absolute(),
            args.manifest.absolute(),
            args.sha256,
        )
