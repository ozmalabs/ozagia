"""Portable offline packages for immutable expertise definitions.

Packages carry content, descriptive applicability and provenance references.
Their digest detects accidental corruption; it is not a signature or proof of
who authored the package. Import never activates expertise. The recipient must
review/evaluate it and explicitly activate it through :mod:`expertise`.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from .. import contracts as C
from . import records as R
from .errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from .expertise import (
    EXPERTISE_SCHEMA,
    MAX_CONTENT_CHARS,
    activate_expertise,
    define_expertise,
    project_expertise,
    revoke_expertise,
)
from .store import OutcomeStore

PACKAGE_SCHEMA = "ozagia.outcomes.expertise_package.v1"
PACKAGE_FORMAT_VERSION = 1
MAX_PACKAGE_BYTES = 32 * 1024
_REQUIRED_FEATURES = frozenset({
    "content_sha256", "provenance_refs", "applicability",
})
_PACKAGE_FIELDS = frozenset({
    "schema", "format_version", "compatibility", "source", "expertise",
    "package_sha256",
})


def export_expertise_package(
    store: OutcomeStore,
    intent_id: str,
    expertise_id: str,
    version: int,
) -> dict[str, Any]:
    """Export one journaled definition as a validated portable mapping."""
    intent = R.identifier(intent_id, "intent_id")
    identifier = R.identifier(expertise_id, "expertise_id")
    version_value = R.integer(version, "version", minimum=1)
    state = store.materialize()
    state.intent(intent)
    record = state.expertise_definitions.get((intent, identifier, version_value))
    if record is None:
        raise OutcomeNotFoundError("expertise definition does not exist")
    payload = record.payload
    package: dict[str, Any] = {
        "schema": PACKAGE_SCHEMA,
        "format_version": PACKAGE_FORMAT_VERSION,
        "compatibility": {
            "expertise_schema": EXPERTISE_SCHEMA,
            "required_features": sorted(_REQUIRED_FEATURES),
        },
        "source": {
            "intent_id": intent,
            "revision_hash": payload["revision_hash"],
            "definition_ref": record.record_id,
            "scope_ref": payload["scope_ref"],
        },
        "expertise": {
            "expertise_id": identifier,
            "version": version_value,
            "content": payload["content"],
            "content_sha256": payload["content_sha256"],
            "provenance_refs": list(payload["provenance_refs"]),
            "applicability": dict(payload["applicability"]),
        },
    }
    return _seal(package)


def serialize_expertise_package(package: Mapping[str, Any]) -> bytes:
    """Return canonical UTF-8 bytes after validating the package envelope."""
    normalized = validate_expertise_package(package)
    encoded = C.canonical_json(normalized).encode("utf-8")
    if len(encoded) > MAX_PACKAGE_BYTES:
        raise OutcomeValidationError("expertise package exceeds size limit")
    return encoded


def parse_expertise_package(data: bytes | str) -> dict[str, Any]:
    """Parse bounded package bytes and reject duplicate JSON object keys."""
    if isinstance(data, bytes):
        if len(data) > MAX_PACKAGE_BYTES:
            raise OutcomeValidationError("expertise package exceeds size limit")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise OutcomeValidationError("expertise package must be UTF-8") from exc
    elif isinstance(data, str):
        try:
            encoded_size = len(data.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise OutcomeValidationError(
                "expertise package text must contain valid Unicode") from exc
        if encoded_size > MAX_PACKAGE_BYTES:
            raise OutcomeValidationError("expertise package exceeds size limit")
        text = data
    else:
        raise OutcomeValidationError("expertise package data must be bytes or text")

    def pairs_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise OutcomeValidationError(
                    "expertise package contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(text, object_pairs_hook=pairs_no_duplicates)
    except OutcomeValidationError:
        raise
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise OutcomeValidationError("expertise package is not valid JSON") from exc
    return validate_expertise_package(value)


def validate_expertise_package(package: Any) -> dict[str, Any]:
    """Validate package schema, compatibility, content and envelope digest."""
    if not isinstance(package, Mapping) or set(package) != _PACKAGE_FIELDS:
        raise OutcomeValidationError("expertise package fields are invalid")
    value = R.canonical_payload(dict(package), "expertise package")
    if len(C.canonical_json(value).encode("utf-8")) > MAX_PACKAGE_BYTES:
        raise OutcomeValidationError("expertise package exceeds size limit")
    if value["schema"] != PACKAGE_SCHEMA:
        raise OutcomeValidationError("expertise package schema is unsupported")
    if value["format_version"] != PACKAGE_FORMAT_VERSION:
        raise OutcomeValidationError("expertise package format is unsupported")
    if not isinstance(value["format_version"], int) or isinstance(
            value["format_version"], bool):
        raise OutcomeValidationError("expertise package format is invalid")

    compatibility = value["compatibility"]
    if (not isinstance(compatibility, Mapping)
            or set(compatibility) != {"expertise_schema", "required_features"}
            or compatibility.get("expertise_schema") != EXPERTISE_SCHEMA):
        raise OutcomeValidationError(
            "expertise package requires an unsupported expertise schema")
    features = compatibility.get("required_features")
    if (not isinstance(features, list)
            or any(not isinstance(item, str) for item in features)
            or len(features) != len(set(features))
            or not _REQUIRED_FEATURES.issubset(features)):
        raise OutcomeValidationError(
            "expertise package feature requirements are invalid")
    if set(features) - _REQUIRED_FEATURES:
        raise OutcomeValidationError(
            "expertise package requires unsupported features")

    source = value["source"]
    if not isinstance(source, Mapping) or set(source) != {
            "intent_id", "revision_hash", "definition_ref", "scope_ref"}:
        raise OutcomeValidationError("expertise package source is invalid")
    source_value = {
        "intent_id": R.identifier(source.get("intent_id"), "source.intent_id"),
        "revision_hash": R._hash(source.get("revision_hash"),
                                 "source.revision_hash"),
        "definition_ref": R.ref(source.get("definition_ref"),
                                 "source.definition_ref"),
        "scope_ref": R.identifier(source.get("scope_ref"), "source.scope_ref"),
    }

    expertise = value["expertise"]
    if not isinstance(expertise, Mapping) or set(expertise) != {
            "expertise_id", "version", "content", "content_sha256",
            "provenance_refs", "applicability"}:
        raise OutcomeValidationError("expertise package definition is invalid")
    content = R.multiline_text(expertise.get("content"), "content",
                               limit=MAX_CONTENT_CHARS)
    content_digest = R._hash(expertise.get("content_sha256"),
                             "content_sha256")
    if hashlib.sha256(content.encode("utf-8")).hexdigest() != content_digest:
        raise OutcomeValidationError("expertise package content digest is invalid")
    refs = R.ref_list(expertise.get("provenance_refs"), "provenance_refs")
    applicability = R.canonical_payload(
        expertise.get("applicability"), "applicability")
    normalized = {
        "schema": PACKAGE_SCHEMA,
        "format_version": PACKAGE_FORMAT_VERSION,
        "compatibility": {
            "expertise_schema": EXPERTISE_SCHEMA,
            "required_features": sorted(_REQUIRED_FEATURES),
        },
        "source": source_value,
        "expertise": {
            "expertise_id": R.identifier(expertise.get("expertise_id"),
                                          "expertise.expertise_id"),
            "version": R.integer(expertise.get("version"),
                                 "expertise.version", minimum=1),
            "content": content,
            "content_sha256": content_digest,
            "provenance_refs": refs,
            "applicability": applicability,
        },
        "package_sha256": R._hash(value.get("package_sha256"),
                                  "package_sha256"),
    }
    expected = _package_digest(normalized)
    if normalized["package_sha256"] != expected:
        raise OutcomeValidationError("expertise package digest is invalid")
    return normalized


def import_expertise_package(
    store: OutcomeStore,
    intent_id: str,
    package: Mapping[str, Any],
    *,
    scope_ref: str,
    consumer_applicability: Mapping[str, Any] | None = None,
    expertise_id: str | None = None,
    version: int | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Import a package as inactive expertise without publisher authentication."""
    return _import_expertise_package(
        store, intent_id, package, scope_ref=scope_ref,
        consumer_applicability=consumer_applicability,
        expertise_id=expertise_id, version=version, actor=actor,
        publisher_key_id=None)


