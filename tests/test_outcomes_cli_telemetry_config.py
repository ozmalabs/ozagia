from __future__ import annotations

import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.integrations.outcomes.telemetry_baseline_config import (
    CONFIG_SCHEMA,
    load_aggregate_download_config,
)
from ozagia.outcomes_cli import main


def _write_config(directory: Path, *, enabled: bool = False,
                  organization_allowed: bool = True) -> tuple[Path, bytes]:
    private = Ed25519PrivateKey.generate()
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    (directory / "publisher.pem").write_bytes(public_pem)
    (directory / "membership.pem").write_bytes(public_pem)
    path = directory / "aggregate.json"
    path.write_text(json.dumps({
        "schema": CONFIG_SCHEMA,
        "enabled": enabled,
        "organization_allowed": organization_allowed,
        "trusted_public_keys": ["publisher.pem"],
        "trusted_membership_public_keys": ["membership.pem"],
        "allowed_workflow_categories": ["research", "coding"],
    }), encoding="utf-8")
    return path, public_pem


def test_config_check_json_is_read_only_and_redacts_key_material(
        tmp_path: Path, monkeypatch, capsys) -> None:
    config_path, public_pem = _write_config(tmp_path)
    project_root = tmp_path / "uninitialized-project"

    def forbidden_store(*args, **kwargs):
        raise AssertionError("config check must not open the outcome journal")

    monkeypatch.setattr("ozagia.outcomes_cli.OutcomeStore", forbidden_store)
    assert main([
        "telemetry-config-check", "--config-file", str(config_path),
        "--root", str(project_root), "--json",
    ]) == 0

    output = capsys.readouterr().out
    payload = json.loads(output)
    assert payload == {
        "schema": "ozagia.outcomes.telemetry_download_config_check.v1",
        "enabled": False,
        "organization_allowed": True,
        "allowed_workflow_categories": ["coding", "research"],
        "publisher_key_count": 1,
        "membership_key_count": 1,
        "config_sha256": load_aggregate_download_config(config_path).digest(),
    }
    assert public_pem.decode() not in output
    assert str(config_path) not in output
    assert not project_root.exists()


def test_config_check_text_reports_flags_and_counts_without_keys(
        tmp_path: Path, capsys) -> None:
    config_path, public_pem = _write_config(tmp_path)

    assert main(["telemetry-config-check", "--config-file", str(config_path)]) == 0

    output = capsys.readouterr().out
    assert "enabled=False" in output
    assert "organization_allowed=True" in output
    assert "categories=coding,research" in output
    assert "publisher_keys=1" in output
    assert "membership_keys=1" in output
    assert "sha256=" in output
    assert public_pem.decode() not in output


def test_invalid_config_check_does_not_create_project_state(
        tmp_path: Path, capsys) -> None:
    config_path, _ = _write_config(tmp_path)
    config_path.write_text("{}", encoding="utf-8")
    project_root = tmp_path / "uninitialized-project"

    assert main([
        "telemetry-config-check", "--config-file", str(config_path),
        "--root", str(project_root),
    ]) == 2
    assert "telemetry" not in capsys.readouterr().out
    assert not project_root.exists()
