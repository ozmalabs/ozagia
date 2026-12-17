#!/usr/bin/env python3
"""Python oracle for the explicit Rust config-loader shared cases."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(REPO / "src"))
from ozagia.config import ConfigError, load_project_config, clear_config_cache  # noqa: E402
from ozagia.core.security import load_config as load_security_config  # noqa: E402
from ozagia.core.secrets import load_config as load_secrets_config  # noqa: E402

FIXTURES = ROOT / "fixtures/config-legacy-loader/cases.json"


def main():
    cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
    old_env = os.environ.get("OZAGIA_CONFIG")
    try:
        for case in cases:
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "src").mkdir()
                if "legacy" in case:
                    legacy = root / ".ozagia.toml"
                    legacy.write_text(case["legacy"], encoding="utf-8")
                elif "legacy_bytes" in case:
                    legacy = root / ".ozagia.toml"
                    legacy.write_bytes(bytes(case["legacy_bytes"]))
                if "registry" in case:
                    registry = root / "ozagia" / "config.toml"
                    registry.parent.mkdir()
                    registry.write_text(case["registry"], encoding="utf-8")
                os.environ.pop("OZAGIA_CONFIG", None)
                clear_config_cache()
                try:
                    config = load_project_config(root)
                except ConfigError as exc:
                    if "expected_error" in case:
                        assert case["expected_error"] in str(exc), case["id"]
                    elif case.get("expected_error_kind") == "toml":
                        assert "table declaration" in str(exc), (case["id"], str(exc))
                        assert ".ozagia.toml" in str(exc), (case["id"], str(exc))
                    elif case.get("expected_error_kind") == "utf8":
                        assert "'utf-8' codec can't decode" in str(exc), (case["id"], str(exc))
                        assert ".ozagia.toml" in str(exc), (case["id"], str(exc))
                    else:
                        raise AssertionError(f"{case['id']}: unexpected error {exc}")
                    continue
                assert "expected_error" not in case, case["id"]
                security = load_security_config(root)
                secrets = load_secrets_config(root, environ={})
                expected = case["expected"]
                kind = ("legacy" if config.source and config.source.name == ".ozagia.toml"
                        else "repo" if config.source else None)
                assert kind == expected["active_kind"], case["id"]
                assert list(config.source_dirs) == expected["source_dirs"], case["id"]
                assert config.tests_select == expected["tests_select"], case["id"]
                assert security["enabled"] is expected["security_enabled"], case["id"]
                assert security["sources"]["enabled"] == expected["security_origin"], case["id"]
                assert security["max_findings"] == expected["max_findings"], case["id"]
                assert security["sources"]["max_findings"] == expected["max_findings_origin"], case["id"]
                assert list(secrets.providers) == expected["secret_providers"], case["id"]
                assert secrets.sources["providers"] == expected["secret_providers_origin"], case["id"]
                assert list(config.unmapped) == [tuple(x) for x in expected["unmapped"]], case["id"]
                legacy_kind = "root" if (root / ".ozagia.toml").exists() else None
                assert legacy_kind == expected["legacy_kind"], case["id"]
        print(f"Python config loader fixtures: {len(cases)} passed")
    finally:
        if old_env is None:
            os.environ.pop("OZAGIA_CONFIG", None)
        else:
            os.environ["OZAGIA_CONFIG"] = old_env
        clear_config_cache()


if __name__ == "__main__":
    main()
