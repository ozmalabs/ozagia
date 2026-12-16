#!/usr/bin/env python3
"""Compare shared project-mapper fixtures with the authoritative Python mapper."""
import importlib.util
import json
from pathlib import Path
import re
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("ozagia_config", ROOT / "src/ozagia/config.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
assert spec.loader is not None
spec.loader.exec_module(module)
fixture_dir = ROOT / "rust/fixtures/config-project-map"
count = 0
for line in (fixture_dir / "manifest.tsv").read_text(encoding="utf-8").splitlines():
    if not line or line.startswith("#"):
        continue
    case, filename, expected_text = line.split("|", 2)
    expected = json.loads(expected_text)
    data = tomllib.loads((fixture_dir / filename).read_text(encoding="utf-8"))
    try:
        values, unmapped = module._project_config_values(data, source=Path("registry.toml"))
        actual = {"values": values, "unmapped": [list(item) for item in unmapped]}
    except module.ConfigError as exc:
        message = str(exc)
        if "same value; use one" in message:
            kind = "duplicate_alias"
        elif "must contain named tables" in message:
            kind = "model_section_type"
        elif "must be one of" in message:
            kind = "choice_value"
        elif "must be a string" in message:
            kind = "choice_type"
        elif "must be a table" in message:
            kind = "section_type"
        else:
            kind = "registry_value"
        assert "registry.toml" in message, (case, message)
        actual = {"error": kind, "source": "registry.toml"}
    assert actual == expected, (case, actual, expected)
    count += 1
rust_source = (ROOT / "rust/crates/ozagia-config/src/project_mapping.rs").read_text()
keys_block = rust_source.split("const KEYS:", 1)[1].split("const MODELS:", 1)[0]
rust_keys = set(re.findall(r'\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,?\s*\)', keys_block))
assert rust_keys == {(key, *target) for key, target in module._PROJECT_CONFIG_KEYS.items()}
print(f"validated {count} shared project-mapping fixtures against Python source")
