"""Short-lived smart HTTPS endpoint for the Atlas fixture."""

from contextlib import contextmanager
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import selectors
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory


REPO = '/atlas.git'
READ = 'git-upload-pack'
WRITE = 'git-receive-pack'
ENV = dict(PATH=os.defpath, GIT_DIR='.', GIT_CONFIG_NOSYSTEM='1',
           GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='',
           GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0')


@contextmanager
def endpoint(repo, update=None, *, drop=False):
    from .native_forge_tls import _prepare
    # Bind before spawning so no port discovery or startup handshake is needed.
    token = secrets.token_hex(32)
    with socket.socket() as listener, TemporaryDirectory(prefix='atlas-tls-') as tmp:
        directory = Path(tmp).resolve()
        _prepare(directory)
        listener.bind(('127.0.0.1', 0))
        listener.listen(4)
        url = f'https://127.0.0.1:{listener.getsockname()[1]}{REPO}'
        with subprocess.Popen(
            [sys.executable, '-I', '-S', str(Path(__file__).resolve()), str(listener.fileno()), str(directory)],
            cwd=repo.path, env=ENV, pass_fds=(listener.fileno(),), stdin=subprocess.PIPE,
        ) as child:
            listener.close()
            try:
                child.stdin.write(json.dumps([token, update, drop]).encode() + b'\n')
                child.stdin.flush()
                yield url, token, directory
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()


def transfer(repo, connection, command, *refs, options=()):
    url, token, directory = connection
    # Keep the bearer out of argv, URLs and the repository config.
    env = dict(ENV, GIT_ALLOW_PROTOCOL='https', GIT_CONFIG_COUNT='1',
               GIT_SSL_CAINFO=str(directory / 'serverAuth.crt'),
               GIT_SSL_CERT=str(directory / 'clientAuth.crt'), GIT_SSL_KEY=str(directory / 'clientAuth.key'),
               GIT_CONFIG_KEY_0='http.extraHeader', GIT_CONFIG_VALUE_0='Authorization: Bearer ' + token)
    return subprocess.run(
        ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'http.followRedirects=false',
         '-c', 'credential.helper=', '-c', 'protocol.version=0', command,
         *options, url, *refs], cwd=repo.path, env=env, capture_output=True, check=True, timeout=15,
    ).stdout.decode().strip()


def _allowed(body, update):
    # Accept only a single unsigned v0 command, then flush and the pack.
    try:
        size = int(body[:4], 16)
    except ValueError:
        return False
    command = body[4:size]
    expected = f'{update[0]} {update[1]} refs/heads/main'.encode()
    return (body[:4] == f'{size:04x}'.encode() and command.startswith(expected + b'\0')
            and b'\n' not in command and body[size:size+4] == b'0000')


class _Git(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_one_request(self):
        self.request.settimeout(3)
        super().handle_one_request()

    def do_GET(self):
        token, update, drop = self.server.policy
        auth = self.headers.get_all('Authorization', [])
        if len(auth) != 1 or not compare_digest(auth[0].encode(), b'Bearer ' + token.encode()):
            return self.send_error(403)
        advertise = self.command == 'GET'
        for service in ([READ, WRITE] if update else [READ]):
            path = f'{REPO}/info/refs?service={service}' if advertise else f'{REPO}/{service}'
            if self.path == path:
                break
        else:
            return self.send_error(404)
        args = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'receive.denyDeletes=true',
                '-c', 'receive.denyNonFastForwards=true', '-c', 'receive.fsckObjects=true',
                service[4:], '--stateless-rpc']
        body = prefix = b''
        if advertise:
            args.append('--advertise-refs')
            line = f'# service={service}\n'.encode()
            prefix = f'{len(line)+4:04x}'.encode() + line + b'0000'
        else:
            length = self.headers.get('Content-Length', '')
            if (self.headers.get('Content-Type') != f'application/x-{service}-request'
                    or 'Transfer-Encoding' in self.headers or len(length) > 7
                    or not length.isascii() or not length.isdigit() or int(length) > 1048576):
                return self.send_error(400)
            body = self.rfile.read(int(length))
            if len(body) != int(length) or (service == WRITE and not _allowed(body, update)):
                return self.send_error(403)
        try:
            result = subprocess.run([*args, '.'], input=body, capture_output=True,
                                    env=ENV, check=True, timeout=4)
        except (OSError, subprocess.SubprocessError):
            return self.send_error(500)
        if drop and service == WRITE and not advertise:
            return  # Close the connection after receive-pack, before the status report.
        self.send_response(200)
        suffix = 'advertisement' if advertise else 'result'
        self.send_header('Content-Type', f'application/x-{service}-{suffix}')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(prefix) + len(result.stdout)))
        self.end_headers()
        self.wfile.write(prefix + result.stdout)

    do_POST = do_GET


class _Receiver(HTTPServer):
    def get_request(self):
        client, address = super().get_request()
        client.settimeout(3)
        try:
            return self.context.wrap_socket(client, server_side=True), address
        except BaseException:
            client.close()
            raise


if __name__ == '__main__':
    with _Receiver(('127.0.0.1', 0), _Git, bind_and_activate=False) as server:
        directory = Path(sys.argv[2])
        server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.context.verify_mode = ssl.CERT_REQUIRED
        server.context.load_cert_chain(directory / 'serverAuth.crt', directory / 'serverAuth.key')
        server.context.load_verify_locations(cafile=directory / 'clientAuth.crt')
        server.socket.close()
        server.socket = socket.socket(fileno=int(sys.argv[1]))
        server.policy = json.loads(sys.stdin.buffer.readline())
        with selectors.DefaultSelector() as selector:
            selector.register(sys.stdin, selectors.EVENT_READ)
            selector.register(server, selectors.EVENT_READ)
            while True:
                ready = selector.select()
                if any(key.fileobj is sys.stdin for key, _ in ready):
                    break
                server.handle_request()
