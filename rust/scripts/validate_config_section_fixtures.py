#!/usr/bin/env python3
"""Compare shared bytes-to-section cases with authoritative Python config code."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ozagia_config", ROOT / "src/ozagia/config.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
assert spec.loader is not None
spec.loader.exec_module(module)

fixture_dir = ROOT / "rust/fixtures/config-section"
count = 0
old_env = os.environ.get(module.ENV_CONFIG)
try:
    with tempfile.TemporaryDirectory(prefix="ozagia-section-fixtures-") as tmp:
        root = Path(tmp) / "project"
        repo_path = root / "ozagia/config.toml"
        legacy_path = Path(tmp) / "legacy.toml"
        repo_path.parent.mkdir(parents=True)
        for line in (fixture_dir / "manifest.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            case, repo_name, legacy_name, expected_values, expected_origins, expected_raw, expected_errors = line.split("|")
            for path in (repo_path, legacy_path, root / ".ozagia.toml"):
                path.unlink(missing_ok=True)
            repo = None if repo_name == "-" else (fixture_dir / repo_name).read_bytes()
            legacy = None if legacy_name == "-" else (fixture_dir / legacy_name).read_bytes()
            if repo is not None:
                repo_path.write_bytes(repo)
            if legacy is not None:
                legacy_path.write_bytes(legacy)
                os.environ[module.ENV_CONFIG] = str(legacy_path)
            else:
                os.environ.pop(module.ENV_CONFIG, None)
            result = module.load_config_section(root, "runtime")
            values = json.dumps(result.values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            origins = json.dumps(result.sources, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            raw = json.dumps(result.values_by_source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            errors = []
            for error in result.errors:
                message = error.message
                if "must be a table" in message:
                    errors.append({"source": error.kind, "kind": "non_table", "message": message})
                elif "utf-8" in message.lower() or "decode" in message.lower():
                    errors.append({"source": error.kind, "kind": "invalid_utf8"})
                else:
                    errors.append({"source": error.kind, "kind": "invalid_toml"})
            want_errors = json.loads(expected_errors)
            assert values == expected_values, (case, values, expected_values)
            assert origins == expected_origins, (case, origins, expected_origins)
            assert raw == expected_raw, (case, raw, expected_raw)
            assert errors == want_errors, (case, errors, want_errors)
            count += 1
finally:
    if old_env is None:
        os.environ.pop(module.ENV_CONFIG, None)
    else:
        os.environ[module.ENV_CONFIG] = old_env
print(f"validated {count} shared config-section byte fixtures against Python source")
