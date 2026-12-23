"""Host-side role session authentication over an existing mutually authenticated TLS stream."""

from copy import deepcopy
from hashlib import sha256
import re
import ssl
import time

from .local_authority import digest, label, require


def server_context(*, certificate, key, trust):
    """Use only the operator's client CA, full handshakes and mandatory client proof."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.verify_flags |= ssl.VERIFY_X509_STRICT
    context.num_tickets = 0
    context.load_verify_locations(cafile=str(trust))
    context.load_cert_chain(certificate, key)
    return context


def peer_identity(
    stream,
    *,
    context,
    scope,
    registry_pin,
    directory,
    checkpoint,
    stopped,
    clock=lambda: time.time_ns() // 1_000_000,
):
    """Return the authenticated callback for one host-owned stream, never a request field."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    require(label(scope) and isinstance(stream, ssl.SSLSocket) and stream.server_side)
    pin = checkpoint()
    registry = registry_pin()
    require(type(registry) is str and re.fullmatch("[a-f0-9]{64}", registry))

    def current():
        require(
            stopped() is False
            and stream.context is context
            and stream.fileno() >= 0
            and context.verify_mode == ssl.CERT_REQUIRED
            and stream.version() == "TLSv1.3"
            and not stream.session_reused
        )
        stream.getpeername()
        raw = stream.getpeercert(binary_form=True)
        require(raw)
        return raw

    certificate = current()
    cert = x509.load_der_x509_certificate(certificate)
    key = cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    fingerprint = sha256(key).hexdigest()
    start = int(cert.not_valid_before_utc.timestamp()) * 1000
    end = int(cert.not_valid_after_utc.timestamp()) * 1000

    def authenticated():
        require(current() == certificate and checkpoint() == pin and registry_pin() == registry)
        doc = deepcopy(directory())
        require(
            type(doc) is dict
            and set(doc) == {"schema", "scope", "registry", "peers"}
            and digest(doc) == pin
            and doc["schema"] == "org.ozagia.role-peers/1"
            and doc["scope"] == scope
            and doc["registry"] == registry
        )
        peers = doc["peers"]
        require(
            type(peers) is dict
            and fingerprint in peers
            and all(
                type(k) is str and re.fullmatch("[a-f0-9]{64}", k) and label(v)
                for k, v in peers.items()
            )
            and len(set(peers.values())) == len(peers)
        )
        require(current() == certificate and checkpoint() == pin and registry_pin() == registry)
        now = clock()
        require(type(now) is int and start <= now < end and stopped() is False)
        return peers[fingerprint]

    authenticated()
    return authenticated


def sdk_wake(
    stream,
    *,
    context,
    scope,
    registry_pin,
    directory,
    checkpoint,
    stopped,
    host,
    expected,
    timeout=5,
):
    """Consume one authenticated wake hint. The trusted host selects the existing lease."""
    import secrets
    from .authority_custody import _frames
    from .leased_session import LeasedSession

    with stream:
        authenticated = peer_identity(
            stream,
            context=context,
            scope=scope,
            registry_pin=registry_pin,
            directory=directory,
            checkpoint=checkpoint,
            stopped=stopped,
        )
        session = authenticated()
        send, read, remaining = _frames(stream, timeout)
        challenge = secrets.token_hex(32)
        try:
            send(dict(schema="org.ozagia.sdk-wake/1", challenge=challenge))
            require(read() == dict(wake=challenge))
        except (OSError, ValueError) as exc:
            raise PermissionError("incomplete SDK wake exchange") from exc
        require(authenticated() == session)
        writer = LeasedSession(
            scope=scope,
            role="writer",
            authenticated=authenticated,
            registry_pin=registry_pin,
            stopped=stopped,
            **host,
        )
        writer.recover(expected)
        remaining()
        require(authenticated() == session)
        return writer.on_sdk_wake(expected)
