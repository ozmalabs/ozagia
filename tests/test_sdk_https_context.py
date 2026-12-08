"""Opt-in black-box test against the installed Ozma SDK Python package."""

import hashlib
import json
import os
import select
import shutil
import ssl
import subprocess
import sys

import pytest


@pytest.mark.skipif(shutil.which("openssl") is None or os.name != "posix", reason="needs POSIX and OpenSSL")
def test_pinned_sdk_client_against_ozagia_https_cli(tmp_path):
    pytest.importorskip("ozma_sdk")
    from ozma_sdk.repository_context import ContextContractError, ContextTransportError, RepositoryContextClient

    root = tmp_path / "repo"
    root.mkdir()
    source = root / "retry.py"
    source.write_text("def retry_marker(): return 'reviewed bytes'\n", encoding="utf-8")
    token = "testing-sdk-context-bearer"
    env = {k: v for k, v in os.environ.items() if not k.startswith("OZAGIA_")}
    env["OZAGIA_ENGINE_TOKEN"] = token

    def run(*args):
        return subprocess.run(args, cwd=root, env=env, check=True, capture_output=True, timeout=25)

    run("git", "init", "-q")
    run("git", "add", "retry.py")
    run("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    run(sys.executable, "-m", "ozagia.cli", "index", "--root", str(root))
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=Ozma context test", "-out", str(cert), "-keyout", str(key))
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with subprocess.Popen([
        sys.executable, "-m", "ozagia.cli", "engine", "serve", "--root", str(root),
        "--port", "0", "--ready-json", "--tls-cert", str(cert), "--tls-key", str(key),
        "--context-approve", f"retry.py={digest}",
    ], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        try:
            assert select.select([server.stdout], [], [], 15)[0], "provider did not announce readiness"
            line = server.stdout.readline()
            assert line, server.communicate(timeout=2)[1].decode(errors="replace")
            origin = f"https://127.0.0.1:{json.loads(line)['port']}"

            def client(*, cert_pin=pin, expected_root=str(root.resolve()), bearer=token):
                return RepositoryContextClient(origin, token=bearer, certificate_sha256=cert_pin,
                                               repository_id=expected_root)

            with pytest.raises(ContextTransportError, match="provider_identity_mismatch"):
                client(cert_pin="0" * 64).task_context("retry_marker")
            with pytest.raises(ContextTransportError, match="denied"):
                client(bearer="wrong-token").task_context("retry_marker")
            with pytest.raises(ContextContractError, match="mismatched repository"):
                client(expected_root=str(tmp_path)).task_context("retry_marker")
            result = client().task_context("retry_marker")
            assert (result["ok"], result["freshness"]) == (True, "current")
            assert "reviewed bytes" in result["items"][0]["snippet"]["text"]
            source.write_text("def retry_marker(): return 'not approved'\n", encoding="utf-8")
            stale = client().task_context("retry_marker", allow_stale=True)
            assert (stale["ok"], stale["freshness"], stale["items"]) == (True, "stale", [])
        finally:
            server.terminate()
            try:
                server.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate()
