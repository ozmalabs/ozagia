#!/usr/bin/env python3
"""Exercise shared bounded-read fixtures against the authoritative Python source."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ozagia_bounded_read", ROOT / "src/ozagia/core/bounded_read.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
assert spec.loader
spec.loader.exec_module(module)
count = 0
with tempfile.TemporaryDirectory(prefix="ozagia-bounded-read-") as tmp:
    base = Path(tmp)
    root = base / "project"
    root.mkdir()
    (root / "empty").write_bytes(b"")
    (root / "data").write_bytes(b"abc")
    for row in (ROOT / "rust/fixtures/bounded-read.tsv").read_text().splitlines():
        if not row or row.startswith("#"):
            continue
        case, name, hex_bytes, limit, expected = row.split("|")
        if case == "outside":
            (base / "outside").write_bytes(b"x")
            path = base / "outside"
        elif case == "root_is_file":
            path = root
        else:
            path = root / name
        try:
            actual = module.read_bytes(root, path, int(limit))
        except (OSError, ValueError) as exc:
            got = f"error:{exc}" if isinstance(exc, ValueError) or str(exc) == expected.removeprefix("error:") else "os-error"
            assert got == expected or (expected == "os-error" and got == "os-error"), (case, got, expected)
        else:
            assert expected.startswith("bytes:"), (case, actual, expected)
            assert actual.hex() == expected.removeprefix("bytes:"), (case, actual.hex(), expected)
        count += 1
    if hasattr(os, "mkfifo") and hasattr(os, "O_NOFOLLOW"):
        os.mkfifo(root / "fifo")
        try:
            module.read_bytes(root, root / "fifo", 1)
        except OSError as exc:
            assert str(exc) == "not a regular file", exc
        else:
            raise AssertionError("FIFO was accepted")
        count += 1
    try:
        (root / "link-file").symlink_to(root / "data")
        (root / "dir").mkdir()
        (root / "dir" / "file").write_bytes(b"ok")
        (root / "link-dir").symlink_to(root / "dir", target_is_directory=True)
    except (OSError, NotImplementedError):
        pass
    else:
        for path in (root / "link-file", root / "link-dir/file"):
            try:
                module.read_bytes(root, path, 10)
            except OSError:
                pass
            else:
                raise AssertionError(f"symlink was followed: {path}")
            count += 1
print(f"validated {count} bounded-read fixtures against Python source")
