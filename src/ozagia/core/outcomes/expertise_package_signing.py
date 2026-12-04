"""Detached Ed25519 signatures for offline expertise packages.

The trust decision is explicit: verification succeeds only for the exact
public key supplied by the recipient. Signatures and keys never enter the
outcomes journal, and signing has no network or activation behavior.
"""
from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .. import contracts as C
from . import records as R
from .errors import OutcomeValidationError
from .expertise_package import (
    MAX_PACKAGE_BYTES,
    validate_expertise_package,
)

SIGNATURE_SCHEMA = "ozagia.outcomes.expertise_package_signature.v1"
MAX_SIGNATURE_BYTES = 4096
_SIGNATURE_FIELDS = frozenset({
    "schema", "algorithm", "key_id", "package_sha256", "signature",
})
_DOMAIN = b"ozagia.expertise.package.signature.v1\0"


def _crypto():
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError:
        raise OutcomeValidationError(
            "expertise package signing needs the optional cryptography "
            "dependency; install ozagia[outcomes-signing]") from None
    return (InvalidSignature, UnsupportedAlgorithm, serialization,
            Ed25519PrivateKey, Ed25519PublicKey)


def _message(package_sha256: str) -> bytes:
    return _DOMAIN + bytes.fromhex(package_sha256)


def sign_expertise_package(
    package: Mapping[str, Any], private_key_pem: bytes,
) -> dict[str, str]:
    """Sign one validated package, returning a detached JSON sidecar."""
    normalized = validate_expertise_package(package)
    if not isinstance(private_key_pem, bytes) or len(private_key_pem) > MAX_PACKAGE_BYTES:
        raise OutcomeValidationError("private key input is invalid or too large")
    _, unsupported_algorithm, serialization, private_type, _ = _crypto()
    try:
        key = serialization.load_pem_private_key(private_key_pem, password=None)
    except (TypeError, ValueError, unsupported_algorithm) as exc:
        raise OutcomeValidationError("private key must be an unencrypted PEM key") from exc
    if not isinstance(key, private_type):
        raise OutcomeValidationError("private key must use Ed25519")
    raw_public = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    key_id = hashlib.sha256(raw_public).hexdigest()
    digest = normalized["package_sha256"]
    signature = key.sign(_message(digest))
    envelope = {
        "schema": SIGNATURE_SCHEMA,
        "algorithm": "Ed25519",
        "key_id": key_id,
        "package_sha256": digest,
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    if len(C.canonical_json(envelope).encode("utf-8")) > MAX_SIGNATURE_BYTES:
        raise OutcomeValidationError("expertise signature exceeds size limit")
    return envelope


def parse_expertise_package_signature(data: bytes | str) -> dict[str, Any]:
    """Parse a bounded sidecar, rejecting duplicate JSON object keys."""
    if isinstance(data, bytes):
        if len(data) > MAX_SIGNATURE_BYTES:
            raise OutcomeValidationError("expertise signature exceeds size limit")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise OutcomeValidationError("expertise signature must be UTF-8") from exc
    elif isinstance(data, str):
        try:
            size = len(data.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise OutcomeValidationError("expertise signature text is invalid") from exc
        if size > MAX_SIGNATURE_BYTES:
            raise OutcomeValidationError("expertise signature exceeds size limit")
        text = data
    else:
        raise OutcomeValidationError("expertise signature must be bytes or text")

    def pairs_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise OutcomeValidationError(
                    "expertise signature contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(text, object_pairs_hook=pairs_no_duplicates)
    except OutcomeValidationError:
        raise
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise OutcomeValidationError("expertise signature is not valid JSON") from exc
    if not isinstance(value, dict) or set(value) != _SIGNATURE_FIELDS:
        raise OutcomeValidationError("expertise signature fields are invalid")
    if len(C.canonical_json(value).encode("utf-8")) > MAX_SIGNATURE_BYTES:
        raise OutcomeValidationError("expertise signature exceeds size limit")
    return value


def verify_expertise_package_signature(
    package: Mapping[str, Any], signature: Mapping[str, Any],
    trusted_public_key_pem: bytes,
) -> dict[str, str]:
    """Verify a sidecar against an explicitly pinned Ed25519 public key."""
    normalized = validate_expertise_package(package)
    if (not isinstance(signature, Mapping)
            or set(signature) != _SIGNATURE_FIELDS):
        raise OutcomeValidationError("expertise signature fields are invalid")
    envelope = R.canonical_payload(dict(signature), "expertise signature")
    if envelope["schema"] != SIGNATURE_SCHEMA or envelope["algorithm"] != "Ed25519":
        raise OutcomeValidationError("expertise signature schema or algorithm is unsupported")
    key_id = _digest(envelope.get("key_id"), "key_id")
    digest = _digest(envelope.get("package_sha256"), "package_sha256")
    if digest != normalized["package_sha256"]:
        raise OutcomeValidationError("expertise signature is for a different package")
    encoded_signature = envelope.get("signature")
    if not isinstance(encoded_signature, str) or len(encoded_signature) > 256:
        raise OutcomeValidationError("expertise signature encoding is invalid")
    try:
        signature_bytes = base64.b64decode(encoded_signature, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise OutcomeValidationError("expertise signature encoding is invalid") from exc
    if len(signature_bytes) != 64:
        raise OutcomeValidationError("expertise signature length is invalid")
    if not isinstance(trusted_public_key_pem, bytes) or len(trusted_public_key_pem) > MAX_PACKAGE_BYTES:
        raise OutcomeValidationError("trusted public key input is invalid or too large")
    InvalidSignature, unsupported_algorithm, serialization, _, public_type = _crypto()
    try:
        public_key = serialization.load_pem_public_key(trusted_public_key_pem)
    except (TypeError, ValueError, unsupported_algorithm) as exc:
        raise OutcomeValidationError("trusted public key must be PEM") from exc
    if not isinstance(public_key, public_type):
        raise OutcomeValidationError("trusted public key must use Ed25519")
    raw_public = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    if hashlib.sha256(raw_public).hexdigest() != key_id:
        raise OutcomeValidationError("expertise signer is not the pinned public key")
    try:
        public_key.verify(signature_bytes, _message(digest))
    except InvalidSignature as exc:
        raise OutcomeValidationError("expertise package signature is invalid") from exc
    return {"key_id": key_id, "package_sha256": digest}


def _digest(value: Any, field: str) -> str:
    if (not isinstance(value, str) or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)):
        raise OutcomeValidationError(f"expertise signature {field} is invalid")
    return value


__all__ = [
    "MAX_SIGNATURE_BYTES", "SIGNATURE_SCHEMA",
    "parse_expertise_package_signature", "sign_expertise_package",
    "verify_expertise_package_signature",
]
