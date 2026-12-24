"""Trusted local test harness only. No configurable bind address or project path."""
import hmac
import json
import multiprocessing as mp
import secrets
import socket
from contextlib import ExitStack, contextmanager
from multiprocessing.connection import wait

from ozagia import native_fencing as drill


def _send(sock, message):
    sock.sendall(json.dumps(message, allow_nan=False).encode() + b'\n')


def _read(stream):
    frame = stream.readline(4096)
    if not frame:
        raise EOFError
    if not frame.endswith(b'\n'):
        raise ValueError('invalid frame')
    return json.loads(frame)


def _proof(key, nonce, name):
    return hmac.digest(key, f'{nonce}:{name}'.encode(), 'sha256').hex()


def _accept(listener, keys, peers):
    sock, _ = listener.accept()
    sock.settimeout(5)
    stream = sock.makefile('rb')
    try:
        nonce = secrets.token_hex(32)
        _send(sock, nonce)
        name, proof = _read(stream)
        if (name not in keys or any(name == n for n, _ in peers.values()) or
                not hmac.compare_digest(_proof(keys[name], nonce, name), proof)):
            raise ValueError('authentication failed')
        _send(sock, 'connected')
        peers[sock] = name, stream
    except (EOFError, OSError, TypeError, ValueError):
        stream.close()
        sock.close()


def _serve(control, demo, keys):
    with drill._owner(demo) as owner, socket.create_server(('127.0.0.1', 0)) as listener:
        actions = {'review': owner.review, 'confirm': owner.confirm, 'lookup': owner.reconcile}
        peers = {}
        paused = drop = None
        control.send(listener.getsockname())
        while True:
            ready = wait([control, listener, *(s for s, (n, _) in peers.items() if n != paused)])
            if control in ready:
                op, arg = control.recv()
                if op == 'stop':
                    for sock, (_, stream) in peers.items():
                        stream.close()
                        sock.close()
                    return
                try:
                    if op == 'switch':
                        result = owner.switch(arg)
                    elif op == 'rollback':
                        result = owner.switch(None, rollback=True)
                    elif op == 'pause':
                        paused = arg
                        result = True
                    elif op == 'drop':
                        drop = arg
                        result = True
                    else:
                        raise AssertionError(op)
                except ValueError as exc:
                    result = {'denied': str(exc)}
                control.send(result)
                continue
            if listener in ready:
                _accept(listener, keys, peers)
                continue
            sock = ready[0]
            name, stream = peers[sock]
            try:
                op, arg = _read(stream)
                try:
                    if op not in actions:
                        raise ValueError('client command denied')
                    result = actions[op](name, arg)
                except (KeyError, TypeError, ValueError) as exc:
                    result = {'denied': str(exc)}
                if op == 'confirm' and drop == name and result.get('status') == 'committed':
                    drop = None
                else:
                    _send(sock, result)
                    continue
            except (EOFError, ConnectionError, TimeoutError, ValueError):
                pass
            stream.close()
            sock.close()
            del peers[sock]
            if name == owner.writer:
                owner.switch(None)


def _client(control, address, name, key):
    while True:
        with socket.create_connection(address, timeout=10) as sock, sock.makefile('rb') as stream:
            _send(sock, [name, _proof(key, _read(stream), name)])
            try:
                control.send(_read(stream))
            except EOFError:
                control.send('authentication failed')
                return
            while True:
                command = control.recv()
                if command is None:
                    return
                _send(sock, command)
                control.send('sent')
                try:
                    control.send(_read(stream))
                except EOFError:
                    control.send('disconnected')
                    break  # Reauthenticate; never resubmit the command.


class _Peer:
    def __init__(self, stack, target, *args):
        ctx = mp.get_context('spawn')
        pipe, child = ctx.Pipe()
        self.pipe = stack.enter_context(pipe)
        self.process = ctx.Process(target=target, args=(child, *args))
        with child:
            self.process.start()
        stack.callback(self.close)
        self.client = target is _client
        self.ready = self.receive()

    def receive(self):
        if not self.pipe.poll(15):
            raise TimeoutError('drill process did not respond')
        return self.pipe.recv()

    def send(self, op, arg=None):
        self.pipe.send((op, arg))
        if self.client and self.receive() != 'sent':
            raise RuntimeError('request not sent')

    def __call__(self, op, arg=None):
        self.send(op, arg)
        return self.receive()

    def close(self):
        if self.process.is_alive():
            try:
                self.pipe.send(None if self.client else ('stop', None))
            except BrokenPipeError:
                pass
        self.process.join(5)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()
        if self.process.exitcode:
            raise RuntimeError(f'drill process exited {self.process.exitcode}')


@contextmanager
def connected(demo):
    with ExitStack() as stack:
        keys = {name: secrets.token_bytes(32) for name in drill.CLIENTS}
        admin = _Peer(stack, _serve, demo, keys)
        clients = [_Peer(stack, _client, admin.ready, name, key) for name, key in keys.items()]
        if any(peer.ready != 'connected' for peer in clients):
            raise RuntimeError('client authentication failed')
        yield admin, *clients
