"""Pack trusted N8 build outputs or verify/install them offline on Linux x86-64."""

import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tarfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory

SDK = "00f7f426a5f4f604c73494000abb641896a26715"
LICENSE = "ced3c8d4e041ca3920abb09d692d804f4ed7cd3cb6dd3bf8f21e5409c093f7b8"
MODES = {
    "host.so": 0o755,
    "libozma_widget_intent.so": 0o755,
    "ozagia-resolve": 0o755,
    "SDK-LICENSE": 0o644,
}
LIMIT = 64 * 1024 * 1024
# Startup calls verify_directory inside trusted(). Only an exact match to the
# already committed floor may finish a publication, while holding its lock.
_committed = ContextVar("committed", default=None)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit, mode=None):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or not 0 < info.st_size <= limit
        or (mode is not None and stat.S_IMODE(info.st_mode) != mode)
    ):
        raise ValueError(f"unsafe file, size or mode: {path}")
    return path.read_bytes()


def snapshot(directory, *, installed=False):
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise ValueError("requires Linux x86-64")
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("expected a real runtime directory")
    if installed and (
        {p.name for p in directory.iterdir()} != MODES.keys() or directory.stat().st_mode & 0o022
    ):
        raise ValueError("unexpected runtime entries or writable directory")
    files = {
        name: read(directory / name, LIMIT, mode if installed else None)
        for name, mode in MODES.items()
    }
    if digest(files["SDK-LICENSE"]) != LICENSE:
        raise ValueError("wrong SDK license")
    for name, data in files.items():
        if name != "SDK-LICENSE" and (data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b">\0"):
            raise ValueError(f"expected ELF64 x86-64: {name}")
    return files


def probe(directory):
    # Only after authentication (or on the trusted producer). Isolate dlopen and
    # confirm the loader actually chose the adjacent SDK, including after a move.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import ctypes, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
host = ctypes.CDLL(str(root / 'host.so'))
for symbol in ('host_begin', 'host_end', 'host_step_v3', 'host_step_v4',
               'ozma_widget_compile', 'ozma_widget_bind', 'ozma_widget_propose', 'ozma_widget_free'):
    getattr(host, symbol)
if not any(line.endswith(' ' + str(root / 'libozma_widget_intent.so'))
           for line in Path('/proc/self/maps').read_text().splitlines()):
    sys.exit('SDK was not loaded from the runtime directory')
