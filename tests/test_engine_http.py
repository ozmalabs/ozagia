"""The bounded loopback HTTP/JSON transport over the graph engine.

Every test uses a real ``ThreadingHTTPServer`` on an ephemeral port.  The
fixture is a tiny git checkout and a loaded ``DevMemory``; no target code is
run and no model or external network is involved.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import logging
import os
import select
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from ozagia import cli, engine_http
from ozagia.config import state_path
from ozagia.core.graph_engine import GraphEngine
from ozagia.core.memory import DevMemory, build_index

TOKEN = "test-token-0123456789abcdef"
CORE = '''\
"""Core helpers."""


def add(a, b):
    """Add two numbers."""
    return a + b


def double(x):
    """Double x."""
    return add(x, x)
'''
USER = '''\
"""Uses core."""
from pkg.core import double


def quadruple(x):
    """Four times x."""
    return double(double(x))
'''
TEST_CORE = '''\
from pkg.core import add


def test_add():
    assert add(1, 2) == 3
'''
README = "# Fixture\n\nA small engine HTTP fixture.\n"


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t",
                    "-c", "user.name=t", *args], check=True,
                   capture_output=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write(root, "pkg/__init__.py", "")
    _write(root, "pkg/core.py", CORE)
    _write(root, "pkg/user.py", USER)
    _write(root, "tests/test_core.py", TEST_CORE)
    _write(root, "README.md", README)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    return root


def _build(repo: Path, out: Path | None = None) -> DevMemory:
    dump = out or (repo.parent / "state" / "graph.json")
    build_index(repo, dump, include_docs="features", include_git=False)
    return DevMemory(dump, dump.parent / "journal.jsonl", root=repo)


@pytest.fixture()
def memory(repo: Path) -> DevMemory:
    return _build(repo)


@pytest.fixture()
def server(repo: Path, memory: DevMemory):
    engine = GraphEngine(memory, spec_enabled=False)
    instance = engine_http.create_server(repo, port=0, token=TOKEN,
                                         engine=engine)
    thread = threading.Thread(
        target=instance.serve_forever,
        kwargs={"poll_interval": 0.01},
        daemon=True,
    )
    thread.start()
    try:
        yield instance, engine
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)
        engine.close()


def _request(server: engine_http.EngineHTTPServer, method: str, path: str, *,
             body: Any = None, token: str | None = TOKEN,
             raw: bytes | None = None, tls_pin: str | None = None,
             content_type: str | None = "application/json") -> tuple[int, dict[str, str], bytes]:
    host = server.server_address[0]
    connection = http.client.HTTPConnection(host, server.port, timeout=10)
    headers: dict[str, str] = {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
    if raw is not None and content_type is not None:
        headers["Content-Type"] = content_type
    try:
        if tls_pin is not None:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.check_hostname = False
            tls.verify_mode = ssl.CERT_NONE
            tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_2
            connection.connect()
            connection.sock = tls.wrap_socket(connection.sock)
            assert connection.sock.version() == "TLSv1.2"
            der = connection.sock.getpeercert(binary_form=True)
            assert hashlib.sha256(der).hexdigest() == tls_pin
        connection.request(method, path, body=raw, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        result = response.status, dict(response.getheaders()), payload
    finally:
        connection.close()
    return result


def _json(payload: bytes) -> dict[str, Any]:
    value = json.loads(payload.decode("utf-8"))
    assert isinstance(value, dict)
    return value


def _graph(server: engine_http.EngineHTTPServer, body: dict[str, Any], *,
           token: str | None = TOKEN) -> tuple[int, dict[str, Any]]:
    status, _headers, payload = _request(server, "POST", engine_http.GRAPH_PATH,
                                         body=body, token=token)
    return status, _json(payload)


def _context(server: engine_http.EngineHTTPServer,
             body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    status, _headers, payload = _request(server, "POST",
                                         engine_http.CONTEXT_PATH, body=body)
    return status, _json(payload)


@pytest.fixture()
def tls_files(tmp_path):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("openssl is needed to generate a test certificate")
    cert = tmp_path / "provider.pem"
    key = tmp_path / "provider.key"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=ozagia-test", "-out", str(cert), "-keyout", str(key)],
                   check=True, capture_output=True)
    der = ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii"))
    return cert, key, hashlib.sha256(der).hexdigest()


@pytest.fixture()
def native_server(repo, memory, tls_files):
    cert, key, pin = tls_files
    engine = GraphEngine(memory, spec_enabled=False)
    digest = hashlib.sha256((repo / "pkg/core.py").read_bytes()).hexdigest()
    instance = engine_http.create_server(repo, port=0, token=TOKEN, engine=engine,
                                         tls_cert=cert, tls_key=key,
                                         approved_paths=[f"pkg/core.py={digest}"])
    thread = threading.Thread(target=instance.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield instance, pin, digest
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)
        engine.close()


# --------------------------------------------------------------------------- #
# token helper and configuration
# --------------------------------------------------------------------------- #
def test_token_helper_is_0600_and_prints_only_path_and_fingerprint(
        repo: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv(engine_http.TOKEN_ENV, raising=False)
    args = argparse.Namespace(action="token", root=str(repo))
    assert engine_http.run(args) == 0
    output = capsys.readouterr()
    path = engine_http.token_path(repo)
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    token = path.read_text(encoding="utf-8").strip()
    assert token
    assert token not in output.out and token not in output.err
    assert engine_http.token_fingerprint(token) in output.out
    assert "created: yes" in output.out

    assert engine_http.run(args) == 0
    second = capsys.readouterr()
    assert token not in second.out and token not in second.err
    assert "created: no" in second.out
    assert engine_http.resolve_token(repo) == token

    path.chmod(0o644)
    with pytest.raises(engine_http.EngineHTTPError, match="accessible"):
        engine_http.resolve_token(repo)


def test_server_refuses_without_a_configured_token(repo: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(engine_http.TOKEN_ENV, raising=False)
    with pytest.raises(engine_http.EngineHTTPError, match="no engine token"):
        engine_http.create_server(repo, port=0)
    with pytest.raises(engine_http.EngineHTTPError, match="non-loopback"):
        engine_http.create_server(repo, host="0.0.0.0", port=0, token=TOKEN)


def test_environment_token_wins_and_is_used(repo: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(engine_http.TOKEN_ENV, TOKEN)
    assert engine_http.resolve_token(repo) == TOKEN
    monkeypatch.setenv(engine_http.TOKEN_ENV, "bad token with spaces")
    with pytest.raises(engine_http.EngineHTTPError, match="whitespace"):
        engine_http.resolve_token(repo)


def test_http_serving_surface_defaults_to_auto_known(repo: Path) -> None:
    dump = state_path(repo, "graph.json")
    dump.parent.mkdir(parents=True, exist_ok=True)
    _build(repo, dump)
    engine = engine_http.load_engine(repo)
    try:
        assert engine.auto_known is True
    finally:
        engine.close()
    plain = engine_http.load_engine(repo, auto_known=False)
    try:
        assert plain.auto_known is False
    finally:
        plain.close()


def test_native_requires_explicit_loopback_tls(repo, tls_files):
    cert, key, _pin = tls_files
    with pytest.raises(engine_http.EngineHTTPError, match="supplied together"):
        engine_http.create_server(repo, port=0, token=TOKEN, tls_cert=cert)
    with pytest.raises(engine_http.EngineHTTPError, match="requires SDK HTTPS"):
        engine_http.create_server(repo, port=0, token=TOKEN, approved_paths=["path"])
    tls = {"tls_cert": cert, "tls_key": key}
    for bind in ({"host": "0.0.0.0"}, {"host": "127.0.0.1", "allow_remote": True}):
        with pytest.raises(engine_http.EngineHTTPError, match="requires a loopback host"):
            engine_http.create_server(repo, port=0, token=TOKEN, **bind, **tls)
    with pytest.raises(engine_http.EngineHTTPError, match="ASCII"):
        engine_http.create_server(repo, port=0, token="non-ascii-é", **tls)
    with pytest.raises(engine_http.EngineHTTPError, match="cannot load TLS certificate"):
        engine_http.create_server(repo, port=0, token=TOKEN, tls_cert=key, tls_key=key)


def test_native_routes_only_to_sdk_context_and_checks_binding(repo, native_server, monkeypatch):
    instance, pin, digest = native_server
    calls = []
    task = " \x1c\U0001f680 "

    def provider(memory, task, **body):
        calls.append((memory, task, body))
        return {"ok": True, "task": task, "items": [],
                "snapshot": {"root": str(repo), "snapshot_root": str(repo)}}

    def unexpected(*args, **kwargs):
        pytest.fail("the SDK route must not reach a legacy provider")

    monkeypatch.setattr(engine_http, "sdk_task_context", provider)
    monkeypatch.setattr(engine_http, "task_context", unexpected)
    monkeypatch.setattr(instance.engine, "handle", unexpected)
    assert instance.certificate_sha256 == pin
    assert instance.base_url == f"https://127.0.0.1:{instance.port}"

    options = {"body": {"task": task, "max_items": 1, "allow_stale": True}, "tls_pin": pin}
    for path in (engine_http.GRAPH_PATH, engine_http.CONTEXT_PATH + "?repo=other",
                 "/" + engine_http.CONTEXT_PATH):
        status, _, _ = _request(instance, "POST", path, **options)
        assert status == 404
    for token in (None, "wrong-token"):
        status, headers, payload = _request(instance, "POST", engine_http.CONTEXT_PATH,
                                            token=token, **options)
        assert status == 401 and headers["WWW-Authenticate"] == "Bearer"
        assert _json(payload)["error"]["code"] == "denied"
    assert calls == []

    status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH,
                                  content_type='Application/JSON; Charset="UTF-8"', **options)
    assert status == 200 and _json(payload)["task"] == task
    assert calls == [(instance.engine.mem, task, {"approved_paths": {"pkg/core.py": digest},
                                                   "max_items": 1, "allow_stale": True})]

    monkeypatch.setattr(instance.engine.mem, "root", repo.parent)
    status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH, **options)
    assert status == 500 and _json(payload)["error"]["code"] == "unavailable"
    assert len(calls) == 1


@pytest.mark.parametrize("snapshot", [{}, {"root": "other", "snapshot_root": "other"}])
def test_native_does_not_serialize_unbound_results(native_server, monkeypatch, snapshot):
    instance, pin, _digest = native_server
    monkeypatch.setattr(engine_http, "sdk_task_context", lambda *a, **kw: {
        "ok": True, "snapshot": snapshot, "items": ["PRIVATE_CANARY"],
    })
    status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH, tls_pin=pin,
                                  body={"task": "anything", "allow_stale": True})
    assert status == 500 and b"PRIVATE_CANARY" not in payload


def test_native_stalled_handshake_does_not_block_the_listener(native_server):
    instance, pin, _digest = native_server
    with socket.create_connection(instance.server_address, timeout=2):
        status, _, payload = _request(instance, "GET", engine_http.HEALTH_PATH, token=None, tls_pin=pin)
        assert status == 200 and _json(payload)["version"] == engine_http.SDK_PROTOCOL
    with pytest.raises((ConnectionResetError, BrokenPipeError, http.client.RemoteDisconnected)):
        _request(instance, "POST", engine_http.CONTEXT_PATH, body={"task": "plaintext"})


def test_native_rejects_malformed_content_type_and_input(native_server, monkeypatch):
    instance, pin, _digest = native_server

    def unexpected(*args, **kwargs):
        pytest.fail("invalid native request reached the provider")

    monkeypatch.setattr(engine_http, "sdk_task_context", unexpected)
    for content_type in (None, "text/plain", "application/json; charset=iso-8859-1",
                         "application/json; charset=utf-8; charset=utf-8", "application/json, text/plain"):
        status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH,
                                      tls_pin=pin, body={"task": "valid"}, content_type=content_type)
        assert status == 400 and _json(payload)["error"]["code"] == "invalid_request"
    for body in ({}, {"task": "\u2000\u0085"}, {"task": "🚀" * 4097},
                 {"task": "valid", "repo": "private"}, {"task": "valid", "session": "private"},
                 {"task": "valid", "allow_stale": 1}, {"task": "valid", "max_items": 101},
                 {"task": "valid", "max_items": 1.0}, {"task": "valid", "budget_tokens": True},
                 {"task": "valid", "budget_tokens": 32001}):
        status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH, tls_pin=pin, body=body)
        assert status == 400 and _json(payload)["error"]["code"] == "invalid_request"
    for raw in (b'{"task":"valid","task":"duplicate"}', b'{"task":"\xff"}', b'{"task":"\\ud800"}',
                b'{"task":"valid","max_items":NaN}', b'[' * 1024, b'[]'):
        status, _, payload = _request(instance, "POST", engine_http.CONTEXT_PATH, tls_pin=pin, raw=raw)
        assert status == 400 and _json(payload)["error"]["code"] == "invalid_request"


def test_native_rejects_ambiguous_http_headers(native_server):
    instance, pin, _digest = native_server
    invalid_headers = [
        ("Content-Type", "application/json", 400),
        ("Content-Length", "16", 400),
        ("Content-Encoding", "gzip", 400),
        ("Transfer-Encoding", "chunked", 400),
        ("Expect", "100-continue", 400),
        ("Authorization", f"Bearer {TOKEN}", 401),
    ]
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.check_hostname = False
    tls.verify_mode = ssl.CERT_NONE
    for extra_name, extra_value, expected_status in invalid_headers:
        connection = http.client.HTTPConnection(instance.display_host, instance.port, timeout=2)
        try:
            connection.connect()
            connection.sock = tls.wrap_socket(connection.sock)
            assert hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest() == pin
            connection.putrequest("POST", engine_http.CONTEXT_PATH)
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", "16")
            connection.putheader("Authorization", f"Bearer {TOKEN}")
            connection.putheader(extra_name, extra_value)
            connection.endheaders()  # Invalid headers are rejected without reading a body.
            with connection.getresponse() as response:
                assert response.status == expected_status
                assert _json(response.read())["error"]["code"] == (
                    "invalid_request" if expected_status == 400 else "denied")
        finally:
            connection.close()


# --------------------------------------------------------------------------- #
# routing, auth, limits and stable errors
# --------------------------------------------------------------------------- #
def test_healthz_is_liveness_only_and_needs_no_token(server) -> None:
    instance, _engine = server
    status, headers, payload = _request(instance, "GET", engine_http.HEALTH_PATH,
                                        token=None)
    assert status == 200
    body = _json(payload)
    assert body["ok"] is True and body["read_only"] is True
    assert body["service"] == "ozagia.engine.http"
    assert headers["Content-Type"] == "application/json"
    assert "Access-Control-Allow-Origin" not in headers
    for forbidden in ("nodes", "edges", "rows", "sid", "snapshot", "token"):
        assert forbidden not in body


def test_auth_missing_wrong_and_correct(server) -> None:
    instance, _engine = server
    for token in (None, "wrong-token"):
        status, headers, payload = _request(
            instance, "POST", engine_http.GRAPH_PATH,
            body={"op": "hello"}, token=token)
        assert status == 401
        assert headers["WWW-Authenticate"] == "Bearer"
        body = _json(payload)
        assert body["error"]["code"] == "unauthorized"
        assert "sid" not in body and "hello" not in payload.decode()
    status, body = _graph(instance, {"op": "hello"})
    assert status == 200 and body["p"] == engine_http.GRAPH_PROTOCOL
    assert body["f"] == "fresh" and body["sid"]


def test_malformed_oversized_and_unknown_requests(server) -> None:
    instance, _engine = server
    status, _headers, payload = _request(
        instance, "POST", engine_http.GRAPH_PATH, raw=b"{")
    assert status == 400 and _json(payload)["error"]["code"] == "malformed_json"
    status, _headers, payload = _request(
        instance, "POST", engine_http.GRAPH_PATH, raw=b"[]")
    assert status == 400 and _json(payload)["error"]["code"] == "invalid_request"
    status, _headers, payload = _request(
        instance, "POST", engine_http.GRAPH_PATH,
        raw=b"x" * (engine_http.MAX_BODY_BYTES + 1))
    assert status == 400 and _json(payload)["error"]["code"] == "body_too_large"
    status, _headers, payload = _request(
        instance, "POST", "/not-a-route", body={"op": "hello"})
    assert status == 404 and _json(payload)["error"]["code"] == "not_found"
    status, headers, payload = _request(
        instance, "GET", engine_http.GRAPH_PATH, token=TOKEN)
    assert status == 405 and headers["Allow"] == "POST"
    assert _json(payload)["error"]["code"] == "method_not_allowed"
    status, _headers, payload = _request(
        instance, "POST", engine_http.HEALTH_PATH, body={}, token=None)
    assert status == 405
    status, headers, payload = _request(
        instance, "OPTIONS", engine_http.GRAPH_PATH, token=TOKEN)
    assert status == 405
    assert "Access-Control-Allow-Origin" not in headers


# --------------------------------------------------------------------------- #
# engine protocol over HTTP
# --------------------------------------------------------------------------- #
def test_hello_find_outline_bye_and_expired_session(server) -> None:
    instance, _engine = server
    status, hello = _graph(instance, {"op": "hello"})
    assert status == 200 and "e" not in hello
    sid = hello["sid"]

    status, found = _graph(instance, {"op": "find", "session": sid, "q": "add"})
    assert status == 200 and "e" not in found, found
    assert found.get("r")

    status, outline = _graph(instance, {
        "op": "outline", "session": sid, "key": "sym:pkg/core.py::add"})
    assert status == 200 and "e" not in outline, outline

    status, bye = _graph(instance, {"op": "bye", "session": sid})
    assert status == 200 and bye["bye"] == 1

    status, expired = _graph(instance, {"op": "find", "session": sid, "q": "add"})
    assert status == 200
    assert "e" in expired and "expired session" in expired["e"]


def test_stale_snapshot_withholds_structure_over_http(repo: Path, server) -> None:
    instance, _engine = server
    status, hello = _graph(instance, {"op": "hello"})
    assert status == 200 and hello["f"] == "fresh"
    sid = hello["sid"]

    _write(repo, "pkg/core.py", CORE.replace("return a + b", "return a - b"))
    status, withheld = _graph(instance, {"op": "find", "session": sid, "q": "add"})
    assert status == 200
    assert withheld["f"] == "stale"
    assert withheld["e"] == "snapshot is not verifiably fresh; structural data is withheld"
    assert "r" not in withheld and "rows" not in withheld


def test_ozma_context_endpoint_fresh_stale_and_bounded(repo: Path, server) -> None:
    instance, _engine = server
    status, defaults = _context(instance, {"task": " add "})
    assert status == 200 and defaults["ok"] is True
    assert defaults["task"] == " add "
    assert defaults["budget"]["estimated_tokens_requested"] == 1500
    assert len(defaults["items"]) <= 8
    status, unicode_result = _context(instance, {"task": "add \U0001f680"})
    assert status == 200 and unicode_result["task"] == "add \U0001f680"
    long_task = "x" * 4097  # The standalone HTTP route has no SDK task-length limit.
    status, long_result = _context(instance, {"task": long_task})
    assert status == 200 and long_result["task"] == long_task
    status, fresh = _context(instance, {
        "task": "add", "budget_tokens": 80, "max_items": 2,
        "allow_stale": False})
    assert status == 200 and fresh["version"] == 1
    assert fresh["ok"] is True and fresh["freshness"] == "current"
    assert sum(len(item["snippet"]["text"]) for item in fresh["items"]) <= 80 * 4

    _write(repo, "pkg/core.py", CORE.replace("return a + b", "return a - b"))
    status, stale = _context(instance, {"task": "add", "budget_tokens": 80})
    assert status == 200 and stale["ok"] is False
    assert stale["freshness"] == "stale" and stale["items"] == []

    status, allowed = _context(instance, {
        "task": "add", "budget_tokens": 80, "allow_stale": True})
    assert status == 200 and allowed["ok"] is True
    assert allowed["freshness"] == "stale"

    status, _headers, payload = _request(
        instance, "POST", engine_http.CONTEXT_PATH,
        body={"task": "add", "unexpected": 1})
    assert status == 400
    assert _json(payload)["error"] == {
        "code": "invalid_context_request",
        "message": "the context request has unsupported fields",
    }
    status, _headers, payload = _request(
        instance, "POST", engine_http.CONTEXT_PATH, body={"task": " "})
    assert status == 400


@pytest.mark.parametrize("surrogate", ["\\ud800", "\\udfff"])
def test_ozma_context_rejects_unpaired_surrogates(server, surrogate):
    instance, _engine = server
    status, _headers, payload = _request(
        instance, "POST", engine_http.CONTEXT_PATH,
        raw=('{"task":"' + surrogate + '"}').encode("ascii"))
    assert status == 400
    assert _json(payload)["error"] == {
        "code": "invalid_context_request",
        "message": "task must be valid UTF-8 text",
    }


def test_ozma_context_http_and_local_avoid_adapter_loading(repo, server, monkeypatch):
    from ozagia import adapters
    from ozagia.integrations.ozma.context import task_context

    instance, engine = server
    assert engine.mem.staleness()["freshness"] == "fresh"
    memo = engine.mem._staleness_memo
    _write(repo, ".ozagia.toml", '[adapters]\nmodules = ["project_adapter:register"]\n')

    def unexpected_registry(*args, **kwargs):
        pytest.fail("task context must not load the adapter registry")

    monkeypatch.setattr(adapters, "registry", unexpected_registry)
    status, withheld = _context(instance, {"task": "add"})
    assert status == 200 and withheld["ok"] is False
    assert withheld["freshness"] != "current" and withheld["items"] == []
    assert any("adapter watch inputs" in error
               for error in withheld["snapshot"]["verification_errors"])

    status, allowed = _context(instance, {"task": "add", "allow_stale": True})
    assert status == 200 and allowed["ok"] is True
    assert allowed["items"]
    assert allowed == task_context(engine.mem, "add", allow_stale=True)
    assert engine.mem._staleness_memo is memo


def test_ozma_context_http_rejects_memory_bound_to_another_checkout(repo, server, monkeypatch):
    instance, engine = server
    monkeypatch.setattr(engine.mem, "root", repo.parent)
    status, result = _context(instance, {"task": "add", "allow_stale": True})
    assert status == 500 and result["error"]["code"] == "context_unavailable"


def test_ozma_context_http_withholds_snapshot_from_another_checkout(repo, server):
    instance, engine = server
    repo_node = next(node for node in engine.mem.nodes.values() if node["type"] == "Repo")
    repo_node["attrs"]["root"] = str(repo.parent)
    status, result = _context(instance, {"task": "add", "allow_stale": True})
    assert status == 200 and result["ok"] is False and result["items"] == []
    assert result["snapshot"] == {
        "freshness": "unknown",
        "root_mismatch": True,
        "verification_errors": ["snapshot does not belong to the selected repository"],
    }


def test_ozma_context_never_reads_outside_symlink_replacing_indexed_source(repo, server):
    instance, _engine = server
    outside = repo.parent / "outside.py"
    outside.write_text("OUTSIDE_CONTEXT_CANARY = 'private'\n", encoding="utf-8")
    source = repo / "pkg/core.py"
    source.unlink()
    source.symlink_to(outside)

    status, result = _context(instance, {"task": "add core.py", "allow_stale": True})
    assert status == 200 and result["ok"] is True
    assert result["freshness"] == "stale"
    assert "OUTSIDE_CONTEXT_CANARY" not in json.dumps(result)


def test_saturation_returns_503_and_health_still_works(repo: Path) -> None:
    class BlockingEngine:
        mem = None

        def __init__(self) -> None:
            self.started = threading.Event()
            self.release = threading.Event()
            self.closed = False

        def handle(self, args: dict[str, Any]) -> dict[str, Any]:
            self.started.set()
            self.release.wait(5)
            return {"ok": True, "op": args.get("op")}

        def close(self) -> None:
            self.closed = True

    engine = BlockingEngine()
    instance = engine_http.create_server(repo, port=0, token=TOKEN,
                                         engine=engine, max_concurrent=1)
    thread = threading.Thread(target=instance.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    first: list[tuple[int, dict[str, str], bytes]] = []
    try:
        worker = threading.Thread(
            target=lambda: first.append(_request(
                instance, "POST", engine_http.GRAPH_PATH,
                body={"op": "hello"})), daemon=True)
        worker.start()
        assert engine.started.wait(3)
        status, headers, payload = _request(
            instance, "POST", engine_http.GRAPH_PATH, body={"op": "hello"})
        assert status == 503 and headers["Retry-After"] == "1"
        assert _json(payload)["error"]["code"] == "saturated"
        status, _headers, _payload = _request(
            instance, "GET", engine_http.HEALTH_PATH, token=None)
        assert status == 200
        engine.release.set()
        worker.join(timeout=3)
        assert first and first[0][0] == 200
    finally:
        engine.release.set()
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


def test_internal_errors_are_contained(repo: Path) -> None:
    class BoomEngine:
        mem = None

        def handle(self, _args: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("sensitive internal detail")

        def close(self) -> None:
            pass

    instance = engine_http.create_server(repo, port=0, token=TOKEN,
                                         engine=BoomEngine())
    thread = threading.Thread(target=instance.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        status, _headers, payload = _request(
            instance, "POST", engine_http.GRAPH_PATH, body={"op": "hello"})
        assert status == 500
        body = _json(payload)
        assert body["error"]["code"] == "internal_error"
        assert b"sensitive" not in payload and b"RuntimeError" not in payload
        assert "nodes" not in body and "rows" not in body
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=3)


# --------------------------------------------------------------------------- #
# read-only boundary, logging and shutdown
# --------------------------------------------------------------------------- #
def test_http_calls_do_not_write_or_execute_and_do_not_log_the_token(
        repo: Path, server, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    instance, _engine = server
    caplog.set_level(logging.INFO, logger="ozagia.engine_http")

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the HTTP transport must not run tests or write files")

    monkeypatch.setattr("ozagia.check.run_tests", forbidden)
    monkeypatch.setattr("ozagia.edit.txn.write_source", forbidden)
    before = {
        path.relative_to(repo).as_posix(): path.read_bytes()
        for path in repo.rglob("*") if path.is_file()
        and ".ozagia" not in path.parts and ".git" not in path.parts
    }
    status, hello = _graph(instance, {"op": "hello"})
    assert status == 200
    sid = hello["sid"]
    for op, extra in (
        ("find", {"q": "add"}),
        ("outline", {"key": "sym:pkg/core.py::add"}),
        ("expand", {"keys": ["sym:pkg/core.py::add"], "edges": ["callers"]}),
        ("impact", {"keys": ["sym:pkg/core.py::add"]}),
        ("tests", {"key": "sym:pkg/core.py::add"}),
        ("context", {"task": "add", "budget": 400}),
        ("shape", {}),
    ):
        status, result = _graph(instance, {"op": op, "session": sid, **extra})
        assert status == 200 and "e" not in result, (op, result)
        assert TOKEN.encode() not in json.dumps(result).encode()
    status, _ = _context(instance, {"task": "add", "budget_tokens": 100})
    assert status == 200
    status, bye = _graph(instance, {"op": "bye", "session": sid})
    assert status == 200 and bye["bye"] == 1
    after = {
        path.relative_to(repo).as_posix(): path.read_bytes()
        for path in repo.rglob("*") if path.is_file()
        and ".ozagia" not in path.parts and ".git" not in path.parts
    }
    assert before == after
    assert TOKEN not in caplog.text
    for op in ("edit", "create", "check", "refresh"):
        status, rejected = _graph(instance, {"op": op, "session": sid})
        assert status == 200 and "e" in rejected
        assert "unknown op" in rejected["e"]


def test_owned_engine_and_server_close_cleanly(repo: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OZAGIA_ENGINE_SPEC", "0")
    build_index(repo, state_path(repo, "graph.json"), include_docs="features",
                include_git=False)
    instance = engine_http.create_server(repo, port=0, token=TOKEN)
    assert instance.owns_engine is True
    assert instance.port > 0
    thread = threading.Thread(target=instance.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    status, _headers, _payload = _request(
        instance, "GET", engine_http.HEALTH_PATH, token=None)
    assert status == 200
    engine = instance.engine
    instance.shutdown()
    instance.server_close()
    instance.close_engine()
    thread.join(timeout=3)
    assert thread.is_alive() is False
    assert engine.spec_worker is None


@pytest.mark.parametrize("mode", ["http", "http-json", "https-json"])
def test_cli_serve_port_zero_prints_the_chosen_port_and_stops_on_sigterm(
        repo: Path, request: pytest.FixtureRequest, mode: str) -> None:
    build_index(repo, state_path(repo, "graph.json"), include_docs="features",
                include_git=False)
    env = os.environ.copy()
    env[engine_http.TOKEN_ENV] = TOKEN
    env["OZAGIA_ENGINE_SPEC"] = "0"
    env.pop("OZAGIA_STATE_DIR", None)
    command = [sys.executable, "-m", "ozagia", "engine", "serve",
               "--root", str(repo), "--port", "0"]
    ready_json = mode.endswith("-json")
    pin = None
    if mode == "https-json":
        cert, key, pin = request.getfixturevalue("tls_files")
        command.extend(["--tls-cert", str(cert), "--tls-key", str(key)])
    if ready_json:
        command.append("--ready-json")
    proc = subprocess.Popen(
        command,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try:
        lines: list[str] = []
        deadline = time.monotonic() + 15
        port = None
        while time.monotonic() < deadline:
            ready, _w, _x = select.select([proc.stdout], [], [], 0.2)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            line = proc.stdout.readline()
            if not line:
                break
            lines.append(line)
            if ready_json:
                try:
                    readiness = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if readiness.get("event") == "ready":
                    expected = {
                        "schema": engine_http.READINESS_SCHEMA,
                        "event": "ready",
                        "protocol": engine_http.PROTOCOL if pin is None else engine_http.SDK_PROTOCOL,
                        "pid": proc.pid,
                        "host": "127.0.0.1",
                        "port": readiness["port"],
                    }
                    if pin is not None:
                        expected.update(origin=f"https://127.0.0.1:{readiness['port']}",
                                        certificate_sha256=pin, repository_id=str(repo))
                    assert readiness == expected
                    port = readiness["port"]
                    break
            elif "http://127.0.0.1:" in line:
                # The first status line already contains the selected port.
                # Avoid waiting for the second line with select(): TextIO may
                # have buffered it from the same pipe read, leaving no bytes
                # available to select even though readline() could return it.
                port = int(line.split("http://127.0.0.1:", 1)[1]
                           .split("/", 1)[0])
                break
        assert port is not None, "".join(lines)
        assert port > 0
        live_server = type("S", (), {"server_address": ("127.0.0.1", port), "port": port})()
        status, _headers, payload = _request(live_server, "GET", engine_http.HEALTH_PATH,
                                             token=None, tls_pin=pin)
        assert status == 200 and _json(payload)["ok"] is True
        if pin is not None:
            status, _, payload = _request(live_server, "POST", engine_http.CONTEXT_PATH,
                                          tls_pin=pin, body={"task": "add", "allow_stale": True})
            result = _json(payload)
            assert status == 200 and result["ok"] is True, result
            assert result["snapshot"]["root"] == result["snapshot"]["snapshot_root"] == str(repo)
            assert result["items"] == []  # No files were approved.
        proc.terminate()
        proc.wait(timeout=10)
        assert proc.returncode == 0
        remainder = proc.stdout.read() + proc.stderr.read()
        combined = "".join(lines) + remainder
        assert TOKEN not in combined
        if ready_json:
            if pin is None:
                assert str(repo) not in combined
            assert len(lines) == 1
            assert json.loads(lines[0])["port"] == port
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_cli_registers_engine_serve_and_token() -> None:
    parser = cli.build_parser()
    serve = parser.parse_args(["engine", "serve", "--port", "0"])
    assert serve.command == "engine" and serve.action == "serve"
    assert serve.port == 0 and serve.host == "127.0.0.1"
    assert serve.allow_remote is False
    assert serve.ready_json is False
    ready = parser.parse_args(["engine", "serve", "--port", "0", "--ready-json"])
    assert ready.ready_json is True
    token = parser.parse_args(["engine", "token", "--root", "/tmp/x"])
    assert token.command == "engine" and token.action == "token"


def test_standalone_cli_passes_ready_json_option(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(engine_http, "serve", lambda *args, **kwargs: calls.append(kwargs))
    assert engine_http.main([
        "serve", "--root", str(tmp_path), "--port", "0", "--ready-json"
    ]) == 0
    assert calls and calls[0]["ready_json"] is True
