from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import socket
import ssl

import pytest

pytest.importorskip("cryptography", minversion="43")
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    PrivateFormat,
    NoEncryption,
)
from ozagia.integrations.ozma import role_channel as channels


def tls_pair(tmp_path):
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def issue(name, issuer=None):
        key = Ed25519PrivateKey.generate()
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
        signer, parent = issuer if issuer else (key, subject)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(parent)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(minutes=5))
            .add_extension(x509.BasicConstraints(ca=not issuer, path_length=None), critical=True)
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    True, False, False, False, False, not issuer, not issuer, False, False
                ),
                critical=True,
            )
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .sign(signer, None)
        )
        (tmp_path / name).write_bytes(cert.public_bytes(Encoding.PEM))
        (tmp_path / (name + ".key")).write_bytes(
            key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
        )
        return key, subject

    root = issue("root")
    issue("host", root)
    peer, _ = issue("peer", root)
    public = peer.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    fingerprint = sha256(public).hexdigest()
    server = channels.server_context(
        certificate=tmp_path / "host", key=tmp_path / "host.key", trust=tmp_path / "root"
    )
    client = ssl.create_default_context(cafile=str(tmp_path / "root"))
    with ThreadPoolExecutor(1) as pool:
        empty, remote = socket.socketpair()
        empty.settimeout(5)
        remote.settimeout(5)
        failed = pool.submit(server.wrap_socket, empty, server_side=True)
        with client.wrap_socket(remote, server_hostname="host"):
            with pytest.raises(ssl.SSLError):
                failed.result()
    client.load_cert_chain(tmp_path / "peer", tmp_path / "peer.key")
    return server, client, fingerprint, now


def test_tls_role_binding(tmp_path, monkeypatch):
    server, client, fingerprint, now = tls_pair(tmp_path)
    left, right = socket.socketpair()
    left.settimeout(5)
    right.settimeout(5)
    registry = "a" * 64
    doc = dict(
        schema="org.ozagia.role-peers/1",
        scope="sdk",
        registry=registry,
        peers={fingerprint: "session.one"},
    )
    pin = channels.digest(doc)
    held = False
    at = int(now.timestamp()) * 1000
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(server.wrap_socket, left, server_side=True)
        with client.wrap_socket(right, server_hostname="host"), future.result() as stream:

            def bind():
                return channels.peer_identity(
                    stream,
                    context=server,
                    scope="sdk",
                    registry_pin=lambda: registry,
                    directory=lambda: doc,
                    checkpoint=lambda: pin,
                    stopped=lambda: held,
                    clock=lambda: at,
                )

            auth = bind()
            assert auth() == "session.one"
            held = True
            with pytest.raises(PermissionError):
                auth()
            held = False
            at += 300000
            with pytest.raises(PermissionError):
                auth()
            at -= 300000
            registry = "b" * 64
            with pytest.raises(PermissionError):
                auth()
            registry = "a" * 64
            doc["peers"][fingerprint] = "forged"
            with pytest.raises(PermissionError):
                auth()
            pin = channels.digest(doc)
            with pytest.raises(PermissionError):
                auth()
            doc["peers"] = {"c" * 64: "session.one"}
            pin = channels.digest(doc)
            with pytest.raises(PermissionError):
                bind()
            doc["peers"][fingerprint] = "session.one"
            pin = channels.digest(doc)
            with pytest.raises(PermissionError):
                bind()
    with pytest.raises(PermissionError):
        auth()

    from ozagia.integrations.ozma import leased_session
    from ozagia.integrations.ozma.authority_custody import _frames

    calls = []

    class Writer:
        def __init__(self, *, authenticated, role, **kwargs):
            assert role == "writer"
            self.authenticated = authenticated

        def recover(self, expected):
            assert expected == "trusted"

        def on_sdk_wake(self, expected):
            calls.append((self.authenticated(), expected))
            return "completed"

    monkeypatch.setattr(leased_session, "LeasedSession", Writer)
    doc["peers"] = {fingerprint: "session.one"}
    pin = channels.digest(doc)

    def serve(left):
        connection = server.wrap_socket(left, server_side=True)
        return channels.sdk_wake(
            connection,
            context=server,
            scope="sdk",
            registry_pin=lambda: registry,
            directory=lambda: doc,
            checkpoint=lambda: pin,
            stopped=lambda: held,
            host={},
            expected="trusted",
        )

    with ThreadPoolExecutor(1) as pool:
        previous = None
        for fault in ["closed", "extra", "replay", "stop", "valid"]:
            left, right = socket.socketpair()
            left.settimeout(5)
            right.settimeout(5)
            future = pool.submit(serve, left)
            with client.wrap_socket(right, server_hostname="host") as remote:
                send, read, _ = _frames(remote, 5)
                nonce = read()["challenge"]
                assert nonce != previous
                if fault == "closed":
                    remote.close()
                elif fault == "extra":
                    send(dict(wake=nonce, role="review"))
                elif fault == "replay":
                    send(dict(wake=previous))
                else:
                    held = fault == "stop"
                    send(dict(wake=nonce))
                previous = nonce
                if fault == "valid":
                    assert future.result() == "completed"
                else:
                    with pytest.raises(PermissionError):
                        future.result()
                    assert not calls
                held = False
    assert calls == [("session.one", "trusted")]


