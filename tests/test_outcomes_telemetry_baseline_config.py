from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.integrations.outcomes.telemetry_baseline_config import (
    CONFIG_SCHEMA,
    load_aggregate_download_config,
)


def _key_pair() -> tuple[bytes, bytes]:
    private = Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def _write_config(path: Path, **overrides: object) -> None:
    values: dict[str, object] = {
        "schema": CONFIG_SCHEMA,
        "enabled": True,
        "organization_allowed": False,
        "trusted_public_keys": ["publisher.pem"],
        "trusted_membership_public_keys": ["organization.pem"],
        "allowed_workflow_categories": ["coding", "research"],
    }
    values.update(overrides)
    path.write_text(json.dumps(values), encoding="utf-8")


def test_loads_independent_flags_and_pinned_public_keys(tmp_path: Path) -> None:
    _, publisher_pem = _key_pair()
    _, organization_pem = _key_pair()
    (tmp_path / "publisher.pem").write_bytes(publisher_pem)
    (tmp_path / "organization.pem").write_bytes(organization_pem)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path)

    config = load_aggregate_download_config(config_path)

    assert config.enabled is True
    assert config.organization_allowed is False
    assert config.trusted_public_keys == (publisher_pem,)
    assert config.trusted_membership_public_keys == (organization_pem,)
    assert config.allowed_workflow_categories == frozenset(
        {"coding", "research"})
    assert len(config.digest()) == 64
    assert not (tmp_path / ".ozagia").exists()


@pytest.mark.parametrize(("enabled", "organization_allowed"), [
    (False, True),
    (True, False),
    (False, False),
])
def test_local_and_organization_controls_remain_independent(
        tmp_path: Path, enabled: bool, organization_allowed: bool) -> None:
    _, publisher_pem = _key_pair()
    _, organization_pem = _key_pair()
    (tmp_path / "publisher.pem").write_bytes(publisher_pem)
    (tmp_path / "organization.pem").write_bytes(organization_pem)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path, enabled=enabled,
                  organization_allowed=organization_allowed)

    config = load_aggregate_download_config(config_path)

    assert config.enabled is enabled
    assert config.organization_allowed is organization_allowed


def test_relative_public_key_paths_are_bound_to_config_directory(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    unrelated = tmp_path / "publisher.pem"
    unrelated.write_bytes(b"not a key")
    _, public_pem = _key_pair()
    (config_dir / "publisher.pem").write_bytes(public_pem)
    (config_dir / "organization.pem").write_bytes(public_pem)
    config_path = config_dir / "aggregate-download.json"
    _write_config(config_path)
    monkeypatch.chdir(tmp_path)

    config = load_aggregate_download_config(config_path)

    assert config.trusted_public_keys == (public_pem,)


def test_private_key_material_is_rejected(tmp_path: Path) -> None:
    private_pem, _ = _key_pair()
    (tmp_path / "publisher.pem").write_bytes(private_pem)
    (_, organization_public) = _key_pair()
    (tmp_path / "organization.pem").write_bytes(organization_public)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path)

    with pytest.raises(OutcomeValidationError, match="public key material only"):
        load_aggregate_download_config(config_path)


@pytest.mark.parametrize(("override", "message"), [
    ({"schema": "ozagia.outcomes.unknown.v1"}, "schema is unsupported"),
    ({"enabled": "true"}, "enabled must be a boolean"),
    ({"organization_allowed": 1}, "organization_allowed must be a boolean"),
    ({"allowed_workflow_categories": ["coding", "coding"]}, "unique supported list"),
    ({"unexpected": "value"}, "unknown or missing fields"),
])
def test_rejects_invalid_config_fields(
        tmp_path: Path, override: dict[str, object], message: str) -> None:
    _, public_pem = _key_pair()
    (tmp_path / "publisher.pem").write_bytes(public_pem)
    (tmp_path / "organization.pem").write_bytes(public_pem)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path, **override)

    with pytest.raises(OutcomeValidationError, match=message):
        load_aggregate_download_config(config_path)


def test_rejects_duplicate_json_keys(tmp_path: Path) -> None:
    config_path = tmp_path / "aggregate-download.json"
    config_path.write_text(
        '{"schema":"' + CONFIG_SCHEMA + '","schema":"' + CONFIG_SCHEMA + '"}',
        encoding="utf-8")

    with pytest.raises(OutcomeValidationError, match="duplicate JSON keys"):
        load_aggregate_download_config(config_path)


def test_rejects_symlinked_config_or_public_key(tmp_path: Path) -> None:
    _, public_pem = _key_pair()
    target_key = tmp_path / "actual.pem"
    target_key.write_bytes(public_pem)
    (tmp_path / "publisher.pem").symlink_to(target_key)
    (tmp_path / "organization.pem").write_bytes(public_pem)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path)

    with pytest.raises(OutcomeValidationError, match="readable regular file"):
        load_aggregate_download_config(config_path)

    config_link = tmp_path / "linked-config.json"
    config_link.symlink_to(config_path)
    with pytest.raises(OutcomeValidationError, match="readable regular file"):
        load_aggregate_download_config(config_link)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO requires POSIX")
@pytest.mark.parametrize("filename", ["config.json", "publisher.pem", "organization.pem"])
def test_rejects_fifo_without_waiting_for_a_writer(tmp_path, monkeypatch, filename):
    _, public_pem = _key_pair()
    fifo = tmp_path / filename
    os.mkfifo(fifo)
    config_path = tmp_path / "config.json"
    if config_path != fifo:
        _write_config(config_path)
    for name in ("publisher.pem", "organization.pem"):
        key_path = tmp_path / name
        if key_path != fifo:
            key_path.write_bytes(public_pem)

    open_file = os.open

    def checked_open(path, flags, *args, **kwargs):
        if path == fifo:
            assert flags & os.O_NONBLOCK
        return open_file(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", checked_open)
    with pytest.raises(OutcomeValidationError, match="not a bounded regular file"):
        load_aggregate_download_config(config_path)


def test_rejects_oversized_config_and_too_many_keys(tmp_path: Path) -> None:
    config_path = tmp_path / "aggregate-download.json"
    config_path.write_bytes(b" " * (64 * 1024 + 1))
    with pytest.raises(OutcomeValidationError, match="bounded regular file"):
        load_aggregate_download_config(config_path)

    _, public_pem = _key_pair()
    (tmp_path / "publisher.pem").write_bytes(public_pem)
    (tmp_path / "organization.pem").write_bytes(public_pem)
    _write_config(
        config_path, trusted_public_keys=["publisher.pem"] * 33)
    with pytest.raises(OutcomeValidationError, match="at most 32 key paths"):
        load_aggregate_download_config(config_path)


def test_rejects_non_ed25519_public_key(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric import rsa

    rsa_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_public = rsa_private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    (tmp_path / "publisher.pem").write_bytes(rsa_public)
    (_, organization_pem) = _key_pair()
    (tmp_path / "organization.pem").write_bytes(organization_pem)
    config_path = tmp_path / "aggregate-download.json"
    _write_config(config_path)

    with pytest.raises(OutcomeValidationError, match="must use Ed25519"):
        load_aggregate_download_config(config_path)
