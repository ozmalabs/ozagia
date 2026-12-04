"""Bounded read-only fetch for signed portable expertise packages.

The fetched public key is treated as untrusted metadata and must match the
recipient's locally pinned Ed25519 key. Fetching never activates expertise.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping
from typing import Any

from ozagia.core.outcomes.errors import OutcomeValidationError
from ozagia.core.outcomes.expertise_package import (
    MAX_PACKAGE_BYTES,
    parse_expertise_package,
)
from ozagia.core.outcomes.expertise_package_signing import (
    MAX_SIGNATURE_BYTES,
    parse_expertise_package_signature,
    verify_expertise_package_signature,
)

MAX_RESPONSE_BYTES = 64 * 1024
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_RESPONSE_FIELDS = frozenset({
    "package_b64", "signature_b64", "public_key_b64", "sha256",
})
_API_PREFIX = "/api/v1/expertise/"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _object_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise OutcomeValidationError(
                "expertise fetch response contains duplicate JSON keys")
        result[key] = value
    return result


def _host_allowlist(values: Iterable[str]) -> frozenset[str]:
    if isinstance(values, (str, bytes)):
        raise OutcomeValidationError("allowed_hosts must be a collection of exact hostnames")
    try:
        hosts = tuple(values)
    except TypeError as exc:
        raise OutcomeValidationError("allowed_hosts must be a collection") from exc
    if (not hosts or any(not isinstance(host, str) or not host
                         or host != host.strip() or "/" in host
                         or "*" in host for host in hosts)):
        raise OutcomeValidationError("allowed_hosts must contain exact hostnames")
    normalized = frozenset(host.lower().rstrip(".") for host in hosts)
    if len(normalized) != len(hosts):
        raise OutcomeValidationError("allowed_hosts contains duplicate hostnames")
    return normalized


def _validate_url(
        url: str, expertise_id: str, version: int, allowed_hosts: Iterable[str],
        *, allow_http_loopback: bool) -> urllib.parse.SplitResult:
    hosts = _host_allowlist(allowed_hosts)
    if not isinstance(url, str) or len(url) > 2048:
        raise OutcomeValidationError("expertise package URL is invalid")
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise OutcomeValidationError("expertise package URL is invalid") from exc
    if (parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or not host):
        raise OutcomeValidationError("expertise package URL components are invalid")
    host = host.lower().rstrip(".")
    if host not in hosts:
        raise OutcomeValidationError("expertise package URL host is not allowlisted")
    loopback = host == "localhost"
    try:
        loopback = loopback or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if parsed.scheme == "https":
        if port not in {None, 443}:
            raise OutcomeValidationError("expertise package URL port is not allowed")
    elif not (parsed.scheme == "http" and loopback and allow_http_loopback
              and port is not None):
        raise OutcomeValidationError(
            "expertise package fetch requires HTTPS; HTTP is test-only for loopback")

    escaped_id = urllib.parse.quote(expertise_id, safe="")
    expected_path = f"{_API_PREFIX}{escaped_id}/{version}"
    if parsed.path != expected_path:
        raise OutcomeValidationError(
            "expertise package URL path does not match the pinned ID and version")
    return parsed


def _public_key_bytes(pem: bytes) -> bytes:
    if not isinstance(pem, bytes) or not pem or len(pem) > MAX_PACKAGE_BYTES:
        raise OutcomeValidationError("trusted publisher key is invalid or too large")
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )
    except ImportError:
        raise OutcomeValidationError(
            "expertise package fetch needs the optional cryptography dependency; "
            "install ozagia[outcomes-signing]") from None
    try:
        key = serialization.load_pem_public_key(pem)
    except (TypeError, ValueError) as exc:
        raise OutcomeValidationError("trusted publisher key must be PEM") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise OutcomeValidationError("trusted publisher key must use Ed25519")
    return key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def fetch_signed_expertise_package(
        url: str, *, expertise_id: str, version: int,
        allowed_hosts: Iterable[str], trusted_public_key_pem: bytes,
        expected_sha256: str | None = None, timeout_s: float = 10.0,
        allow_http_loopback: bool = False) -> dict[str, Any]:
    """Fetch and verify one exact signed expertise version without importing it.

    ``allowed_hosts`` is an exact hostname allowlist. HTTPS is mandatory except
    for explicitly enabled loopback HTTP, intended only for local tests. The
    endpoint is fixed to ``/api/v1/expertise/{id}/{version}``; redirects and
    response bodies over 64 KiB are refused.
    """
    if not isinstance(expertise_id, str) or not expertise_id:
        raise OutcomeValidationError("expertise_id is required")
    if (isinstance(version, bool) or not isinstance(version, int)
            or version < 1):
        raise OutcomeValidationError("expertise version must be positive")
    if (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
            or not 0 < timeout_s <= 30):
        raise OutcomeValidationError("timeout_s must be in (0, 30]")
    if expected_sha256 is not None and not _SHA256_RE.fullmatch(expected_sha256):
        raise OutcomeValidationError("expected_sha256 must be lowercase SHA-256")

    parsed = _validate_url(
        url, expertise_id, version, allowed_hosts,
        allow_http_loopback=allow_http_loopback)
    pinned_key_bytes = _public_key_bytes(trusted_public_key_pem)
    request = urllib.request.Request(
        urllib.parse.urlunsplit(parsed),
        headers={"Accept": "application/json", "User-Agent": "ozagia-expertise-fetch/1"},
        method="GET",
    )
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        response = opener.open(request, timeout=float(timeout_s))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OutcomeValidationError(
            "expertise package fetch failed or was redirected") from exc
    try:
        if getattr(response, "status", None) != 200:
            raise OutcomeValidationError("expertise package endpoint did not return 200")
        if response.headers.get_content_type() != "application/json":
            raise OutcomeValidationError("expertise package response is not JSON")
        length = response.headers.get("Content-Length")
        if length is not None:
            try:
                content_length = int(length)
            except ValueError as exc:
                raise OutcomeValidationError(
                    "expertise package response length is invalid") from exc
            if content_length < 0 or content_length > MAX_RESPONSE_BYTES:
                raise OutcomeValidationError("expertise package response is too large")
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, TimeoutError) as exc:
        raise OutcomeValidationError("expertise package response could not be read") from exc
    finally:
        response.close()
    if len(raw) > MAX_RESPONSE_BYTES:
        raise OutcomeValidationError("expertise package response is too large")
    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_object_no_duplicates)
    except OutcomeValidationError:
        raise
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise OutcomeValidationError("expertise package response is invalid JSON") from exc
    if not isinstance(envelope, Mapping) or set(envelope) != _RESPONSE_FIELDS:
        raise OutcomeValidationError("expertise package response fields are invalid")

    def decode(name: str, maximum: int) -> bytes:
        encoded = envelope[name]
        if not isinstance(encoded, str) or len(encoded) > ((maximum + 2) // 3) * 4:
            raise OutcomeValidationError(f"expertise package {name} is invalid or too large")
        try:
            value = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise OutcomeValidationError(f"expertise package {name} is invalid") from exc
        if len(value) > maximum:
            raise OutcomeValidationError(f"expertise package {name} is too large")
        return value

    package_bytes = decode("package_b64", MAX_PACKAGE_BYTES)
    signature_bytes = decode("signature_b64", MAX_SIGNATURE_BYTES)
    fetched_key_pem = decode("public_key_b64", MAX_PACKAGE_BYTES)
    if _public_key_bytes(fetched_key_pem) != pinned_key_bytes:
        raise OutcomeValidationError(
            "expertise package publisher key differs from the locally pinned key")
    package = parse_expertise_package(package_bytes)
    signature = parse_expertise_package_signature(signature_bytes)
    digest = envelope["sha256"]
    if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
        raise OutcomeValidationError("expertise package response digest is invalid")
    if package["package_sha256"] != digest:
        raise OutcomeValidationError("expertise package response digest does not match")
    if expected_sha256 is not None and digest != expected_sha256:
        raise OutcomeValidationError("expertise package digest differs from the pinned digest")
    definition = package["expertise"]
    if (definition["expertise_id"] != expertise_id
            or definition["version"] != version):
        raise OutcomeValidationError(
            "expertise package content does not match the pinned ID and version")
    verified = verify_expertise_package_signature(
        package, signature, trusted_public_key_pem)
    return {
        "package": package,
        "signature": signature,
        "package_sha256": digest,
        "publisher_key_id": verified["key_id"],
    }


__all__ = ["MAX_RESPONSE_BYTES", "fetch_signed_expertise_package"]
