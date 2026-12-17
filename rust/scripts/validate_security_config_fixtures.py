#!/usr/bin/env python3
"""Source contract and redaction checks for the security config port."""
from pathlib import Path
import re
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PY = Path("/applications/data/projects/ozmadev/ozagia/src/ozagia/core")
sys.path.insert(0, str(PY.parents[1]))
from ozagia.core import secrets as secrets_module
from ozagia.core import settings as settings_module
security = (PY / "security.py").read_text()
secrets = (PY / "secrets.py").read_text()
rust = (ROOT / "crates/ozagia-security-config/src/lib.rs").read_text()
settings = (PY / "settings.py").read_text()
assert re.search(r"def _security_defaults\(\).*?\"enabled\": True", security, re.S)
assert "def _apply_legacy_security_value" in security
assert "def _validate_repo_security_value" in security
assert "def _parse_secret_value" in secrets and "def _env_bool" in secrets
for key in ("enabled", "tools", "allow_network", "fail_on", "exclude", "max_findings", "block_secrets", "secret_allowlist", "finding_allowlist"):
    assert f'"{key}"' in rust
registry = re.search(r"SECURITY_TOOLS\s*=\s*\((.*?)\)", settings, re.S)
assert registry
python_tools = re.findall(r'"([a-z][a-z0-9-]*)"', registry.group(1))
fixture_tools = (ROOT / "fixtures/security-config/security-tools.txt").read_text().splitlines()
assert fixture_tools == python_tools
assert all(f'"{tool}"' in rust for tool in fixture_tools)
for name in ("OZAGIA_SECRET_PROVIDERS", "OZAGIA_ALLOW_SECRET_NETWORK"):
    assert name in secrets and name in rust
assert "MAX_DIAGNOSTICS" in rust and "parse_error" in rust
for fixture in (ROOT / "fixtures/security-config").glob("*.toml"):
    if fixture.name != "malformed.toml":
        data = tomllib.loads(fixture.read_text())
        assert all(isinstance(v, dict) for v in data.values())
canary = "CANARY_SECRET_VALUE"
assert canary in (ROOT / "fixtures/security-config/repo.toml").read_text()
assert canary in (ROOT / "fixtures/security-config/invalid.env").read_text()
assert "Diagnostic" in rust and "code: &'static str" in rust
assert "unknown_secrets.sort()" in rust and "unknown_secrets.dedup()" in rust
assert "SECOND_CANARY_SECRET" in (ROOT / "fixtures/security-config/repo.toml").read_text()
fixture = ROOT / "fixtures/security-config/policy-values.tsv"
rows = fixture.read_text().splitlines()
assert rows[0] == "section\tkey\tinput\texpected"
covered = {"security": set(), "secrets": set()}
for line_no, row in enumerate(rows[1:], 2):
    section, key, raw, expected_raw = row.split("\t")
    value = tomllib.loads(f"value = {raw}")["value"]
    expected = None if expected_raw == "-" else tomllib.loads(f"value = {expected_raw}")["value"]
    try:
        actual = (settings_module.validate_file_value(f"security.{key}", value)
                  if section == "security"
                  else secrets_module._parse_secret_value(key, value))
    except (TypeError, ValueError):
        actual = None
    if isinstance(actual, tuple):
        actual = list(actual)
    assert actual == expected, f"Python oracle mismatch at fixture line {line_no}: {actual!r} != {expected!r}"
    covered[section].add(key)
assert covered["security"] == {"enabled", "tools", "allow_network", "fail_on", "exclude", "max_findings", "block_secrets", "secret_allowlist", "finding_allowlist"}
assert covered["secrets"] == {"providers", "allow_cli", "allow_network", "allow_absolute_files", "max_bytes", "redact_output"}
print("security config source/fixture contract: ok")
