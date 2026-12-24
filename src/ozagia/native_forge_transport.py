"""Loopback RPC for the disposable Shared review rehearsal only."""

import hmac
import json
import re
import secrets
import socket
from socketserver import BaseRequestHandler, TCPServer
from threading import Thread
from time import monotonic

from .native_forge import Client
from .native_forge_tls import _contexts

_LOCAL = "127.0.0.1"
_REQUEST = 16 * 1024
_RESPONSE = 1024 * 1024
_REVIEWER = {"read", "review", "comment"}
_ROLES = {"bea": _REVIEWER, "cy": _REVIEWER, "host": {"read", "integrate"}}


def _granted(actor, action):
    # Integration also rechecks the fixture CI and both voters under the host lock.
    return (actor == "ci" and action == "check") or action in _ROLES.get(actor, ())


def _read(sock, size, deadline):
    data = bytearray()
    while len(data) < size:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("review RPC timed out")
        sock.settimeout(remaining)
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("review RPC disconnected")
        data.extend(chunk)
    return bytes(data)


def _send(sock, key, context, value, limit):
    body = json.dumps(value, allow_nan=False).encode()
    if len(body) > limit:
        raise ValueError("review RPC size limit")
    tag = hmac.digest(key, context + body, "sha256")
    sock.sendall(len(body).to_bytes(4) + tag + body)
    return tag


def _receive(sock, key, context, limit, timeout):
    deadline = monotonic() + timeout
    size = int.from_bytes(_read(sock, 4, deadline))
    if size > limit:
        raise ValueError("review RPC size limit")
    tag = _read(sock, 32, deadline)
    body = _read(sock, size, deadline)
    if not hmac.compare_digest(tag, hmac.digest(key, context + body, "sha256")):
        raise PermissionError("invalid review RPC authentication")
    return json.loads(body.decode()), tag


def _dispatch(client, request):
    if not isinstance(request, list) or not request or request[0] != client.actor:
        raise PermissionError("identity mismatch")
    client.require("read")
    match request[1:]:
        case ["view"]:
            return client.view()
        case ["diff", str(point), offset] if type(offset) is int:
            return client.diff(point, offset)
        case ["require", str(action)] if action in ("read", "review", "comment", "integrate"):
            return client.require(action)
        case ["review", str(point), bool(approve), check] if isinstance(check, str | None):
            return client.review(point, approve=approve, check=check)
        case ["comment", str(point), str(key), start, end, str(body)] if (
            type(start) is int and type(end) is int
        ):
            return client.comment(point, key, start, end, body)
        case ['comment', str(point), str(key), start, end, str(body), str(request_id)] if (
            type(start) is int and type(end) is int
        ):
            return client.comment(point, key, start, end, body, request_id=request_id)
        case ["reply", str(point), str(key), tid, str(body)] if type(tid) is int:
            return client.reply(point, key, tid, body)
        case ["resolve", str(point), str(key), tid, bool(value)] if type(tid) is int:
            return client.resolve(point, key, tid, value)
        case ["integrate", str(point)]:
            return client.integrate(point)
    raise ValueError("invalid review request")


class _Handler(BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(2)
            with self.server.tls.wrap_socket(self.request, server_side=True) as sock:
                self._exchange(sock)
        except (OSError, ValueError, RecursionError):
            # Failed handshakes and invalid frames get no RPC response.
            return

    def _exchange(self, sock):
        key = self.server.key
        nonce = secrets.token_bytes(32)
        sock.sendall(nonce)
        request, tag = _receive(sock, key, b"request" + nonce, _REQUEST, 2)
        try:
            response = ["ok", _dispatch(self.server.client, request)]
        except PermissionError:
            response = ["denied", "operation denied"]
        except ValueError as exc:
            response = ["invalid", str(exc)]
        except (KeyError, TypeError, OSError):
            response = ["invalid", "review operation failed"]
        sock.settimeout(2)
        try:
            _send(sock, key, b"response" + tag, response, _RESPONSE)
        except ValueError:
            error = ["invalid", "review response too large; refresh before retrying"]
            _send(sock, key, b"response" + tag, error, _RESPONSE)


class _ReviewClient:
    def __init__(self, actor, port, key, tls, owner=None):
        self.actor = actor
        self._owner = owner
        self._port = port
        self._key = key
        self._tls = tls

    def _call(self, operation, *args):
        if self._owner is not None and self._owner.poll() is not None:
            raise ConnectionError("review owner exited")
        with self._tls.wrap_socket(socket.socket(), server_hostname=_LOCAL) as sock:
            sock.settimeout(5)
            sock.connect((_LOCAL, self._port))
            nonce = _read(sock, 32, monotonic() + 5)
            request = [self.actor, operation, *args]
            tag = _send(sock, self._key, b"request" + nonce, request, _REQUEST)
            (status, value), _ = _receive(sock, self._key, b"response" + tag, _RESPONSE, 10)
        if status == "denied":
            raise PermissionError(value)
        if status != "ok":
            raise ValueError(value)
        return value

    def view(self):
        state = self._call("view")
        if any(not re.fullmatch(r"change-[0-9a-f]{32}", item["id"]) for item in state["items"]):
            raise ValueError("invalid proposal id")
        return state

    def diff(self, expected, offset=0):
        return self._call("diff", expected, offset)

    def require(self, action):
        return self._call("require", action)

    def review(self, expected, *, approve, check=None):
        return self._call("review", expected, approve, check)

    def comment(self, expected, key, start, end, body, *, request_id=None):
        if request_id is not None:
            return self._call('comment', expected, key, start, end, body, request_id)
        return self._call("comment", expected, key, start, end, body)

    def reply(self, expected, key, thread, body):
        return self._call("reply", expected, key, thread, body)

    def resolve(self, expected, key, thread, resolved):
        return self._call("resolve", expected, key, thread, resolved)

    def integrate(self, expected):
        return self._call("integrate", expected)


def _listen(stack, host, server_tls):
    server = stack.enter_context(TCPServer((_LOCAL, 0), _Handler, bind_and_activate=False))
    server.tls = server_tls
    server.client = host
    server.key = secrets.token_bytes(32)
    server.server_bind()
    server.server_activate()
    return server


def connect(stack, client):
    """Bind one trusted fixture identity until its controller's stack closes."""
    if client.actor not in _ROLES:
        raise PermissionError("expected rehearsal reviewer or integrator")

    def granted(actor, action):
        return _granted(actor, action) and client._authorize(actor, action) is True

    host = Client(client.root, client.actor, authorize=granted)
    server_tls, client_tls = _contexts()
    server = _listen(stack, host, server_tls)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    stack.callback(thread.join)
    stack.callback(server.shutdown)
    return _ReviewClient(host.actor, server.server_address[1], server.key, client_tls)
