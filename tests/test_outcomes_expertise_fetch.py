from __future__ import annotations

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia import outcomes_cli
from ozagia.core.outcomes.errors import OutcomeStaleError, OutcomeValidationError
from ozagia.core.outcomes.expertise import (
    activate_expertise,
    check_expertise_readiness,
    define_expertise,
    project_expertise,
    revoke_expertise,
)
from ozagia.core.outcomes.expertise_package import (
    export_expertise_package,
    serialize_expertise_package,
)
from ozagia.core.outcomes.expertise_package_signing import sign_expertise_package
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes.expertise_fetch import (
    fetch_signed_expertise_package,
)


def _keys() -> tuple[bytes, bytes]:
    private = Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def _package(root: Path) -> tuple[OutcomeStore, str, dict[str, Any]]:
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Publish an immutable expertise package", intent_id="fetch-source")[
            "intent_id"]
    define_expertise(
        store, intent_id, "review-guidance", 1,
        "Review the current patch and require fresh test evidence.",
        scope_ref=intent_id, provenance_refs=["study:review-guidance-v3"],
        applicability={"languages": ["python"]},
    )
    return store, intent_id, export_expertise_package(
        store, intent_id, "review-guidance", 1)


def _envelope(package: dict[str, Any], public_pem: bytes,
              signature: dict[str, str]) -> bytes:
    signature_bytes = json.dumps(
        signature, sort_keys=True, separators=(",", ":")).encode()
    return json.dumps({
        "package_b64": base64.b64encode(
            serialize_expertise_package(package)).decode("ascii"),
        "signature_b64": base64.b64encode(signature_bytes).decode("ascii"),
        "public_key_b64": base64.b64encode(public_pem).decode("ascii"),
        "sha256": package["package_sha256"],
    }, sort_keys=True, separators=(",", ":")).encode()


class _Server:
    def __init__(self, body: bytes, *, redirect_to: str | None = None,
                 delay_s: float = 0):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.server.seen_path = self.path
                if redirect_to is not None:
                    self.send_response(302)
                    self.send_header("Location", redirect_to)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if delay_s:
                    time.sleep(delay_s)
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address
        return f"http://{host}:{port}/api/v1/expertise/review-guidance/1"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def test_fetch_and_cli_import_exact_signed_version_inactive(
        tmp_path: Path, capsys):
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    server = _Server(_envelope(package, public_pem, signature))
    try:
        fetched = fetch_signed_expertise_package(
            server.url, expertise_id="review-guidance", version=1,
            allowed_hosts=["127.0.0.1"], trusted_public_key_pem=public_pem,
            expected_sha256=package["package_sha256"],
            allow_http_loopback=True)
        assert fetched["package_sha256"] == package["package_sha256"]
        assert fetched["publisher_key_id"] == signature["key_id"]
        assert server.httpd.seen_path == "/api/v1/expertise/review-guidance/1"

        root = tmp_path / "recipient"
        root.mkdir()
        state_dir = root / ".ozagia" / "outcomes"
        store = OutcomeStore(root, state_dir=state_dir)
        intent_id = store.submit_intent(
            "Receive a signed package", intent_id="fetch-recipient")[
                "intent_id"]
        key_file = tmp_path / "trusted.pem"
        key_file.write_bytes(public_pem)
        applicability_file = tmp_path / "applicability.json"
        applicability_file.write_text('{"languages":["python"]}', encoding="utf-8")
        exit_code = outcomes_cli.main([
            "expertise-fetch", "--intent", intent_id,
            "--scope-ref", intent_id,
            "--expertise-id", "review-guidance", "--version", "1",
            "--url", server.url, "--allowed-host", "127.0.0.1",
            "--allow-http-loopback", "--trusted-public-key", str(key_file),
            "--applicability-file", str(applicability_file),
            "--expected-sha256", package["package_sha256"],
            "--root", str(root), "--state-dir", str(state_dir),
            "--json",
        ])
        captured = capsys.readouterr()
        assert exit_code == 0, captured.err
        result = json.loads(captured.out)
        assert result["active"] is False
        assert result["package_sha256"] == package["package_sha256"]
        assert project_expertise(store, intent_id)[0]["active"] is False
    finally:
        server.close()


