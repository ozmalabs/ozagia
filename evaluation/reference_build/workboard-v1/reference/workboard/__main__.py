"""Expose the same workboard operations through stdin and HTTP."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys

from .store import Rejected, execute


def request(db, operation, raw):
    try:
        return 200, execute(db, operation, json.loads(raw))
    except (ValueError, UnicodeError) as exc:
        code = exc.code if isinstance(exc, Rejected) else 'invalid'
        return {'invalid': 400, 'not_found': 404, 'conflict': 409}[code], {'error': {'code': code}}


def serve(db, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                size = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                size = -1
            if not self.path.startswith('/v1/') or not 0 < size <= 8 * 1024 * 1024:
                status, value = 400, {'error': {'code': 'invalid'}}
            else:
                status, value = request(db, self.path[4:], self.rfile.read(size))
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', required=True)
    parser.add_argument('operation')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    if args.operation == 'serve':
        serve(args.db, args.port)
        return 0
    status, value = request(args.db, args.operation, sys.stdin.buffer.read())
    print(json.dumps(value))
    return int(status != 200)


if __name__ == '__main__':
    raise SystemExit(main())
