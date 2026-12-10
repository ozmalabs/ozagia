"""WebAuthn security keys for Physical gate assurance on the signed-in console.

A person registers one or more WebAuthn credentials on the account page. A
Physical decision, evidence record or policy change then needs an assertion:
the authenticator signs a challenge that is derived from the binding digest of
that exact request and a server nonce. Ozagia does not restrict the kind of
authenticator (roaming key or platform); it requires user verification.

``cryptography`` is the one third-party library involved. It is imported
inside this module's functions only, so the core still imports without it.
When it is missing, Physical is reported unavailable and refused. It is never
downgraded to a weaker level.

Attestation is requested as ``none``. A registration that carries another
attestation format is accepted without checking its attestation statement,
because Ozagia does not restrict authenticator types. The credential's public
key, the relying party, the origin and user verification are still checked.
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import tempfile
import threading
import urllib.parse
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from ozagia.config import state_path
from ozagia.core import cbor

SCHEMA = "ozagia.webauthn.v1"
STORE_NAME = "webauthn.json"
# The most security keys one principal may register.
MAX_CREDENTIALS = 16
# A challenge and a ceremony timeout, as the WebAuthn options carry them.
CEREMONY_TIMEOUT_MS = 300_000
DEFAULT_LABEL = "Security key"
PHYSICAL_PURPOSE = b"ozagia-physical-v1"
# COSE algorithm identifiers, and the names used in the store.
ALGORITHMS = {-7: "ES256", -8: "EdDSA", -257: "RS256"}
FLAG_UP = 0x01
FLAG_UV = 0x04
FLAG_AT = 0x40
FLAG_ED = 0x80
MAX_STORE_BYTES = 1024 * 1024
# WebAuthn caps credential ids at 1023 bytes; COSE keys here are far smaller.
MAX_CREDENTIAL_ID_BYTES = 1023
MAX_PUBLIC_KEY_BYTES = 2048
_B64 = re.compile(r"^[A-Za-z0-9_-]*$")
_LABEL = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_TRANSPORT = re.compile(r"^[a-z-]{1,32}$")
_THREAD_LOCK = threading.RLock()


class WebAuthnError(Exception):
    """A check failed. ``code`` is stable and safe to show; the message carries no secrets."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class WebAuthnUnavailable(WebAuthnError):
    """Physical cannot be offered here: the library is missing or there is no https origin."""


class WebAuthnStoreError(WebAuthnError):
    """The credential store cannot be read or written, so Physical is paused."""


