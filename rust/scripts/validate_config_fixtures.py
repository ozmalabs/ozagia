#!/usr/bin/env python3
"""Run the shared path fixtures against authoritative Python config helpers."""
import importlib.util
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ozagia_config", ROOT / "src/ozagia/config.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
assert spec.loader is not None
spec.loader.exec_module(module)
count = 0
with tempfile.TemporaryDirectory(prefix="ozagia-config-fixtures-") as tmp:
    base = Path(tmp)
    root = base / "project"
    external = base / "external"
    root.mkdir()
    external.mkdir()
    (external / "nested").mkdir()
    symlink_supported = False
    try:
        (root / "link").symlink_to(external / "nested", target_is_directory=True)
        symlink_supported = True
    except (OSError, NotImplementedError):
        pass
    for line in (ROOT / "rust/fixtures/config-paths.tsv").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        case, kind, expected_rel, parts, expected_path = line.split("|")
        if kind == "symlink_parent" and not symlink_supported:
            continue
        override = {"~": None, "empty": Path(""), "relative": Path("shared-state"),
                    "absolute": external, "same_root": Path("."),
                    "symlink_parent": Path("link/../resolved-state")}[kind]
        # Exercise explicit helper behavior while keeping the fixture data shared.
        state = module.state_dir
        original = module.os.environ.get(module.ENV_STATE_DIR)
        try:
            if override is None or kind == "empty":
                module.os.environ.pop(module.ENV_STATE_DIR, None)
            else:
                module.os.environ[module.ENV_STATE_DIR] = str(override)
            assert state(root) == (external if kind == "absolute" else
                                   root / "shared-state" if kind == "relative" else
                                   root if kind == "same_root" else
                                   external / "resolved-state" if kind == "symlink_parent" else
                                   root / ".ozagia"), case
            rel = module.state_rel(root)
            assert (rel if rel is not None else "~") == expected_rel, case
            result = module.state_path(root, *([] if parts == "." else parts.split("/")))
            target = (external if kind == "absolute" else root / "shared-state" if kind == "relative" else
                      root if kind == "same_root" else
                      external / "resolved-state" if kind == "symlink_parent" else
                      root / ".ozagia")
            expected = target.joinpath(*([] if expected_path == "." else expected_path.split("/")))
            assert result == expected, (case, result, expected)
        finally:
            if original is None:
                module.os.environ.pop(module.ENV_STATE_DIR, None)
            else:
                module.os.environ[module.ENV_STATE_DIR] = original
        count += 1
    # Existing symlink ancestor plus nonexistent descendant: Python resolves
    # the ancestor and normalizes the tail without requiring the leaf to exist.
    if hasattr(__import__("os"), "symlink"):
        import os
        link = base / "linked-root"
        try:
            os.symlink(root, link)
        except (OSError, NotImplementedError):
            pass
        else:
            assert module.state_dir(link) == root / ".ozagia"
            assert (link / "missing/../later").resolve() == root / "later"
            count += 1
print(f"validated {count} shared config path fixtures against Python source")
