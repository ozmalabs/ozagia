from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest

from ozagia.integrations.outcomes.local_ntfy import (
    LocalNtfyError,
    LocalNtfyNotifier,
)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _serve(handler_type):
    server = _Server(("127.0.0.1", 0), handler_type)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_publish_uses_local_topic_and_validates_receipt() -> None:
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers, raw))
            topic = urlsplit(self.path).path.lstrip("/")
            body = json.dumps({
                "event": "message", "topic": topic,
                "id": "receipt-1", "time": 1_798_000_000,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server, thread = _serve(Handler)
    try:
        port = server.server_address[1]
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{port}", "ozagia_test_abc123")
        receipt = notifier.send("Ozagia local test", "Local delivery check.")
        with pytest.raises(LocalNtfyError, match="not available"):
            notifier.lookup_cached_message(
                receipt.message_id, expected_sequence_id="journal-notification",
                expected_content_sha256="0" * 64)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert receipt.topic == "ozagia_test_abc123"
    assert receipt.message_id == "receipt-1"
    assert receipt.published_at == 1_798_000_000
    assert len(received) == 1
    path, headers, raw = received[0]
    assert urlsplit(path).path == "/ozagia_test_abc123"
    assert parse_qs(urlsplit(path).query) == {"title": ["Ozagia local test"]}
    assert headers["Cache"] == "no"
    assert raw == b"Local delivery check."


def test_server_default_cache_is_explicit_and_exact_receipt_can_be_verified() -> None:
    requests = []
    title = "Review task"
    message = "Please review this item."
    digest = hashlib.sha256((title + "\0" + message).encode()).hexdigest()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append(("POST", self.path, self.headers, raw))
            topic = urlsplit(self.path).path.lstrip("/")
            body = json.dumps({"event": "message", "topic": topic,
                               "id": "cached-message", "time": 456}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            requests.append(("GET", self.path, self.headers, b""))
            parsed = urlsplit(self.path)
            topic = parsed.path.split("/")[1]
            body = (json.dumps({"event": "message", "topic": topic,
                                "id": "cached-message", "time": 456,
                                "sequence_id": "journal-notification",
                                "title": title, "message": message}) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server, thread = _serve(Handler)
    try:
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{server.server_address[1]}", "cache_topic",
            cache_mode="server-default")
        sent = notifier.send(title, message,
                             sequence_id="journal-notification")
        found = notifier.lookup_cached_message(
            sent.message_id, expected_sequence_id="journal-notification",
            expected_content_sha256=digest)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert found == sent
    assert requests[0][0] == "POST"
    assert "Cache" not in requests[0][2]
    assert requests[0][2]["X-Sequence-Id"] == "journal-notification"
    assert requests[1][0] == "GET"
    assert urlsplit(requests[1][1]).path == "/cache_topic/json"
    assert parse_qs(urlsplit(requests[1][1]).query) == {
        "poll": ["1"], "id": ["cached-message"]}


@pytest.mark.parametrize("mismatch", ["id", "topic", "sequence", "content", "event"])
def test_cached_lookup_refuses_nonexact_message(mismatch: str) -> None:
    title = "Review"
    message = "Check item."
    digest = hashlib.sha256((title + "\0" + message).encode()).hexdigest()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            topic = "other_topic" if mismatch == "topic" else "cache_topic"
            payload = {"event": "open" if mismatch == "event" else "message",
                       "topic": topic,
                       "id": "other-id" if mismatch == "id" else "cached-id",
                       "time": 123, "title": title,
                       "sequence_id": "other-sequence" if mismatch == "sequence"
                       else "journal-sequence",
                       "message": ("Different item." if mismatch == "content"
                                   else message)}
            raw = (json.dumps(payload) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args):
            pass

    server, thread = _serve(Handler)
    try:
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{server.server_address[1]}", "cache_topic")
        with pytest.raises(LocalNtfyError):
            notifier.lookup_cached_message(
                "cached-id", expected_sequence_id="journal-sequence",
                expected_content_sha256=digest)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_cached_lookup_refuses_content_digest_mismatch() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            raw = (json.dumps({"event": "message", "topic": "cache_topic",
                               "id": "cached-id", "time": 123,
                                   "sequence_id": "journal-sequence",
                               "title": "Different", "message": "message"})
                   + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args):
            pass

    server, thread = _serve(Handler)
    try:
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{server.server_address[1]}", "cache_topic")
        with pytest.raises(LocalNtfyError, match="content"):
            notifier.lookup_cached_message(
                "cached-id", expected_sequence_id="journal-sequence",
                expected_content_sha256="0" * 64)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("origin", [
    "https://127.0.0.1:8123",
    "http://192.168.40.215:8123",
    "http://ntfy.sh:80",
    "http://localhost:8080",
    "http://user:pass@127.0.0.1:8080",
    "http://127.0.0.1:8080/prefix",
    "http://127.0.0.1",
])
def test_rejects_nonliteral_or_nonloopback_origins(origin: str) -> None:
    with pytest.raises(LocalNtfyError, match="loopback"):
        LocalNtfyNotifier(origin, "local-test")


@pytest.mark.parametrize("value", [
    "", "not a topic", "topic/path", "bad?topic", "a" * 65,
])
def test_rejects_invalid_topics(value: str) -> None:
    with pytest.raises(LocalNtfyError, match="topic"):
        LocalNtfyNotifier("http://127.0.0.1:8080", value)


def test_rejects_header_injection_before_network_request() -> None:
    notifier = LocalNtfyNotifier("http://127.0.0.1:9", "local-test")
    with pytest.raises(LocalNtfyError, match="control characters"):
        notifier.send("safe\r\nX-Forwarded-Host: bad", "body")


def test_rejects_redirect_without_following_it() -> None:
    external_hits = []

    class Destination(BaseHTTPRequestHandler):
        def do_POST(self):
            external_hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    dest, dest_thread = _serve(Destination)

    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{dest.server_address[1]}/external")
            self.end_headers()

        def log_message(self, *_args):
            pass

    redirect, redirect_thread = _serve(Redirect)
    try:
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{redirect.server_address[1]}", "local-test")
        with pytest.raises(LocalNtfyError, match="HTTP 302"):
            notifier.send("test", "body")
    finally:
        redirect.shutdown()
        dest.shutdown()
        redirect.server_close()
        dest.server_close()
        redirect_thread.join(timeout=2)
        dest_thread.join(timeout=2)
    assert external_hits == []


def test_rejects_mismatched_server_receipt() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({
                "event": "message", "topic": "other-topic",
                "id": "receipt-1", "time": 1,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server, thread = _serve(Handler)
    try:
        notifier = LocalNtfyNotifier(
            f"http://127.0.0.1:{server.server_address[1]}", "local-test")
        with pytest.raises(LocalNtfyError, match="does not match"):
            notifier.send("test", "body")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