def _crypto() -> SimpleNamespace:
    """Import the cryptography pieces this module uses, or report that they are missing."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
    except ImportError:
        raise WebAuthnUnavailable(
            "physical_unavailable",
            "Physical approval needs the optional 'site' extra on this server "
            "(pip install 'ozagia[site]'); nothing was recorded.") from None
    return SimpleNamespace(InvalidSignature=InvalidSignature, hashes=hashes, ec=ec,
                           ed25519=ed25519, padding=padding, rsa=rsa)


def crypto_available() -> bool:
    """Whether the signature library imports. Checked on each call, never cached."""
    try:
        _crypto()
    except WebAuthnUnavailable:
        return False
    return True


def availability(public_origin: str | None) -> tuple[str, str] | None:
    """Why Physical cannot be offered on this console (a code and a message), or None."""
    try:
        _crypto()
        relying_party(public_origin)
    except WebAuthnUnavailable as exc:
        return exc.code, exc.message
    return None


@dataclass(frozen=True)
class RelyingParty:
    """The WebAuthn relying party: the public host, and the exact origin a ceremony signs."""

    id: str
    origin: str


def relying_party(public_origin: str | None) -> RelyingParty:
    """The relying party for the console's public origin, or why there is none.

    WebAuthn needs a secure context, so the origin must be https, or loopback
    http for local testing.
    """
    if not public_origin:
        raise WebAuthnUnavailable("physical_origin_unavailable",
                                  "Physical approval needs the console's public https address (--public-url).")
    parts = urllib.parse.urlsplit(public_origin)
    host = parts.hostname or ""
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username or parts.password:
        raise WebAuthnUnavailable("physical_origin_unavailable", "the public address is not a plain origin")
    if parts.scheme == "https" or (parts.scheme == "http" and _loopback(host)):
        return RelyingParty(id=host, origin=f"{parts.scheme}://{parts.netloc}".lower())
    raise WebAuthnUnavailable("physical_origin_unavailable",
                              "Physical approval needs the console's public address to be https.")


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def new_challenge() -> bytes:
    return secrets.token_bytes(32)


def physical_challenge(binding_digest: str, nonce: bytes) -> bytes:
    """The challenge a Physical assertion signs: it names the binding and a server nonce."""
    return hashlib.sha256(PHYSICAL_PURPOSE + bytes.fromhex(binding_digest) + nonce).digest()


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(value: Any, label: str = "value") -> bytes:
    """Strict base64url without padding. Anything else is malformed."""
    if not isinstance(value, str) or not value or not _B64.fullmatch(value) or len(value) % 4 == 1:
        raise WebAuthnError("webauthn_malformed", f"{label} is not base64url")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, binascii.Error):
        raise WebAuthnError("webauthn_malformed", f"{label} is not base64url") from None


def _exact_keys(payload: Any, required: set[str], optional: frozenset[str], label: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or not required <= set(payload) or set(payload) - required - optional:
        raise WebAuthnError("webauthn_malformed", f"the {label} has fields this console does not accept")
    return payload


def _credential_id(payload: dict[str, Any]) -> bytes:
    raw = b64d(payload.get("rawId"), "rawId")
    if payload.get("id") != b64e(raw):
        raise WebAuthnError("webauthn_malformed", "the credential id and its raw id differ")
    return raw


def _client_data(raw: bytes, *, kind: str, challenge: bytes, rp: RelyingParty) -> None:
    """The browser's signed ceremony data: its type, challenge and origin."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise WebAuthnError("webauthn_client_data", "the browser's client data is not JSON") from None
    if not isinstance(data, dict):
        raise WebAuthnError("webauthn_client_data", "the browser's client data is not an object")
    if data.get("type") != kind:
        raise WebAuthnError("webauthn_type", f"the browser signed a different ceremony, not {kind}")
    claimed = data.get("challenge")
    if not isinstance(claimed, str) or not hmac.compare_digest(claimed.encode(), b64e(challenge).encode()):
        raise WebAuthnError("webauthn_challenge", "the signed challenge is not the one this request issued")
    if data.get("origin") != rp.origin:
        raise WebAuthnError("webauthn_origin", "the signed origin is not this site's public origin")
    if data.get("crossOrigin") is True:
        # The ceremony ran in a frame embedded by another site.
        raise WebAuthnError("webauthn_origin", "the security key was used from inside another site's frame")


@dataclass(frozen=True)
class AuthData:
    rp_id_hash: bytes
    flags: int
    sign_count: int
    credential_id: bytes | None
    cose_key: bytes | None


def parse_authenticator_data(data: bytes) -> AuthData:
    """Split authenticatorData (WebAuthn section 6.1). Trailing bytes are malformed."""
    if len(data) < 37:
        raise WebAuthnError("webauthn_malformed", "authenticator data is too short")
    flags = data[32]
    sign_count = int.from_bytes(data[33:37], "big")
    pos = 37
    credential_id = cose = None
    if flags & FLAG_AT:
        if len(data) < pos + 18:
            raise WebAuthnError("webauthn_malformed", "attested credential data is truncated")
        id_length = int.from_bytes(data[pos + 16:pos + 18], "big")
        pos += 18
        if id_length == 0 or len(data) < pos + id_length:
            raise WebAuthnError("webauthn_malformed", "attested credential id is truncated")
        if id_length > MAX_CREDENTIAL_ID_BYTES:
            raise WebAuthnError("webauthn_malformed", "the credential id is longer than WebAuthn allows")
        credential_id = data[pos:pos + id_length]
        pos += id_length
        try:
            key, used = cbor.decode_prefix(data[pos:])
        except cbor.CBORError:
            raise WebAuthnError("webauthn_malformed", "the credential public key is not CBOR") from None
        if not isinstance(key, dict):
            raise WebAuthnError("webauthn_malformed", "the credential public key is not a COSE key")
        cose = data[pos:pos + used]
        if len(cose) > MAX_PUBLIC_KEY_BYTES:
            raise WebAuthnError("webauthn_malformed", "the credential public key is too large")
        pos += used
    if flags & FLAG_ED:
        try:
            extensions, used = cbor.decode_prefix(data[pos:])
        except cbor.CBORError:
            raise WebAuthnError("webauthn_malformed", "authenticator extensions are not CBOR") from None
        if not isinstance(extensions, dict):
            raise WebAuthnError("webauthn_malformed", "authenticator extensions are not a map")
        pos += used
    if pos != len(data):
        raise WebAuthnError("webauthn_malformed", "authenticator data has trailing bytes")
    return AuthData(rp_id_hash=bytes(data[:32]), flags=flags, sign_count=sign_count,
                    credential_id=credential_id, cose_key=cose)


