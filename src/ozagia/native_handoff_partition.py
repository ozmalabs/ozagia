"""Frame loss on one trusted loopback drill connection. No authentication keys."""
import socket
from multiprocessing.connection import wait


def _frame(stream):
    data = stream.readline(4096)
    if not data.endswith(b'\n'):
        raise EOFError('incomplete drill frame')
    return data


def _relay(control, address):
    """Pass the handshake through, then cut one direction of the next exchange.

    The client has one outstanding RPC. Keep both ends open while isolated so
    the owner cannot rely on detecting a disconnect to revoke authority.
    """
    if address[0] != '127.0.0.1':
        raise ValueError('loopback only')
    with socket.create_server(('127.0.0.1', 0)) as listener:
        control.send(listener.getsockname())
        while True:
            if control in wait([control, listener]):
                if control.recv() == ('stop', None):
                    return
                raise ValueError('no client')
            client, _ = listener.accept()
            with (
                client, socket.create_connection(address, timeout=5) as owner,
                client.makefile('rb') as requests, owner.makefile('rb') as replies,
            ):
                client.settimeout(5)
                client.sendall(_frame(replies))
                owner.sendall(_frame(requests))
                client.sendall(_frame(replies))
                loss = None
                while True:
                    if control in wait([control, client]):
                        op, arg = control.recv()
                        if op == 'stop':
                            return
                        if op != 'cut' or arg not in ('request', 'reply') or loss:
                            raise ValueError('invalid partition command')
                        loss = arg
                        control.send('armed')
                        continue
                    try:
                        request = _frame(requests)
                    except EOFError:
                        break
                    if loss != 'request':
                        owner.sendall(request)
                        reply = _frame(replies)
                        if loss is None:
                            client.sendall(reply)
                            continue
                    control.send(('isolated', loss))
                    command = control.recv()
                    if command == ('stop', None):
                        return
                    if command != ('heal', None):
                        raise ValueError('expected heal')
                    # Drain the old session before the client sees EOF and
                    # reconnects. Never release a discarded frame on recovery.
                    owner.shutdown(socket.SHUT_WR)
                    if replies.read(1):
                        raise ValueError('unexpected owner traffic')
                    control.send('healed')
                    break
