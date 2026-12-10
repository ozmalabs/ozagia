"""A software WebAuthn authenticator for tests, built on ``cryptography``.

It makes the same bytes a browser and a security key would: authenticatorData,
attestationObject with fmt ``none``, clientDataJSON, and assertion signatures
over ``authenticatorData || sha256(clientDataJSON)``. Tests can break any one
of them to check each refusal. The CBOR encoder here is test-only; the console
only decodes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import struct
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

UP, UV, AT = 0x01, 0x04, 0x40


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _head(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([major << 5 | value])
    for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if value < 1 << (8 * size):
            return bytes([major << 5 | info]) + value.to_bytes(size, "big")
    raise ValueError("too large for the test encoder")


def cbor(value: Any) -> bytes:
    """Encode the CBOR subset WebAuthn uses."""
    if value is True:
        return b"\xf5"
    if value is False:
        return b"\xf4"
    if value is None:
        return b"\xf6"
    if isinstance(value, int):
        return _head(0, value) if value >= 0 else _head(1, -1 - value)
    if isinstance(value, bytes):
        return _head(2, len(value)) + value
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    if isinstance(value, list):
        return _head(4, len(value)) + b"".join(cbor(item) for item in value)
    if isinstance(value, dict):
        return _head(5, len(value)) + b"".join(cbor(k) + cbor(v) for k, v in value.items())
    raise TypeError(type(value))


class SoftAuthenticator:
    """One credential with its private key and signature counter."""

    def __init__(self, alg: str = "ES256", *, rsa_bits: int = 2048) -> None:
        self.alg = alg
        self.credential_id = secrets.token_bytes(16)
        self.count = 0
        if alg == "ES256":
            self._key = ec.generate_private_key(ec.SECP256R1())
        elif alg == "EdDSA":
            self._key = ed25519.Ed25519PrivateKey.generate()
        elif alg == "RS256":
            self._key = rsa.generate_private_key(public_exponent=65537, key_size=rsa_bits)
        else:
            raise ValueError(alg)

    @property
    def credential_b64(self) -> str:
        return b64e(self.credential_id)

    def cose_key(self) -> bytes:
        public = self._key.public_key()
        if self.alg == "ES256":
            numbers = public.public_numbers()
            key = {1: 2, 3: -7, -1: 1,
                   -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        elif self.alg == "EdDSA":
            key = {1: 1, 3: -8, -1: 6, -2: public.public_bytes(Encoding.Raw, PublicFormat.Raw)}
        else:
            numbers = public.public_numbers()
            key = {1: 3, 3: -257, -1: numbers.n.to_bytes(256, "big"), -2: numbers.e.to_bytes(3, "big")}
        return cbor(key)

    def _authenticator_data(self, rp_id: str, flags: int, count: int, *, attested: bool) -> bytes:
        data = hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + struct.pack(">I", count)
        if attested:
            data += bytes(16) + struct.pack(">H", len(self.credential_id)) + self.credential_id + self.cose_key()
        return data

    def _sign(self, message: bytes) -> bytes:
        if self.alg == "ES256":
            return self._key.sign(message, ec.ECDSA(hashes.SHA256()))
        if self.alg == "EdDSA":
            return self._key.sign(message)
        return self._key.sign(message, padding.PKCS1v15(), hashes.SHA256())

    def register(self, options: dict[str, Any], *, origin: str, rp_id: str | None = None,
                 type_: str = "webauthn.create", challenge: str | None = None,
                 flags: int = UP | UV | AT, fmt: str = "none", att_stmt: dict | None = None,
                 auth_data: bytes | None = None, transports: list[str] | None = None,
                 label: str | None = None, cross_origin: bool = False) -> dict[str, Any]:
        """The JSON a site receives from navigator.credentials.create()."""
        rp_id = rp_id or options["rp"]["id"]
        client = json.dumps({"type": type_, "challenge": challenge or options["challenge"],
                             "origin": origin, "crossOrigin": cross_origin}).encode()
        data = auth_data if auth_data is not None else self._authenticator_data(
            rp_id, flags, 0, attested=bool(flags & AT))
        attestation = cbor({"fmt": fmt, "attStmt": att_stmt or {}, "authData": data})
        response: dict[str, Any] = {"clientDataJSON": b64e(client), "attestationObject": b64e(attestation)}
        if transports is not None:
            response["transports"] = transports
        payload: dict[str, Any] = {"id": self.credential_b64, "rawId": self.credential_b64, "response": response}
        if label is not None:
            payload["label"] = label
        return payload

    def assert_(self, options: dict[str, Any], *, origin: str, rp_id: str | None = None,
                type_: str = "webauthn.get", challenge: str | None = None, flags: int = UP | UV,
                count: int | None = None, user_handle: str | None = None,
                sign_with: "SoftAuthenticator | None" = None,
                auth_data: bytes | None = None) -> dict[str, Any]:
        """The JSON a site receives from navigator.credentials.get()."""
        rp_id = rp_id or options["rpId"]
        if count is None:
            self.count += 1
            count = self.count
        client = json.dumps({"type": type_, "challenge": challenge or options["challenge"],
                             "origin": origin, "crossOrigin": False}).encode()
        auth = auth_data if auth_data is not None else self._authenticator_data(
            rp_id, flags, count, attested=False)
        signer = sign_with or self
        signature = signer._sign(auth + hashlib.sha256(client).digest())
        response: dict[str, Any] = {"clientDataJSON": b64e(client), "authenticatorData": b64e(auth),
                                    "signature": b64e(signature)}
        if user_handle is not None:
            response["userHandle"] = user_handle
        return {"id": self.credential_b64, "rawId": self.credential_b64, "response": response}