MIN_RSA_BITS = 2048


def _flags_and_hash(auth: AuthData, rp: RelyingParty, *, attested: bool) -> None:
    if not hmac.compare_digest(auth.rp_id_hash, hashlib.sha256(rp.id.encode()).digest()):
        raise WebAuthnError("webauthn_rp_id", "the authenticator signed for a different site")
    if not auth.flags & FLAG_UP:
        raise WebAuthnError("webauthn_user_presence", "the security key did not record a touch")
    if not auth.flags & FLAG_UV:
        raise WebAuthnError("webauthn_user_verification",
                            "the security key did not verify you (a PIN, fingerprint or similar is needed)")
    if attested and not auth.flags & FLAG_AT:
        raise WebAuthnError("webauthn_attestation", "the registration carries no credential data")


def cose_key(cose: bytes | None) -> tuple[str, Any]:
    """The algorithm name and the public key object for a COSE_Key in an accepted algorithm."""
    crypto = _crypto()
    if cose is None:
        raise WebAuthnError("webauthn_malformed", "no credential public key")
    try:
        key = cbor.decode(cose)
    except cbor.CBORError:
        raise WebAuthnError("webauthn_malformed", "the credential public key is not CBOR") from None
    if not isinstance(key, dict):
        raise WebAuthnError("webauthn_malformed", "the credential public key is not a COSE key")
    alg = key.get(3)
    if not isinstance(alg, int) or isinstance(alg, bool) or alg not in ALGORITHMS:
        raise WebAuthnError("webauthn_algorithm",
                            "this security key's signature algorithm is not supported (ES256, EdDSA or RS256)")

    def number(label: int) -> bytes:
        value = key.get(label)
        if not isinstance(value, bytes):
            raise WebAuthnError("webauthn_malformed", "the credential public key is incomplete")
        return value

    try:
        if alg == -7:
            x, y = number(-2), number(-3)
            if key.get(1) != 2 or key.get(-1) != 1 or len(x) != 32 or len(y) != 32:
                raise WebAuthnError("webauthn_malformed", "the P-256 key is malformed")
            public = crypto.ec.EllipticCurvePublicNumbers(
                int.from_bytes(x, "big"), int.from_bytes(y, "big"), crypto.ec.SECP256R1()).public_key()
        elif alg == -8:
            x = number(-2)
            if key.get(1) != 1 or key.get(-1) != 6 or len(x) != 32:
                raise WebAuthnError("webauthn_malformed", "the Ed25519 key is malformed")
            public = crypto.ed25519.Ed25519PublicKey.from_public_bytes(x)
        else:
            n, e = number(-1), number(-2)
            if key.get(1) != 3:
                raise WebAuthnError("webauthn_malformed", "the RSA key is malformed")
            if int.from_bytes(n, "big").bit_length() < MIN_RSA_BITS:
                raise WebAuthnError("webauthn_algorithm",
                                    f"RSA security keys need at least {MIN_RSA_BITS} bits")
            public = crypto.rsa.RSAPublicNumbers(
                int.from_bytes(e, "big"), int.from_bytes(n, "big")).public_key()
    except (ValueError, TypeError):
        raise WebAuthnError("webauthn_malformed", "the credential public key is not a valid key") from None
    return ALGORITHMS[alg], public


def _verify_signature(alg: str, key: Any, signature: bytes, message: bytes) -> None:
    crypto = _crypto()
    try:
        if alg == "ES256":
            key.verify(signature, message, crypto.ec.ECDSA(crypto.hashes.SHA256()))
        elif alg == "EdDSA":
            key.verify(signature, message)
        else:
            key.verify(signature, message, crypto.padding.PKCS1v15(), crypto.hashes.SHA256())
    except (crypto.InvalidSignature, ValueError, TypeError):
        raise WebAuthnError("webauthn_signature", "the signature does not verify with this security key") from None


