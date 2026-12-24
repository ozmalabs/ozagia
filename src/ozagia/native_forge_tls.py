"""One disposable pair of mutually trusted TLS peers per review controller."""

import ssl
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def _identity(directory, purpose, context, peer):
    cert = directory / f"{purpose}.crt"
    key = directory / f"{purpose}.key"
    command = [
        "openssl",
        "req",
        "-new",
        "-x509",
        "-nodes",
        "-days",
        "1",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-subj",
        f"/CN={purpose}",
        "-keyout",
        key,
        "-out",
        cert,
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "keyUsage=critical,digitalSignature",
        "-addext",
        f"extendedKeyUsage={purpose}",
    ]
    if purpose == "serverAuth":
        command.extend(["-addext", "subjectAltName=IP:127.0.0.1"])
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError("review TLS fixture requires OpenSSL with req -addext") from exc
    context.load_cert_chain(cert, key)
    peer.load_verify_locations(cafile=cert)


def _server_context(directory):
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.verify_mode = ssl.CERT_REQUIRED
    server.load_cert_chain(directory / 'serverAuth.crt', directory / 'serverAuth.key')
    server.load_verify_locations(cafile=directory / 'clientAuth.crt')
    return server


def _prepare(directory):
    # Bare contexts trust only the opposite fixture's self-signed leaf.
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.verify_mode = ssl.CERT_REQUIRED
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    _identity(directory, "serverAuth", server, client)
    _identity(directory, "clientAuth", client, server)
    return server, client


def _contexts():
    with TemporaryDirectory(prefix="ozagia-review-") as tmp:
        return _prepare(Path(tmp))
