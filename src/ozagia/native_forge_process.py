"""One child-owned loopback listener per fixed-role rehearsal controller."""

import json
import select
import socket
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from .native_forge import Client
from .native_forge_tls import _prepare, _server_context
from .native_forge_transport import _ROLES, _ReviewClient, _granted, _listen, _read


def _serve():
    # stdin and stdout are the same private socket. EOF also covers parent loss.
    root, actor, directory = json.loads(sys.stdin.buffer.readline(16384))
    if actor not in _ROLES:
        raise PermissionError("invalid rehearsal identity")
    host = Client(root, actor, authorize=_granted)
    with ExitStack() as stack:
        server = _listen(stack, host, _server_context(Path(directory)))
        sys.stdout.buffer.write(server.server_address[1].to_bytes(2) + server.key)
        sys.stdout.buffer.flush()
        while True:
            ready, _, _ = select.select([sys.stdin, server], [], [])
            if sys.stdin in ready:
                return
            server.handle_request()


def _reap(owner):
    try:
        owner.wait(timeout=10)
    except subprocess.TimeoutExpired:
        owner.kill()
        owner.wait()


def connect_fixture(stack, root, actor):
    """Only for the UI's disposable ledger; never substitute for a live authorizer."""
    if actor not in _ROLES:
        raise PermissionError("expected rehearsal reviewer or integrator")
    root = Path(root).absolute()
    with ExitStack() as pending:
        with TemporaryDirectory(prefix="ozagia-review-") as tmp:
            _, tls = _prepare(Path(tmp))
            control, child = socket.socketpair()
            with child:
                try:
                    owner = subprocess.Popen(
                        [sys.executable, "-I", "-m", "ozagia.native_forge_process"],
                        stdin=child, stdout=child, stderr=subprocess.DEVNULL,
                    )
                    pending.callback(_reap, owner)
                finally:
                    pending.callback(control.close)
            control.settimeout(5)
            control.sendall(json.dumps([str(root), actor, tmp]).encode() + b"\n")
            ready = _read(control, 34, monotonic() + 5)
        port = int.from_bytes(ready[:2])
        remote = _ReviewClient(root, actor, port, ready[2:], tls, owner)
        stack.enter_context(pending.pop_all())
        return remote


if __name__ == "__main__":
    _serve()
