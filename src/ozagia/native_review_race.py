"""Extra fixed-role listeners for the disposable Harvest process rehearsal only."""

import secrets
from threading import Thread

from .native_forge_transport import _REQUEST, _RESPONSE, _ROLES, _Handler, _ReviewClient, _listen, _receive, _send
from .native_review_workspace import revise


def _dispatch(client, request):
    if not isinstance(request, list) or not request or request[0] != client.actor:
        raise PermissionError('identity mismatch')
    match request:
        case ['ada', 'revise', str(base), str(point), str(text)]:
            return revise(client, base, point, text)
        case ['ci', 'fixture_check', str(point)]:
            return client.check(point, passed=True, evidence='fixture:readme-check')
        case ['ci', 'fixture_check', str(point), str(request_id)]:
            return client.check(point, passed=True, evidence='fixture:readme-check', request_id=request_id)
    raise PermissionError('operation denied')


class _FixtureHandler(_Handler):
    # Keep these two operations outside the normal review RPC allowlist.
    def _exchange(self, sock):
        key = self.server.key
        nonce = secrets.token_bytes(32)
        sock.sendall(nonce)
        request, tag = _receive(sock, key, b'request' + nonce, _REQUEST, 2)
        try:
            response = ['ok', _dispatch(self.server.client, request)]
        except PermissionError:
            response = ['denied', 'operation denied']
        except ValueError as exc:
            response = ['invalid', str(exc)]
        sock.settimeout(2)
        _send(sock, key, b'response' + tag, response, _RESPONSE)


class FixturePeer(_ReviewClient):
    def revise(self, base, point, text):
        return self._call('revise', base, point, text)

    def fixture_check(self, point, *, request_id=None):
        if request_id is not None:
            return self._call('fixture_check', point, request_id)
        return self._call('fixture_check', point)


def listen(stack, workspace, actor, tls):
    """Start one listener on the temporary workspace; return private bootstrap data."""
    if actor not in _ROLES and actor not in ('ada', 'ci'):
        raise PermissionError('unknown rehearsal identity')
    server = _listen(stack, workspace._client(actor), tls)
    if actor in ('ada', 'ci'):
        server.RequestHandlerClass = _FixtureHandler
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    stack.callback(thread.join)
    stack.callback(server.shutdown)
    return server.server_address[1], server.key