def _transports(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 8 or not all(
            isinstance(item, str) and _TRANSPORT.fullmatch(item) for item in value):
        raise WebAuthnError("webauthn_malformed", "the transports are not a short list of names")
    return sorted(set(value))


def verify_registration(payload: Any, *, rp: RelyingParty, challenge: bytes) -> dict[str, Any]:
    """Check a navigator.credentials.create() result and return the record to store."""
    payload = _exact_keys(payload, {"id", "rawId", "response"}, frozenset({"label"}), "registration")
    response = _exact_keys(payload["response"], {"clientDataJSON", "attestationObject"},
                           frozenset({"transports"}), "registration response")
    credential_id = _credential_id(payload)
    _client_data(b64d(response["clientDataJSON"], "clientDataJSON"),
                 kind="webauthn.create", challenge=challenge, rp=rp)
    try:
        attestation = cbor.decode(b64d(response["attestationObject"], "attestationObject"))
    except cbor.CBORError:
        raise WebAuthnError("webauthn_malformed", "the attestation object is not CBOR") from None
    if (not isinstance(attestation, dict) or not isinstance(attestation.get("fmt"), str)
            or not isinstance(attestation.get("attStmt"), dict)
            or not isinstance(attestation.get("authData"), bytes)):
        raise WebAuthnError("webauthn_malformed", "the attestation object has the wrong shape")
    if attestation["fmt"] == "none" and attestation["attStmt"]:
        raise WebAuthnError("webauthn_attestation", "a 'none' attestation carries a statement")
    auth = parse_authenticator_data(attestation["authData"])
    _flags_and_hash(auth, rp, attested=True)
    if auth.credential_id != credential_id:
        raise WebAuthnError("webauthn_attestation", "the attested credential id differs from the one returned")
    alg, _ = cose_key(auth.cose_key)
    return {"credential_id": b64e(credential_id), "public_key": b64e(auth.cose_key or b""),
            "alg": alg, "sign_count": auth.sign_count, "transports": _transports(response.get("transports"))}


def verify_assertion(payload: Any, *, rp: RelyingParty, challenge: bytes,
                     record: dict[str, Any], user_handle: bytes) -> int:
    """Check a navigator.credentials.get() result for one stored credential; return its new sign count."""
    payload = _exact_keys(payload, {"id", "rawId", "response"}, frozenset(), "assertion")
    response = _exact_keys(payload["response"], {"clientDataJSON", "authenticatorData", "signature"},
                           frozenset({"userHandle"}), "assertion response")
    raw_id = _credential_id(payload)
    if payload["id"] != record["credential_id"] or raw_id != b64d(record["credential_id"], "credential id"):
        raise WebAuthnError("webauthn_credential", "this security key is not registered for this account")
    client_raw = b64d(response["clientDataJSON"], "clientDataJSON")
    _client_data(client_raw, kind="webauthn.get", challenge=challenge, rp=rp)
    auth_raw = b64d(response["authenticatorData"], "authenticatorData")
    auth = parse_authenticator_data(auth_raw)
    _flags_and_hash(auth, rp, attested=False)
    alg, key = cose_key(b64d(record["public_key"], "public key"))
    signature = b64d(response["signature"], "signature")
    _verify_signature(alg, key, signature, auth_raw + hashlib.sha256(client_raw).digest())
    handle = response.get("userHandle")
    if handle not in (None, "") and not hmac.compare_digest(b64d(handle, "userHandle"), user_handle):
        raise WebAuthnError("webauthn_user_handle", "the security key belongs to a different account")
    stored = int(record["sign_count"])
    if (stored or auth.sign_count) and auth.sign_count <= stored:
        raise WebAuthnError("webauthn_sign_count",
                            "the security key's counter did not advance, so it may be a copy; "
                            "remove it and register it again")
    return auth.sign_count


def registration_options(*, rp: RelyingParty, user_id: bytes, user_name: str, display_name: str,
                         exclude: list[str], challenge: bytes) -> dict[str, Any]:
    """PublicKeyCredentialCreationOptions for navigator.credentials.create()."""
    return {
        "rp": {"id": rp.id, "name": "Ozagia"},
        "user": {"id": b64e(user_id), "name": user_name, "displayName": display_name},
        "challenge": b64e(challenge),
        "pubKeyCredParams": [{"type": "public-key", "alg": alg} for alg in ALGORITHMS],
        "timeout": CEREMONY_TIMEOUT_MS,
        "excludeCredentials": [{"type": "public-key", "id": cid} for cid in exclude],
        "authenticatorSelection": {"userVerification": "required", "residentKey": "discouraged"},
        "attestation": "none",
    }


def assertion_options(*, rp: RelyingParty, allow: list[dict[str, Any]], challenge: bytes) -> dict[str, Any]:
    """PublicKeyCredentialRequestOptions for navigator.credentials.get()."""
    return {
        "challenge": b64e(challenge),
        "timeout": CEREMONY_TIMEOUT_MS,
        "rpId": rp.id,
        "allowCredentials": [
            {"type": "public-key", "id": record["credential_id"],
             **({"transports": record["transports"]} if record.get("transports") else {})}
            for record in allow],
        "userVerification": "required",
    }


# --------------------------------------------------------------------------- #
# The credential store: one file per owner state, per principal credentials.
# --------------------------------------------------------------------------- #
def store_path(root: Any) -> Any:
    return state_path(root, "access", STORE_NAME)


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "principals": []}


