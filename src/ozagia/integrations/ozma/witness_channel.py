"""One-shot mutual TLS transport for a separately administered audit witness."""

import re
import secrets
import ssl
from hashlib import sha256

from .authority_custody import _frames
from .vault_witness import digest, require, validate

SCHEMA = "org.ozagia.witness-check/1"


def _peer(stream, context, pin, *, server):
    require(
        isinstance(stream, ssl.SSLSocket)
        and stream.server_side is server
        and stream.context is context
        and context.verify_mode == ssl.CERT_REQUIRED
        and (server or context.check_hostname)
        and stream.version() == "TLSv1.3"
        and not stream.session_reused
        and stream.fileno() >= 0
    )
    certificate = stream.getpeercert(binary_form=True)
    require(certificate and sha256(certificate).hexdigest() == pin)


class RemoteWitness:
    """The host connects to a pinned witness using a dedicated client certificate."""

    def __init__(self, *, connect, context, server_pin, timeout=5):
        self.connect, self.context, self.server_pin, self.timeout = (
            connect,
            context,
            server_pin,
            timeout,
        )

    def check(self, scope, rows, *, append=False):
        checksum = validate(scope, rows, pending=True)
        entry = rows[-1] if append and rows else None
        previous = digest([scope, rows[:-1]]) if entry is not None else checksum
        pin = self.server_pin()
        with self.connect() as stream:
            _peer(stream, self.context, pin, server=False)
            send, read, _ = _frames(stream, self.timeout)
            nonce = secrets.token_hex(32)
            require(self.server_pin() == pin)
            send(
                dict(
                    schema=SCHEMA,
                    scope=scope,
                    count=len(rows),
                    previous=previous,
                    checksum=checksum,
                    entry=entry,
                    nonce=nonce,
                )
            )
            require(read() == dict(schema=SCHEMA, nonce=nonce, checksum=checksum))
            require(self.server_pin() == pin)
            return checksum


def answer(stream, *, context, client_pin, witness, timeout=5):
    """Retain metadata only; acknowledge strictly after the witness transaction commits."""
    with stream:
        pin = client_pin()
        _peer(stream, context, pin, server=True)
        send, read, remaining = _frames(stream, timeout)
        request = read()
        require(
            type(request) is dict
            and set(request)
            == {"schema", "scope", "count", "checksum", "previous", "entry", "nonce"}
            and request.pop("schema") == SCHEMA
        )
        nonce = request.pop("nonce")
        require(type(nonce) is str and re.fullmatch("[a-f0-9]{64}", nonce))
        require(client_pin() == pin)
        remaining()
        result = witness.advance(**request)
        require(client_pin() == pin)
        send(dict(schema=SCHEMA, nonce=nonce, checksum=result))