def import_signed_expertise_package(
    store: OutcomeStore,
    intent_id: str,
    package: Mapping[str, Any],
    *,
    signature: Mapping[str, Any],
    trusted_public_key_pem: bytes,
    scope_ref: str,
    consumer_applicability: Mapping[str, Any] | None = None,
    expertise_id: str | None = None,
    version: int | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Verify a pinned publisher signature, then import as inactive expertise."""
    from .expertise_package_signing import verify_expertise_package_signature

    verified = verify_expertise_package_signature(
        package, signature, trusted_public_key_pem)
    return _import_expertise_package(
        store, intent_id, package, scope_ref=scope_ref,
        consumer_applicability=consumer_applicability,
        expertise_id=expertise_id, version=version, actor=actor,
        publisher_key_id=verified["key_id"])


def _import_expertise_package(
    store: OutcomeStore,
    intent_id: str,
    package: Mapping[str, Any],
    *,
    scope_ref: str,
    consumer_applicability: Mapping[str, Any] | None,
    expertise_id: str | None,
    version: int | None,
    actor: str | None,
    publisher_key_id: str | None,
) -> dict[str, Any]:
    """Define a compatible package in the recipient journal, inactive.

    Every declared applicability key must be supported by the supplied
    recipient context. Scalar requirements must match; a package list requires
    every listed value to be present in the recipient's supported list. An
    empty applicability mapping is portable without an extra context argument.
    """
    normalized = validate_expertise_package(package)
    recipient = R.identifier(intent_id, "intent_id")
    scope = R.identifier(scope_ref, "scope_ref")
    state = store.materialize()
    intent = state.intent(recipient)
    allowed_scopes = {recipient}
    if intent.current_revision.project_ref:
        allowed_scopes.add(intent.current_revision.project_ref)
    allowed_scopes.update(
        item.payload.get("project_id")
        for item in state.project_links.values()
        if item.intent_id == recipient)
    allowed_scopes.update(
        item.project_ref for item in state.work.values()
        if item.intent_id == recipient and item.project_ref)
    if scope not in allowed_scopes:
        raise OutcomeStaleError(
            "recipient expertise scope is not linked to its intent")

    applicability = normalized["expertise"]["applicability"]
    _check_applicability(applicability, consumer_applicability)

    identifier = R.identifier(
        expertise_id or normalized["expertise"]["expertise_id"],
        "expertise_id")
    package_ref = f"expertise-package-sha256:{normalized['package_sha256']}"
    already_imported = next((
        item for item in project_expertise(store, recipient)
        if item["expertise_id"] == identifier
        and package_ref in item["provenance_refs"]
    ), None)
    if already_imported is not None:
        expertise = normalized["expertise"]
        publisher_ref = (None if publisher_key_id is None else
                         f"expertise-publisher-ed25519-sha256:{publisher_key_id}")
        if (already_imported["content_sha256"]
                != expertise["content_sha256"]
                or already_imported["scope_ref"] != scope
                or already_imported["applicability"] != applicability
                or (publisher_ref is not None
                    and publisher_ref not in already_imported["provenance_refs"])):
            raise OutcomeConflictError(
                "package reference conflicts with the existing definition")
        return {
            "schema": "ozagia.outcomes.expertise_package_import.v1",
            "intent_id": recipient,
            "expertise_id": identifier,
            "version": already_imported["version"],
            "definition_ref": already_imported["definition_ref"],
            "package_sha256": normalized["package_sha256"],
            "active": already_imported["active"],
            "duplicate": True,
            "provenance_refs": already_imported["provenance_refs"],
        }
    existing_versions = [
        record.payload["version"]
        for (owner, found_id, _), record in state.expertise_definitions.items()
        if owner == recipient and found_id == identifier
    ]
    next_version = max(existing_versions, default=0) + 1
    target_version = (next_version if version is None else
                      R.integer(version, "version", minimum=1))
    if target_version != next_version:
        raise OutcomeStaleError(
            f"recipient expertise version must be {next_version}")

    expertise = normalized["expertise"]
    provenance = list(expertise["provenance_refs"])
    provenance.extend((
        package_ref,
        f"expertise-source:{normalized['source']['intent_id']}:{normalized['source']['definition_ref']}",
        f"expertise-source-revision:{normalized['source']['revision_hash']}",
    ))
    if publisher_key_id is not None:
        provenance.append(
            f"expertise-publisher-ed25519-sha256:{publisher_key_id}")
    definition = define_expertise(
        store, recipient, identifier, target_version, expertise["content"],
        scope_ref=scope,
        provenance_refs=provenance,
        applicability=applicability,
        actor=actor,
    )
    projected = next(item for item in project_expertise(store, recipient)
                     if item["expertise_id"] == identifier
                     and item["version"] == target_version)
    return {
        "schema": "ozagia.outcomes.expertise_package_import.v1",
        "intent_id": recipient,
        "expertise_id": identifier,
        "version": target_version,
        "definition_ref": definition["event_ref"],
        "package_sha256": normalized["package_sha256"],
        "active": projected["active"],
        "duplicate": bool(definition.get("duplicate")),
        "provenance_refs": projected["provenance_refs"],
    }


def _check_applicability(
    applicability: Mapping[str, Any],
    consumer: Mapping[str, Any] | None,
) -> None:
    if not applicability:
        return
    if not isinstance(consumer, Mapping):
        raise OutcomeStaleError(
            "recipient applicability context is required for this package")
    for key, required in applicability.items():
        if key not in consumer:
            raise OutcomeStaleError(
                f"recipient does not declare applicability field {key!r}")
        supported = consumer[key]
        if isinstance(required, list):
            if (not all(isinstance(item, (str, int, bool)) for item in required)
                    or not isinstance(supported, Sequence)
                    or isinstance(supported, (str, bytes))
                    or not all(isinstance(item, (str, int, bool))
                               for item in supported)
                    or any(not any(type(candidate) is type(item)
                                   and candidate == item
                                   for candidate in supported)
                           for item in required)):
                raise OutcomeStaleError(
                    f"recipient is incompatible with applicability {key!r}")
        elif type(required) is not type(supported) or required != supported:
            raise OutcomeStaleError(
                f"recipient is incompatible with applicability {key!r}")


def _seal(package: Mapping[str, Any]) -> dict[str, Any]:
    normalized = R.canonical_payload(dict(package), "expertise package")
    sealed = {**normalized, "package_sha256": _package_digest(normalized)}
    return validate_expertise_package(sealed)


def _package_digest(package: Mapping[str, Any]) -> str:
    body = {key: value for key, value in package.items()
            if key != "package_sha256"}
    return hashlib.sha256(C.canonical_json(body).encode("utf-8")).hexdigest()


__all__ = [
    "PACKAGE_SCHEMA", "export_expertise_package", "import_expertise_package",
    "import_signed_expertise_package", "parse_expertise_package", "serialize_expertise_package",
    "validate_expertise_package", "activate_expertise", "revoke_expertise",
]
