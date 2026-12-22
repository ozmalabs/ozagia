# SPDX-License-Identifier: MIT
"""Optional Ed25519 attestations of exact OzmaDelta ledger records."""

import base64
import json


def _message(record):
    if not isinstance(record, dict) or set(record) != {'point', 'scope', 'kind', 'ref', 'parents'}:
        raise ValueError('expected one ledger record')
    return (
        b'org.ozma.delta.attestation/1\0'
        + json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    )


def attest(record, private_key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not isinstance(private_key, Ed25519PrivateKey):
        raise TypeError('expected Ed25519 private key')
    return base64.b64encode(private_key.sign(_message(record))).decode('ascii')


def verify(record, signature, public_key):
    """Require a caller-pinned verification key; raise on malformed or invalid evidence."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(public_key, Ed25519PublicKey):
        raise TypeError('expected Ed25519 public key')
    public_key.verify(base64.b64decode(signature, validate=True), _message(record))
    return True