def test_fetched_package_activation_and_revocation_preserve_attempt_pin(
        tmp_path: Path, capsys):
    """Exercise the offline-compatible fetch-to-revoke lifecycle end to end."""
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    server = _Server(_envelope(package, public_pem, signature))
    try:
        root = tmp_path / "recipient-lifecycle"
        root.mkdir()
        state_dir = root / ".ozagia" / "outcomes"
        store = OutcomeStore(root, state_dir=state_dir)
        intent_id = store.submit_intent(
            "Receive and lifecycle-test a signed expertise version",
            intent_id="fetch-lifecycle-recipient")["intent_id"]
        work = store.add_work(
            intent_id, "Use the fetched review guidance",
            work_id="fetch-lifecycle-work")
        key_file = tmp_path / "trusted-lifecycle.pem"
        key_file.write_bytes(public_pem)
        applicability_file = tmp_path / "lifecycle-applicability.json"
        applicability_file.write_text(
            '{"languages":["python"]}', encoding="utf-8")

        code = outcomes_cli.main([
            "expertise-fetch", "--intent", intent_id,
            "--scope-ref", intent_id,
            "--expertise-id", "review-guidance", "--version", "1",
            "--url", server.url, "--allowed-host", "127.0.0.1",
            "--allow-http-loopback", "--trusted-public-key", str(key_file),
            "--applicability-file", str(applicability_file),
            "--expected-sha256", package["package_sha256"],
            "--root", str(root), "--state-dir", str(state_dir), "--json",
        ])
        output = capsys.readouterr()
        assert code == 0, output.err
        imported = json.loads(output.out)
        assert imported["active"] is False
        assert server.httpd.seen_path == "/api/v1/expertise/review-guidance/1"

        # The recipient can check compatibility while the fetched version is
        # inactive; activation remains an explicit separate action.
        inactive = check_expertise_readiness(
            store, intent_id, work["work_id"], ["review-guidance"])
        assert inactive["ready"] is False
        assert inactive["gaps"][0]["code"] == "inactive"

        activate_expertise(store, intent_id, "review-guidance", 1,
                           scope_ref=intent_id)
        ready = check_expertise_readiness(
            store, intent_id, work["work_id"], ["review-guidance"])
        assert ready["ready"] is True
        started = store.start_attempt(
            intent_id, work["work_id"], attempt_id="fetch-lifecycle-attempt",
            expertise_ids=["review-guidance"])
        pin_before_revoke = list(started["expertise_pins"])
        assert pin_before_revoke[0]["version"] == 1
        assert pin_before_revoke[0]["content_sha256"] == (
            package["expertise"]["content_sha256"])
        store.finish_attempt(intent_id, started["attempt_id"], "succeeded")

        revoke_expertise(store, intent_id, "review-guidance", 1,
                         scope_ref=intent_id)
        reopened = OutcomeStore(root, state_dir=state_dir)
        materialized = reopened.materialize()
        assert materialized.attempts["fetch-lifecycle-attempt"].expertise_pins == (
            pin_before_revoke)
        assert project_expertise(reopened, intent_id)[0]["active"] is False
        with pytest.raises(OutcomeStaleError, match="not active"):
            new_work = reopened.add_work(
                intent_id, "Try to use revoked expertise",
                work_id="fetch-lifecycle-after-revoke")
            reopened.start_attempt(
                intent_id, new_work["work_id"],
                expertise_ids=["review-guidance"])
    finally:
        server.close()


def test_fetch_rejects_unallowlisted_host_and_non_loopback_http_before_request(
        tmp_path: Path):
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    server = _Server(_envelope(package, public_pem, signature))
    try:
        with pytest.raises(OutcomeValidationError, match="not allowlisted"):
            fetch_signed_expertise_package(
                server.url, expertise_id="review-guidance", version=3,
                allowed_hosts=["localhost"], trusted_public_key_pem=public_pem,
                allow_http_loopback=True)
        with pytest.raises(OutcomeValidationError, match="requires HTTPS"):
            fetch_signed_expertise_package(
                "http://example.invalid/api/v1/expertise/review-guidance/3",
                expertise_id="review-guidance", version=1,
                allowed_hosts=["example.invalid"],
                trusted_public_key_pem=public_pem)
        assert not hasattr(server.httpd, "seen_path")
    finally:
        server.close()


@pytest.mark.parametrize("tamper", ["wrong_key", "wrong_digest", "wrong_path"])
def test_fetch_rejects_bad_key_digest_or_version_without_accepting_package(
        tmp_path: Path, tamper: str):
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    response_key = public_pem
    digest = package["package_sha256"]
    endpoint = "review-guidance/1"
    if tamper == "wrong_key":
        _, response_key = _keys()
    elif tamper == "wrong_digest":
        digest = "0" * 64
    else:
        endpoint = "other-guidance/1"
    body = json.loads(_envelope(package, response_key, signature))
    body["sha256"] = digest
    server = _Server(json.dumps(body, separators=(",", ":")).encode())
    try:
        url = server.url.replace("review-guidance/1", endpoint)
        expected_error = {
            "wrong_key": "differs from the locally pinned key",
            "wrong_digest": "does not match",
            "wrong_path": "URL path does not match",
        }[tamper]
        with pytest.raises(OutcomeValidationError, match=expected_error):
            fetch_signed_expertise_package(
                url, expertise_id="review-guidance", version=1,
                allowed_hosts=["127.0.0.1"], trusted_public_key_pem=public_pem,
                allow_http_loopback=True)
    finally:
        server.close()


def test_fetch_refuses_redirect_without_following_it(tmp_path: Path):
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    server = _Server(
        _envelope(package, public_pem, signature),
        redirect_to="http://127.0.0.1:1/api/v1/expertise/review-guidance/1")
    try:
        with pytest.raises(OutcomeValidationError, match="failed or was redirected"):
            fetch_signed_expertise_package(
                server.url, expertise_id="review-guidance", version=1,
                allowed_hosts=["127.0.0.1"], trusted_public_key_pem=public_pem,
                allow_http_loopback=True)
    finally:
        server.close()


def test_fetch_enforces_response_byte_and_read_timeout_limits(tmp_path: Path):
    _, _, package = _package(tmp_path / "source")
    private_pem, public_pem = _keys()
    signature = sign_expertise_package(package, private_pem)
    oversized = _Server(b"{" + b" " * 65_536 + b"}")
    try:
        with pytest.raises(OutcomeValidationError, match="response is too large"):
            fetch_signed_expertise_package(
                oversized.url, expertise_id="review-guidance", version=1,
                allowed_hosts=["127.0.0.1"], trusted_public_key_pem=public_pem,
                allow_http_loopback=True)
    finally:
        oversized.close()

    slow = _Server(_envelope(package, public_pem, signature), delay_s=0.2)
    try:
        with pytest.raises(OutcomeValidationError, match="could not be read"):
            fetch_signed_expertise_package(
                slow.url, expertise_id="review-guidance", version=1,
                allowed_hosts=["127.0.0.1"], trusted_public_key_pem=public_pem,
                timeout_s=0.05, allow_http_loopback=True)
    finally:
        slow.close()
