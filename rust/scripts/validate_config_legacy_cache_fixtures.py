#!/usr/bin/env python3
"""Compare Rust cache fixtures to ozagia.config's source-signature oracle."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import (  # noqa: E402
    _source_signature,
    clear_config_cache,
    load_project_config,
)

fixtures = ROOT / "rust/fixtures/config-legacy-cache/cases.json"
cases = json.loads(fixtures.read_text())
with tempfile.TemporaryDirectory() as temp:
    for index, case in enumerate(cases):
        raw = case["bytes"].encode() if case["bytes"] is not None else None
        if case["path"] is None:
            path = None
        else:
            path = Path(temp) / f"source-{index}.toml"
            path.write_bytes(raw or b"")
            timestamp = case["mtime_ns"] or 0
            os.utime(path, ns=(timestamp, timestamp))
        actual = _source_signature(path, raw)
        if path is None:
            expected = ("", 0, 0, "")
        elif raw is None:
            expected = (str(path), case["mtime_ns"] or 0, 0, "")
        else:
            expected = (str(path), case["mtime_ns"] or 0, len(raw), hashlib.sha256(raw).hexdigest())
        assert actual == expected, (case["name"], actual, expected)
print(f"validated {len(cases)} Python cache signature fixtures")

# Exercise the Python loader's real cache key across source and root changes.
with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)
    root = base / "root"
    root.mkdir()
    legacy = root / ".ozagia.toml"
    alt = root / "alternate.toml"
    other = base / "other"
    other.mkdir()
    old_env = os.environ.pop("OZAGIA_CONFIG", None)
    clear_config_cache()
    try:
        absent = load_project_config(root)
        assert load_project_config(root) is absent
        legacy.write_text('[index]\nsource_dirs = ["src"]\n', encoding="utf-8")
        created = load_project_config(root)
        assert created is not absent and created.source_dirs == ("src",)
        prior = legacy.stat()
        legacy.write_text('[index]\nsource_dirs = ["lib"]\n', encoding="utf-8")
        os.utime(legacy, ns=(prior.st_atime_ns, prior.st_mtime_ns))
        edited = load_project_config(root)
        assert edited is not created and edited.source_dirs == ("lib",)
        alt.write_text('[index]\nsource_dirs = ["app"]\n', encoding="utf-8")
        with patch.dict(os.environ, {"OZAGIA_CONFIG": str(alt)}):
            switched = load_project_config(root)
            assert switched is not edited and switched.source_dirs == ("app",)
        (other / ".ozagia.toml").write_text(
            '[index]\nsource_dirs = ["app"]\n', encoding="utf-8")
        other_root = load_project_config(other)
        assert other_root is not switched and other_root.source_dirs == ("app",)
    finally:
        clear_config_cache()
        if old_env is not None:
            os.environ["OZAGIA_CONFIG"] = old_env
print("validated Python loader cache identity, creation, same-metadata edit, path switch, and root switch")
