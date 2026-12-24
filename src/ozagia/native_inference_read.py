"""Single-use loopback chat fixture for the disposable inference controller."""

import fcntl
import json
import os
from decimal import Decimal
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
from threading import Thread

from ozagia.core.intent_assignment import AssignmentResult, Authority, LocalAssignmentOwner


TASK = 'loopback-question'
MODEL = 'edge/code'
PROMPT = 'Which project is named in “Project: Atlas”?'
_PATH = '/v1/chat/completions'
_REQUEST = json.dumps(dict(model=MODEL, messages=[dict(role='user', content=PROMPT)],
                           max_tokens=4, stream=False)).encode()


def _completion(ident):
    return dict(id=ident, model=MODEL, choices=[dict(message=dict(role='assistant', content='Atlas'),
                                                     finish_reason='stop')],
                usage=dict(prompt_tokens=9, completion_tokens=1, total_tokens=10))


def _receipt(reply):
    usage = reply['usage']
    return dict(assignment_id=reply['id'], task_id=TASK, principal='operator', policy_revision='7',
                read_only=True, deployment=MODEL, outcome=reply['choices'][0]['message']['content'],
                usage=usage, actual_spend=str(Decimal('0.02') * usage['total_tokens']))


def _exchange(root, ident, drop):
    """Accept exactly one request. Persist endpoint evidence before sending any reply."""
    class Handler(BaseHTTPRequestHandler):
        timeout = 1

        def log_message(self, *args):
            pass

        def do_POST(self):
            if (self.path != _PATH or self.headers.get('X-Assignment') != ident
                    or self.headers.get('Content-Length') != str(len(_REQUEST))
                    or self.rfile.read(len(_REQUEST)) != _REQUEST):
                return
            reply = _completion(ident)
            with (root / 'loopback-receipt.json').open('x', encoding='utf-8') as stream:
                json.dump(_receipt(reply), stream)
                stream.flush()
                os.fsync(stream.fileno())
            if drop:
                return  # Close the connection without an HTTP status line.
            body = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with TCPServer(('127.0.0.1', 0), Handler) as server:
        server.timeout = 1
        client = HTTPConnection(*server.server_address, timeout=2)
        worker = Thread(target=server.handle_request, daemon=True)
        worker.start()
        try:
            client.request('POST', _PATH, _REQUEST, {'Content-Type': 'application/json', 'X-Assignment': ident})
            with client.getresponse() as response:
                return response.status == 200 and json.loads(response.read(4097)) == _completion(ident)
        finally:
            client.close()
            worker.join(timeout=1)


def reconcile(root, ident):
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError('ambiguous endpoint receipt')
        return fields

    def lookup(key):
        with (root / 'loopback-receipt.json').open('rb') as stream:
            data = stream.read(4097)
        if len(data) > 4096:
            return None
        receipt = json.loads(data.decode('utf-8'), object_pairs_hook=unique_fields)
        expected = _receipt(_completion(key))
        return receipt if json.dumps(receipt, sort_keys=True) == json.dumps(expected, sort_keys=True) else None

    owner = LocalAssignmentOwner(root / 'assignments.db', None)
    return owner.reconcile(ident, owner_lookup=lookup)


def run(root, policy, catalog, *, drop):
    # Serialize even stale confirmations from separate clients. A completed
    # read frees enough budget for another reservation, so the cap alone is
    # insufficient. The OS releases the lock if this client dies mid-request.
    with (root / 'loopback.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        owner = LocalAssignmentOwner(root / 'assignments.db', None)
        if any(row['task'] == TASK for row in owner.recover()) or (root / 'loopback-receipt.json').exists():
            return AssignmentResult('blocked', reason='Loopback read already attempted · no replay')
        return _dispatch_once(root, policy, catalog, drop)


def _dispatch_once(root, policy, catalog, drop):
    acknowledged = False

    def dispatch(deployment, task):
        nonlocal acknowledged
        if (deployment, task) != (MODEL, TASK):
            return
        # The driver receives a task key. Bind the endpoint to its durable reservation.
        charge, = [row for row in owner.recover() if row['task'] == TASK]
        if charge['state'] == charge['budget_state'] == 'reserved':
            acknowledged = _exchange(root, charge['id'], drop)
        # Only reconcile() can replace the maximum with actual spend. Leave
        # the reservation uncertain until the separate receipt is validated.

    owner = LocalAssignmentOwner(root / 'assignments.db', dispatch)
    result = owner.assign(authority=Authority('operator', TASK, '7', True, True, True),
                          task='question', policy=policy, catalog=catalog, capability='answer',
                          max_cost=0.60, ttl=10, enabled=True)
    if acknowledged and result.status == 'unknown':
        return reconcile(root, result.assignment_id)
    return result
