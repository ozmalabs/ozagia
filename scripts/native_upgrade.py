"""Offline Linux signed native upgrade rehearsal; use a disposable installed wheel."""

import argparse
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def interrupt(destination, install):
    # CPython audits both Path.replace and Path.rename immediately before the syscall.
    # Kill only the installer child, without running any context manager cleanup.
    pid = os.fork()
    if pid == 0:

        def stop(event, args):
            if event == "os.rename" and args[1] == str(destination):
                os.kill(os.getpid(), signal.SIGKILL)

        sys.addaudithook(stop)
        try:
            install()
        finally:
            os._exit(1)
    _, status = os.waitpid(pid, 0)
    require(os.waitstatus_to_exitcode(status) == -signal.SIGKILL, "missed interruption")
    print("SIGKILL before publishing", destination.name, flush=True)


def exercise(root):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )
    from ozagia import _runtime_helper as runtime

    require(Path(runtime.__file__).is_relative_to(sys.prefix), "expected installed helper")
    old = root / "build"
    new = shutil.copytree(old, root / "stripped")
    for name in runtime.MODES:
        if name != "SDK-LICENSE":
            subprocess.run(["strip", "--strip-unneeded", new / name], check=True)
            require((old / name).read_bytes() != (new / name).read_bytes(), name)

    protected = root / "trust"
    protected.mkdir(mode=0o700)
    floor, public, private = (protected / name for name in ("floor", "public", "private"))
    floor.write_bytes(b"0\n")
    floor.chmod(0o600)
    key = Ed25519PrivateKey.generate()
    private.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    public.write_bytes(
        key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    del key

    def paths(version):
        return tuple(root / f"{version}.{suffix}" for suffix in ("tar", "json", "sig", "runtime"))

    def sign(version, source):
        bundle, record, signature, _ = paths(version)
        runtime.pack(
            source, bundle, record, version=version, signing_key=private, signature=signature
        )
        print(version, "archive", hashlib.sha256(bundle.read_bytes()).hexdigest(), flush=True)

    def install(version, target=None):
        bundle, record, signature, directory = paths(version)
        runtime.install(
            bundle, target or directory, record, public_key=public, signature=signature, state=floor
        )

    def check_floor(version):
        digest = hashlib.sha256(paths(version)[1].read_bytes()).hexdigest()
        require(
            stat.S_IMODE(floor.lstat().st_mode) == 0o600
            and not floor.is_symlink()
            and floor.read_bytes() == f"{version} {digest}\n".encode(),
            "unexpected floor",
        )

    def launch(version, *, reject=False):
        _, record, signature, directory = paths(version)
        env = dict(
            os.environ,
            OZAGIA_NATIVE_DIR=str(directory),
            OZAGIA_RUNTIME_MANIFEST=str(record),
            OZAGIA_RUNTIME_SIGNATURE=str(signature),
            OZAGIA_RUNTIME_PUBLIC_KEY=str(public),
            OZAGIA_RUNTIME_STATE=str(floor),
        )
        launcher = Path(sys.prefix) / "bin/ozagia-verified-workspace"
        result = subprocess.run(
            [launcher, "--demo", "--json"], env=env, capture_output=True, text=True, timeout=60
        )
        if reject:
            require(
                result.returncode == 2
                and "native runtime verification failed" in result.stderr
                and not result.stdout,
                f"expected rejection: {result}",
            )
            return
        require(
            result.returncode == 0 and len(json.loads(result.stdout)["rows"]) == 8, result.stderr
        )
        # Use a new process each time so no loader mapping survives an upgrade.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                """
import os
from pathlib import Path
from ozagia import native_host as host
root = Path(os.environ['OZAGIA_NATIVE_DIR'])
view = dict(title='Upgrade', rows=[dict(id='ok', label='Ready', detail='')])
result = host._run(view, keys=iter(['render']))
if result['surface'] != 'qt' or result['focus'] != 'ok' or host._Host().directory != root:
    raise RuntimeError(result)
print(root.name, 'verified menu and Qt render')
""",
            ],
            env=env,
            check=True,
            timeout=60,
        )
        check_floor(version)

    def reject_replay(version, current):
        target = root / f"replay-{version}-{current}"
        try:
            install(version, target)
        except ValueError as exc:
            require("runtime downgrade" in str(exc), str(exc))
        else:
            raise RuntimeError("accepted old signed release")
        require(not target.exists(), "published replay")
        launch(version, reject=True)
        check_floor(current)
        print(f"installer and launcher rejected v{version} at floor {current}", flush=True)

    sign(1, old)
    sign(2, new)
    install(1)
    check_floor(1)
    launch(1)
    candidate = paths(2)[3]
    interrupt(floor, lambda: install(2))
    require(not candidate.exists(), "published before floor")
    check_floor(1)
    launch(2, reject=True)
    check_floor(1)
    launch(1)
    interrupt(candidate, lambda: install(2))
    require(not candidate.exists(), "published interrupted candidate")
    check_floor(2)
    reject_replay(1, 2)
    pending = runtime.pending_path(candidate, floor, paths(2)[1].read_bytes())
    staged_inode = pending.stat().st_ino
    paths(2)[0].unlink()
    # Restart only the verified launcher. No installer or archive is available.
    launch(2)
    require(candidate.stat().st_ino == staged_inode and not pending.exists(), "lost stage")
    print("verified launcher recovered v2 without installer retry", flush=True)
    sign(3, old)
    private.unlink()
    require(paths(1)[0].read_bytes() == paths(3)[0].read_bytes(), "changed rollback archive")
    install(3)
    check_floor(3)
    require(
        runtime.snapshot(paths(3)[3], installed=True)
        == runtime.snapshot(paths(1)[3], installed=True),
        "changed rollback files",
    )
    reject_replay(2, 3)
    reject_replay(1, 3)
    launch(3)


def drill(sdk):
    script = Path(__file__).resolve()
    with TemporaryDirectory(prefix="upgrade-", dir="/tmp/opencode") as tmp:
        root = Path(tmp)
        python = root / "venv/bin/python"
        env = dict(
            os.environ, TMPDIR=tmp, CARGO_NET_OFFLINE="true", OZAGIA_NATIVE_DIR=str(root / "build")
        )

        def run(*args):
            subprocess.run(args, cwd=root, env=env, check=True, timeout=600)

        run("uv", "build", "--wheel", "--offline", "--out-dir", root, script.parents[1])
        (wheel,) = root.glob("*.whl")
        run("uv", "venv", "--offline", "--python", sys.executable, root / "venv")
        run("uv", "pip", "install", "--offline", "--python", python, wheel)
        run(python.with_name("ozagia-build-native"), sdk.resolve())
        env = dict(
            PATH=os.environ["PATH"],
            HOME=tmp,
            TMPDIR=tmp,
            XDG_RUNTIME_DIR=tmp,
            LANG="C.UTF-8",
            QT_QPA_PLATFORM="xcb",
        )
        run(
            "xvfb-run",
            "-a",
            python,
            "-I",
            shutil.copyfile(script, root / script.name),
            "--installed",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sdk", type=Path)
    mode.add_argument("--installed", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.installed:
        os.umask(0o077)
        exercise(Path.cwd())
    else:
        drill(args.sdk)