@pytest.mark.parametrize("fault", ["none", "lost", "wrong_client", "wrong_server"])
def test_remote_witness(tmp_path, fault):
    from ozagia.integrations.ozma import role_vault, vault_witness, witness_channel as wire

    server, client, _, _ = tls_pair(tmp_path)

    def pin(name):
        return sha256(ssl.PEM_cert_to_DER_cert((tmp_path / name).read_text())).hexdigest()

    audit = tmp_path / "independent"
    store = tmp_path / "vault"
    for folder in (audit, store):
        folder.mkdir(mode=0o700)
    witness = vault_witness.Witness(audit, "sdk", create=True)
    jobs = []

    class Lost:
        def advance(self, **request):
            witness.advance(**request)
            raise ConnectionError("lost acknowledgement")

    def serve(left, drop):
        wire.answer(
            server.wrap_socket(left, server_side=True),
            context=server,
            client_pin=lambda: pin("host" if fault == "wrong_client" else "peer"),
            witness=Lost() if drop else witness,
        )

    def connect():
        left, right = socket.socketpair()
        left.settimeout(5)
        right.settimeout(5)
        jobs.append(pool.submit(serve, left, fault == "lost" and len(jobs) == 1))
        return client.wrap_socket(right, server_hostname="host")

    with ThreadPoolExecutor(1) as pool:
        remote = wire.RemoteWitness(
            connect=connect,
            context=client,
            server_pin=lambda: pin("peer" if fault == "wrong_server" else "host"),
        )
        vault = role_vault.Vault(
            store,
            scope="sdk",
            principal=lambda: "operator",
            stopped=lambda: False,
            witness=remote,
            create=True,
        )
        if fault != "none":
            with pytest.raises((PermissionError, OSError)):
                vault.enroll("operator", pytest.fail)
            rows = vault.audit()
            assert len(rows) == int(fault == "lost")
            assert witness.check("sdk", rows) == wire.digest(["sdk", rows])
            if fault == "lost":
                with pytest.raises(PermissionError):
                    vault.enroll("operator", pytest.fail)
                assert remote.check("sdk", rows, append=True) == wire.digest(["sdk", rows])
            return
        vault.enroll("operator", lambda: b"example-for-testing-only")
        rows = vault.audit()
        assert len(rows) == 2 and vault.reconcile() == remote.check("sdk", rows, append=True)
        for job in jobs:
            job.result()
        for changed in [
            [],
            rows[:1],
            [dict(rows[0], actor="another"), dict(rows[1], actor="another")],
        ]:
            with pytest.raises((PermissionError, OSError)):
                remote.check("sdk", changed, append=True)
            with pytest.raises(PermissionError):
                jobs[-1].result()
        assert witness.check("sdk", rows) == wire.digest(["sdk", rows])
