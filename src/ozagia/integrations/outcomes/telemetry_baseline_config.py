"""Bounded local config loader for aggregate telemetry downloads.

The file contains only independent allow flags, category names, and paths to
recipient-pinned public keys. Key files must contain Ed25519 public PEMs;
private key material is rejected. This module never writes config or workflow
state and has no network behavior.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.telemetry_baseline import (
    AggregateDownloadConfig,
    _public_key_id,
)
from ozagia.core.outcomes.telemetry_queue import WORKFLOW_CATEGORIES

CONFIG_SCHEMA = "ozagia.outcomes.telemetry_aggregate_download_config.v1"
MAX_CONFIG_BYTES = 64 * 1024
MAX_PUBLIC_KEY_BYTES = 16 * 1024
MAX_KEYS_PER_ROLE = 32
MAX_KEY_PATH_CHARS = 1024
_CONFIG_FIELDS = frozenset({
    "schema", "enabled", "organization_allowed", "trusted_public_keys",
    "trusted_membership_public_keys", "allowed_workflow_categories",
})


def load_aggregate_download_config(path: str | os.PathLike[str]
                                   ) -> AggregateDownloadConfig:
    """Load and validate the local aggregate-download configuration.

    Relative public-key paths are resolved relative to the config file. The
    input and key files must be regular files and are opened without following
    symlinks. Duplicate JSON keys, private PEMs, non-Ed25519 keys, unknown
    fields, and oversized data are refused.
    """
    config_path = _config_path(path)
    raw = _read_regular_file(config_path, MAX_CONFIG_BYTES,
                             "aggregate download config")

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise OutcomeValidationError(
                    "aggregate download config contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    except OutcomeValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OutcomeValidationError(
            "aggregate download config must be UTF-8 JSON") from exc
    if not isinstance(value, dict) or set(value) != _CONFIG_FIELDS:
        raise OutcomeValidationError(
            "aggregate download config has unknown or missing fields")
    if value.get("schema") != CONFIG_SCHEMA:
        raise OutcomeValidationError(
            "aggregate download config schema is unsupported")
    enabled = _boolean(value.get("enabled"), "enabled")
    organization_allowed = _boolean(
        value.get("organization_allowed"), "organization_allowed")
    categories_raw = value.get("allowed_workflow_categories")
    if (not isinstance(categories_raw, list)
            or any(not isinstance(item, str) for item in categories_raw)
            or len(categories_raw) != len(set(categories_raw))
            or not set(categories_raw).issubset(WORKFLOW_CATEGORIES)):
        raise OutcomeValidationError(
            "allowed_workflow_categories must be a unique supported list")
    config = AggregateDownloadConfig(
        enabled=enabled,
        organization_allowed=organization_allowed,
        trusted_public_keys=_load_keys(
            config_path.parent, value.get("trusted_public_keys"),
            "trusted_public_keys"),
        trusted_membership_public_keys=_load_keys(
            config_path.parent, value.get("trusted_membership_public_keys"),
            "trusted_membership_public_keys"),
        allowed_workflow_categories=frozenset(categories_raw),
    )
    # Validate keys and all core constraints before returning the facade.
    config.digest()
    return config


def _load_keys(base: Path, raw: Any, label: str) -> tuple[bytes, ...]:
    if not isinstance(raw, list) or len(raw) > MAX_KEYS_PER_ROLE:
        raise OutcomeValidationError(
            f"{label} must be a list of at most {MAX_KEYS_PER_ROLE} key paths")
    keys: list[bytes] = []
    fingerprints: set[str] = set()
    for index, item in enumerate(raw):
        if (not isinstance(item, str) or not item or len(item) > MAX_KEY_PATH_CHARS
                or item != item.strip() or "\x00" in item
                or any(ord(char) < 32 for char in item)):
            raise OutcomeValidationError(f"{label}[{index}] is not a valid path")
        key_path = Path(item).expanduser()
        if not key_path.is_absolute():
            key_path = base / key_path
        key_path = Path(os.path.abspath(key_path))
        pem = _read_regular_file(
            key_path, MAX_PUBLIC_KEY_BYTES, f"{label}[{index}]")
        if b"-----BEGIN PRIVATE KEY-----" in pem or b"PRIVATE KEY" in pem:
            raise OutcomeValidationError(
                f"{label}[{index}] must contain public key material only")
        if b"-----BEGIN PUBLIC KEY-----" not in pem:
            raise OutcomeValidationError(
                f"{label}[{index}] must contain a public PEM key")
        fingerprint = _public_key_id(pem)
        if fingerprint in fingerprints:
            raise OutcomeValidationError(f"{label} contains a duplicate public key")
        fingerprints.add(fingerprint)
        keys.append(pem)
    return tuple(keys)


def _config_path(path: str | os.PathLike[str]) -> Path:
    if not isinstance(path, (str, os.PathLike)):
        raise OutcomeValidationError("aggregate download config path is invalid")
    try:
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        resolved = Path(os.path.abspath(candidate))
    except (OSError, TypeError, ValueError) as exc:
        raise OutcomeValidationError(
            "aggregate download config must be a readable regular file") from exc
    return resolved


def _read_regular_file(path: Path, maximum: int, label: str) -> bytes:
    try:
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0))
    except (OSError, TypeError, ValueError) as exc:
        raise OutcomeValidationError(
            f"{label} must be a readable regular file") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > maximum:
            raise OutcomeValidationError(f"{label} is not a bounded regular file")
        chunks = bytearray()
        while len(chunks) <= maximum:
            block = os.read(descriptor, min(8192, maximum + 1 - len(chunks)))
            if not block:
                break
            chunks.extend(block)
        if len(chunks) > maximum:
            raise OutcomeValidationError(f"{label} exceeds its size limit")
        return bytes(chunks)
    except OSError as exc:
        raise OutcomeValidationError(f"{label} could not be read") from exc
    finally:
        os.close(descriptor)


def _boolean(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise OutcomeValidationError(f"{label} must be a boolean")
    return value


__all__ = [
    "CONFIG_SCHEMA", "MAX_CONFIG_BYTES", "MAX_KEYS_PER_ROLE",
    "MAX_PUBLIC_KEY_BYTES", "load_aggregate_download_config",
]