""",
            str(directory),
        ],
        check=True,
        timeout=15,
    )


def header(name, size):
    member = tarfile.TarInfo(name)
    member.mode = MODES[name]
    member.size = size
    return member.tobuf(format=tarfile.USTAR_FORMAT)


def archive(files):
    # Fixed canonical USTAR subset. No archive-supplied path or mode is used.
    return b"".join(
        header(name, len(data)) + data + bytes(-len(data) % 512) for name, data in files.items()
    ) + bytes(1024)


def manifest(files, bundle, version=None):
    content = dict(
        schema="ozagia.native-runtime/1",
        sdk=SDK,
        abi="host_step_v4",
        platform="linux-x86_64",
        qt=5,
        archive_sha256=digest(bundle),
        files={
            name: dict(size=len(data), sha256=digest(data), mode=MODES[name])
            for name, data in files.items()
        },
    )
    if version is not None:
        if type(version) is not int or not 1 <= version < 2**63:
            raise ValueError("invalid runtime version")
        content.update(schema="ozagia.native-runtime/2", version=version)
    return (json.dumps(content, sort_keys=True, indent=2) + "\n").encode()


def ed25519_key(path, *, private=False):
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError as exc:
        raise ValueError("signed mode requires cryptography") from exc
    pem = read(path, 16384)
    if private:
        key = serialization.load_pem_private_key(pem, password=None)
        if isinstance(key, Ed25519PrivateKey):
            return key
    else:
        key = serialization.load_pem_public_key(pem)
        if isinstance(key, Ed25519PublicKey):
            return key
    raise ValueError("expected an Ed25519 key")


def pack(source, bundle, receipt, *, version=None, signing_key=None, signature=None):
    signed = (version, signing_key, signature)
    if any(x is not None for x in signed) and None in signed:
        raise ValueError("provide --version, --signing-key and --signature together")
    files = snapshot(source)
    data = archive(files)
    record = manifest(files, data, version)
    outputs = [(bundle, data), (receipt, record)]
    probe(source)
    if signing_key is not None:
        outputs.append((signature, ed25519_key(signing_key, private=True).sign(record)))
    for path, payload in outputs:
        with path.open("xb") as output:
            output.write(payload)
    return digest(record)


@contextmanager
def trusted(receipt, pin, *, public_key=None, signature=None, state=None, _publish=None):
    record = read(receipt, 16384)
    if pin is not None:
        if any(x is not None for x in (public_key, signature, state)) or digest(record) != pin:
            raise ValueError("untrusted manifest or mixed trust modes")
        yield record, None
        return
    if None in (public_key, signature, state):
        raise ValueError("provide --public-key, --signature and --state together")
    key = ed25519_key(public_key)
    from cryptography.exceptions import InvalidSignature

    try:
        key.verify(read(signature, 64), record)
    except InvalidSignature as exc:
        raise ValueError("invalid manifest signature") from exc
    metadata = json.loads(record)
    version = metadata["version"]
    if (
        metadata["schema"] != "ozagia.native-runtime/2"
        or type(version) is not int
        or not 1 <= version < 2**63
    ):
        raise ValueError("invalid signed runtime version")

    # Lock the stable parent, since replacing the state changes its inode.
    import fcntl

    fd = os.open(state.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        previous = read(state, 128, 0o600)
        current = f"{version} {digest(record)}\n".encode()
        if previous != b"0\n":
            match = re.fullmatch(rb"([1-9][0-9]{0,18}) [0-9a-f]{64}\n", previous)
            if not match or int(match[1]) >= 2**63:
                raise ValueError("invalid runtime state")
            if version <= int(match[1]) and previous != current:
                raise ValueError("runtime downgrade or conflicting version")
        token = _committed.set((state, record) if previous == current else None)
        try:
            yield record, version
        finally:
            _committed.reset(token)
        if current != previous:
            with TemporaryDirectory(dir=state.parent) as tmp:
                candidate = Path(tmp) / "state"
                with candidate.open("xb") as output:
                    os.fchmod(output.fileno(), 0o600)
                    output.write(current)
                    output.flush()
                    os.fsync(output.fileno())
                candidate.replace(state)
                os.fsync(fd)
        if _publish is not None:
            _publish()
    finally:
        os.close(fd)


def pending_path(directory, state, record):
    # No journal-supplied paths or scanning arbitrary abandoned temp trees.
    identity = b"\0".join((os.fsencode(state.resolve()), os.fsencode(directory.absolute()), record))
    return directory.parent / (".ozagia-pending-" + digest(identity))


def publish(stage, directory):
    if os.path.lexists(directory):
        raise FileExistsError(f"refusing to replace {directory}")
    stage.rename(directory)


def verify_files(directory, record, version):
    files = snapshot(directory, installed=True)
    if manifest(files, archive(files), version) != record:
        raise ValueError("runtime does not match pinned manifest")
    probe(directory)


def verify_directory(directory, record, version):
    committed = _committed.get()
    if (
        version is not None
        and committed
        and committed[1] == record
        and not os.path.lexists(directory)
    ):
        pending = pending_path(directory, committed[0], record)
        if os.path.lexists(pending):
            verify_files(pending, record, version)
            publish(pending, directory)
    verify_files(directory, record, version)


def check(directory, receipt, pin=None, **trust):
    with trusted(receipt, pin, **trust) as (record, version):
        verify_directory(directory, record, version)


def unpack(bundle, record, version):
    metadata = json.loads(record)
    data = read(bundle, len(MODES) * (LIMIT + 1024) + 1024)
    if digest(data) != metadata["archive_sha256"]:
        raise ValueError("archive digest mismatch")
    files = {}
    offset = 0
    for name in MODES:
        size = metadata["files"][name]["size"]
        if type(size) is not int or not 0 < size <= LIMIT:
            raise ValueError("invalid member size")
        if data[offset : offset + 512] != header(name, size):
            raise ValueError("invalid archive member")
        offset += 512
        files[name] = data[offset : offset + size]
        offset += size + (-size % 512)
    if archive(files) != data or manifest(files, data, version) != record:
        raise ValueError("invalid archive or manifest")
    return files


def install(bundle, directory, receipt, pin=None, **trust):
    if os.path.lexists(directory):
        raise FileExistsError(f"refusing to replace {directory}")
    with TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "runtime"

        def finish():
            publish(pending, directory)

        with trusted(receipt, pin, _publish=finish, **trust) as (record, version):
            files = unpack(bundle, record, version)
            if os.path.lexists(directory):
                raise FileExistsError(f"refusing to replace {directory}")
            if version is not None:
                pending = pending_path(directory, trust["state"], record)
                if os.path.lexists(pending):
                    # A previous installer may have died before committing the floor.
                    verify_files(pending, record, version)
                    return
            stage.mkdir(mode=0o700)
            for name, payload in files.items():
                path = stage / name
                path.write_bytes(payload)
                path.chmod(MODES[name])
            verify_files(stage, record, version)
            if version is not None:
                publish(stage, pending)
        if version is None:
            publish(stage, directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("pack", "install", "check"):
        command = commands.add_parser(action)
        command.add_argument("directory", type=Path)
        if action != "check":
            command.add_argument("archive", type=Path)
        command.add_argument("manifest", type=Path)
        command.add_argument("--signature", type=Path)
        if action == "pack":
            command.add_argument("--version", type=int)
            command.add_argument("--signing-key", type=Path)
        else:
            auth = command.add_mutually_exclusive_group(required=True)
            auth.add_argument("--sha256", dest="pin", help="independently trusted manifest digest")
            auth.add_argument("--public-key", type=Path)
            command.add_argument("--state", type=Path)
    args = vars(parser.parse_args())
    action = args.pop("action")
    args["receipt"] = args.pop("manifest")
    if action != "check":
        args["bundle"] = args.pop("archive")
    try:
        if action == "pack":
            print(pack(args.pop("directory"), **args))
        elif action == "install":
            install(**args)
        else:
            check(**args)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