def _check_record(row: Any) -> None:
    if not isinstance(row, dict):
        raise WebAuthnStoreError("webauthn_unavailable", "the security key registry has an invalid entry")
    fields = {"credential_id": str, "public_key": str, "alg": str, "sign_count": int,
              "label": str, "created_at": int, "transports": list}
    for name, kind in fields.items():
        if not isinstance(row.get(name), kind) or isinstance(row.get(name), bool):
            raise WebAuthnStoreError("webauthn_unavailable", "the security key registry has an invalid entry")
    if row.get("last_used_at") is not None and not isinstance(row["last_used_at"], int):
        raise WebAuthnStoreError("webauthn_unavailable", "the security key registry has an invalid entry")


def _validate(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("principals"), list):
        raise WebAuthnStoreError("webauthn_unavailable", "the security key registry has an unknown schema")
    for row in data["principals"]:
        if (not isinstance(row, dict) or not isinstance(row.get("issuer"), str)
                or not isinstance(row.get("subject"), str) or not isinstance(row.get("credentials"), list)):
            raise WebAuthnStoreError("webauthn_unavailable", "the security key registry has an invalid principal")
        for record in row["credentials"]:
            _check_record(record)
    return data


def _read(root: Any) -> dict[str, Any]:
    path = store_path(root)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return _empty()
    except OSError as exc:
        raise WebAuthnStoreError("webauthn_unavailable", f"the security key registry cannot be read: {exc}") from None
    try:
        with os.fdopen(fd, "rb") as handle:
            raw = handle.read(MAX_STORE_BYTES + 1)
    except OSError as exc:
        raise WebAuthnStoreError("webauthn_unavailable", f"the security key registry cannot be read: {exc}") from None
    if len(raw) > MAX_STORE_BYTES:
        raise WebAuthnStoreError("webauthn_unavailable", "the security key registry exceeds its size bound")
    try:
        data = json.loads(raw)
    except ValueError:
        raise WebAuthnStoreError("webauthn_unavailable", "the security key registry is not valid JSON") from None
    return _validate(data)


