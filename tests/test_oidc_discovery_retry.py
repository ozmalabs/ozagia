"""An identity provider that is down at start must not take the site down.

Unreachable providers and server errors are retried in the background and
sign-in waits; configuration problems still stop the console at start.
"""
from __future__ import annotations

import argparse
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ozagia import console
from ozagia.core import oidc


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _Provider:
    """A loopback discovery endpoint whose answer the test controls."""

    def __init__(self, port: int, *, status: int = 200, issuer: str | None = None) -> None:
        self.port, self.status = port, status
        self.issuer = issuer or f"http://127.0.0.1:{port}/"
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = json.dumps({
                    "issuer": provider.issuer,
                    "authorization_endpoint": f"http://127.0.0.1:{provider.port}/authorize",
                    "token_endpoint": f"http://127.0.0.1:{provider.port}/token",
                    "code_challenge_methods_supported": ["S256"],
                }).encode()
                self.send_response(provider.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.server = HTTPServer(("127.0.0.1", port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _config(port: int) -> oidc.OidcConfig:
    return oidc.OidcConfig(issuer=f"http://127.0.0.1:{port}/", client_id="site", client_secret="s",
                           redirect_uri="http://127.0.0.1:9/auth/callback", allow_loopback_http=True)


def test_an_unreachable_provider_is_unavailable_not_a_configuration_error():
    config = _config(_free_port())
    with pytest.raises(oidc.OidcUnavailable):
        config.discover()
    assert config.discovered is False


def test_a_server_error_is_unavailable_but_another_issuer_is_a_configuration_error():
    port = _free_port()
    provider = _Provider(port, status=503)
    try:
        with pytest.raises(oidc.OidcUnavailable):
            _config(port).discover()
        provider.status, provider.issuer = 200, "http://127.0.0.1:1/other/"
        with pytest.raises(oidc.OidcError) as caught:
            _config(port).discover()
        assert not isinstance(caught.value, oidc.OidcUnavailable)
    finally:
        provider.close()


def test_sign_in_is_refused_until_discovery_succeeds():
    client = oidc.OidcClient(_config(_free_port()))
    with pytest.raises(oidc.OidcUnavailable, match="not been reached yet"):
        client.begin("/")


def test_discovery_keeps_retrying_until_the_provider_answers():
    port = _free_port()
    config = _config(port)
    stop = threading.Event()
    oidc.keep_discovering(config, stop=stop, first_delay=0.05, max_delay=0.1)
    time.sleep(0.2)
    assert config.discovered is False
    provider = _Provider(port)
    try:
        deadline = time.monotonic() + 5
        while not config.discovered and time.monotonic() < deadline:
            time.sleep(0.05)
        assert config.discovered is True
        _, url = oidc.OidcClient(config).begin("/")
        assert url.startswith(f"http://127.0.0.1:{port}/authorize?")
    finally:
        stop.set()
        provider.close()


def _args(issuer: str, secret_file) -> argparse.Namespace:
    return argparse.Namespace(oidc_issuer=issuer, oidc_client_id="site",
                              oidc_client_secret_file=str(secret_file),
                              public_url="http://127.0.0.1:9")


def test_the_console_starts_while_the_provider_is_down(tmp_path, capsys):
    secret = tmp_path / "secret"
    secret.write_text("s")
    client = console._oidc_client(_args(f"http://127.0.0.1:{_free_port()}/", secret))
    assert isinstance(client, oidc.OidcClient) and client.config.discovered is False
    assert "Retrying in the background" in capsys.readouterr().err


def test_the_console_still_refuses_a_misconfigured_provider(tmp_path):
    port = _free_port()
    provider = _Provider(port, issuer="http://127.0.0.1:1/other/")
    secret = tmp_path / "secret"
    secret.write_text("s")
    try:
        with pytest.raises(console.ConsoleError, match="discovery failed"):
            console._oidc_client(_args(f"http://127.0.0.1:{port}/", secret))
    finally:
        provider.close()
