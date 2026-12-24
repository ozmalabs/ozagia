"""Pack trusted N8 build outputs or verify/install them offline on Linux x86-64."""

import argparse
import hashlib
import json
import os
import platform
import stat
import subprocess
import sys
import tarfile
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


def manifest(files, bundle):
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
    return (json.dumps(content, sort_keys=True, indent=2) + "\n").encode()


def pack(source, bundle, receipt):
    files = snapshot(source)
    probe(source)
    data = archive(files)
    record = manifest(files, data)
    for path, payload in ((bundle, data), (receipt, record)):
        with path.open("xb") as output:
            output.write(payload)
    return digest(record)


def trusted(receipt, pin):
    record = read(receipt, 16384)
    if digest(record) != pin:
        raise ValueError("untrusted manifest")
    return record


def check(directory, receipt, pin):
    record = trusted(receipt, pin)
    files = snapshot(directory, installed=True)
    if manifest(files, archive(files)) != record:
        raise ValueError("runtime does not match pinned manifest")
    probe(directory)


def install(bundle, directory, receipt, pin):
    if os.path.lexists(directory):
        raise FileExistsError(f"refusing to replace {directory}")
    record = trusted(receipt, pin)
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
    if archive(files) != data or manifest(files, data) != record:
        raise ValueError("invalid archive or manifest")
    with TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "runtime"
        stage.mkdir(mode=0o700)
        for name, payload in files.items():
            path = stage / name
            path.write_bytes(payload)
            path.chmod(MODES[name])
        check(stage, receipt, pin)
        stage.rename(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("pack", "install", "check"):
        command = commands.add_parser(action)
        command.add_argument("directory", type=Path)
        if action != "check":
            command.add_argument("archive", type=Path)
        command.add_argument("manifest", type=Path)
        if action != "pack":
            command.add_argument(
                "--sha256", required=True, help="independently trusted manifest digest"
            )
    args = parser.parse_args()
    try:
        if args.action == "pack":
            print(pack(args.directory, args.archive, args.manifest))
        elif args.action == "install":
            install(args.archive, args.directory, args.manifest, args.sha256)
        else:
            check(args.directory, args.manifest, args.sha256)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