@contextlib.contextmanager
def _locked(root: Any):
    path = store_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _THREAD_LOCK:
            fd = os.open(path.parent / ".webauthn.lock",
                         os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
    except OSError as exc:
        raise WebAuthnStoreError("webauthn_unavailable", f"the security key registry cannot be locked: {exc}") from None


def _write(root: Any, data: dict[str, Any]) -> None:
    path = store_path(root)
    encoded = (json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(encoded) > MAX_STORE_BYTES:
        # Reads refuse a larger file, so writing one would lock everyone out.
        raise WebAuthnError("security_key_registry_full",
                            "the security key registry is full; remove unused keys first")
    try:
        fd, tmp = tempfile.mkstemp(prefix="webauthn.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
            raise
    except OSError as exc:
        raise WebAuthnStoreError("webauthn_unavailable", f"the security key registry cannot be written: {exc}") from None


def _mutate(root: Any, change) -> Any:
    with _locked(root):
        data = _read(root)
        result = change(data)
        _write(root, data)
        return result


def _row(data: dict[str, Any], issuer: str, subject: str) -> dict[str, Any] | None:
    return next((row for row in data["principals"] if row["issuer"] == issuer and row["subject"] == subject), None)


def public_view(record: dict[str, Any]) -> dict[str, Any]:
    """What the account page shows about one credential: never its key or counter."""
    return {"credential_id": record["credential_id"], "label": record["label"], "alg": record["alg"],
            "created_at": record["created_at"], "last_used_at": record.get("last_used_at"),
            "transports": list(record["transports"])}


def credentials_for(root: Any, issuer: str, subject: str) -> list[dict[str, Any]]:
    """The principal's credentials, as stored. Raises WebAuthnStoreError when unreadable."""
    row = _row(_read(root), issuer, subject)
    return [dict(record) for record in row["credentials"]] if row else []


def find_credential(root: Any, issuer: str, subject: str, credential_id: str) -> dict[str, Any] | None:
    return next((record for record in credentials_for(root, issuer, subject)
                 if record["credential_id"] == credential_id), None)


def check_label(label: Any) -> str:
    """A key's label: 1-64 printable characters."""
    if not isinstance(label, str) or not _LABEL.fullmatch(label):
        raise WebAuthnError("webauthn_label", "the label must be 1-64 printable characters")
    return label


def add_credential(root: Any, issuer: str, subject: str, record: dict[str, Any], *,
                   label: str, now_ms: int) -> dict[str, Any]:
    """Store a verified registration. Refuses a duplicate or a seventeenth key."""
    check_label(label)

    def change(data: dict[str, Any]) -> dict[str, Any]:
        for row in data["principals"]:
            if any(item["credential_id"] == record["credential_id"] for item in row["credentials"]):
                raise WebAuthnError("security_key_exists", "this security key is already registered")
        row = _row(data, issuer, subject)
        if row is None:
            row = {"issuer": issuer, "subject": subject, "credentials": []}
            data["principals"].append(row)
        if len(row["credentials"]) >= MAX_CREDENTIALS:
            raise WebAuthnError("too_many_security_keys",
                                f"each account may register at most {MAX_CREDENTIALS} security keys")
        stored = {**record, "label": label, "created_at": now_ms, "last_used_at": None}
        row["credentials"].append(stored)
        return public_view(stored)

    return _mutate(root, change)


def record_use(root: Any, issuer: str, subject: str, credential_id: str, *, sign_count: int, now_ms: int) -> None:
    """Advance a credential's counter after its assertion was accepted."""

    def change(data: dict[str, Any]) -> None:
        row = _row(data, issuer, subject)
        record = next((item for item in (row or {}).get("credentials", [])
                       if item["credential_id"] == credential_id), None)
        if record is None:
            raise WebAuthnError("webauthn_credential", "this security key is not registered for this account")
        stored = int(record["sign_count"])
        if (stored or sign_count) and sign_count <= stored:
            # Checked again under the lock: two assertions at once from a
            # copied key must not both pass, and the counter never goes back.
            raise WebAuthnError("webauthn_sign_count",
                                "the security key's counter did not advance, so it may be a copy; "
                                "remove it and register it again")
        record["sign_count"] = sign_count
        record["last_used_at"] = now_ms

    _mutate(root, change)


def remove_credential(root: Any, issuer: str, subject: str, credential_id: str) -> int:
    """Remove one credential; return how many the principal has left."""

    def change(data: dict[str, Any]) -> int:
        row = _row(data, issuer, subject)
        kept = [item for item in (row or {}).get("credentials", []) if item["credential_id"] != credential_id]
        if row is None or len(kept) == len(row["credentials"]):
            raise WebAuthnError("security_key_not_found", "no such security key is registered for this account")
        row["credentials"] = kept
        if not kept:
            data["principals"].remove(row)
        return len(kept)

    return _mutate(root, change)


def listing(root: Any) -> list[dict[str, Any]]:
    """Every principal's keys, for the owner at the terminal."""
    return [{"issuer": row["issuer"], "subject": row["subject"],
             "credentials": [public_view(record) for record in row["credentials"]]}
            for row in _read(root)["principals"]]


__all__ = [
    "ALGORITHMS", "DEFAULT_LABEL", "listing", "MAX_CREDENTIALS", "RelyingParty", "WebAuthnError",
    "WebAuthnStoreError", "WebAuthnUnavailable", "add_credential", "assertion_options",
    "availability",
    "b64d", "b64e", "check_label", "credentials_for", "crypto_available", "find_credential", "new_challenge",
    "parse_authenticator_data", "physical_challenge", "public_view", "record_use",
    "registration_options", "relying_party", "remove_credential", "store_path",
    "verify_assertion", "verify_registration",
]
