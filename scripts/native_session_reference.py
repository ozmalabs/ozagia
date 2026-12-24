"""Offline N8 session comparison. Run with the checkout's virtualenv Python."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen


PROMPTS = ('Inspect remote ticket amber-417.', 'Inspect remote ticket blue-923.',
           'Check that ticket again: followup-651.')
REPLIES = ('scope-713', 'scope-249', 'scope-562')


def check(condition, detail):
    if not condition:
        raise RuntimeError(detail)


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/plan':
            inputs = body['prompt']
        elif self.path == '/v1/responses':
            inputs = json.dumps(body['input'])
        else:
            self.send_error(404)
            return
        seen = self.server.seen[self.path]
        reply = REPLIES[len(seen)]
        seen.append([text for text in (*PROMPTS, *REPLIES) if text in inputs])
        self.send_response(200)
        if self.path == '/plan':
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            plan = dict(goal=reply, kind='investigation', boundary='External access required',
                        workers=[dict(title='Check ticket', task='Read ticket', steps=1)])
            self.wfile.write(json.dumps(plan).encode())
            return
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        response = dict(id=f'resp_{len(seen)}', object='response')
        item = dict(id=f'msg_{len(seen)}', type='message', role='assistant', status='completed',
                    content=[dict(type='output_text', text=reply, annotations=[])])
        for event, fields in [
            ('response.created', dict(response=response)),
            ('response.output_item.done', dict(output_index=0, item=item)),
            ('response.completed', dict(response=dict(response, status='completed', output=[item]))),
        ]:
            data = json.dumps(dict(type=event, **fields))
            self.wfile.write(f'event: {event}\ndata: {data}\n\n'.encode())


def ozagia(url):
    from ozagia.harness.agent_service import AgentService, PROTOCOL
    from ozagia.harness.coordinator import Coordinator

    def plan(self, agent, prompt):
        check(agent == self.planner, agent)
        with urlopen(url + '/plan', json.dumps(dict(prompt=prompt)).encode(), timeout=5) as r:
            return r.read().decode()

    Coordinator.structured_turn = plan

    def call(op, **kwargs):
        return service.handle(dict(protocol=PROTOCOL, op=op, **kwargs))

    ids = []
    first_turn = None
    for i, prompt in enumerate(PROMPTS):
        service = AgentService(Path.cwd(), '/nonexistent', [])
        if i == 2:
            duplicate = call('submit', request=PROMPTS[0], session=ids[0], turn_id=first_turn)
            check(duplicate['duplicate'], duplicate)
        result = call('submit', request=prompt, session=ids[0] if i == 2 else None)
        if i == 0:
            first_turn = result['turn_id']
        ids.append(result['session'])
        service.thread.join(10)
        saved = call('session', session=ids[-1])
        check(saved['state'] == 'finished' and REPLIES[i] in str(saved['messages']), saved)
    check(ids[0] == ids[2] != ids[1], ids)
    rows = call('list')['sessions']
    check({r['session']: r['turns'] for r in rows} == {ids[0]: 2, ids[1]: 1}, rows)
    print(f'Ozagia protocol {PROTOCOL}: A B A, duplicate suppressed, listed turns 2/1')


def codex(exe, url):
    home = Path(os.environ['CODEX_HOME'])
    home.mkdir()
    (home / 'config.toml').write_text(f'''
model = "gpt-5.4"
model_provider = "fixture"
check_for_update_on_startup = false
[analytics]
enabled = false
[feedback]
enabled = false
[model_providers.fixture]
name = "Fixture"
base_url = "{url}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
    version = subprocess.check_output([exe, '--version'], text=True).strip()
    ids = []
    for i, prompt in enumerate(PROMPTS):
        args = [exe, 'exec', '--sandbox', 'read-only', '--skip-git-repo-check', '--json']
        if i == 2:
            args.extend(['resume', ids[0]])
        proc = subprocess.run([*args, prompt], capture_output=True, text=True, timeout=30)
        check(proc.returncode == 0, proc.stderr + proc.stdout)
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        ids.extend(e['thread_id'] for e in events if e['type'] == 'thread.started')
        check(any(e['type'] == 'item.completed' and e['item'].get('text') == REPLIES[i]
                  for e in events), events)
    check(len(ids) == 3 and ids[0] == ids[2] != ids[1], ids)
    print(f'{version}: A B A, resumed by thread ID')


def main():
    exe = shutil.which('codex')
    check(exe, 'Install Codex CLI first')
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Model) as server:
        server.seen = {'/plan': [], '/v1/responses': []}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            for name in ('ozagia', 'codex'):
                home = Path(tmp) / name
                root = home / 'project'
                root.mkdir(parents=True)
                scratch = home / 'tmp'
                scratch.mkdir()
                env = dict(HOME=str(home), PATH='/usr/bin:/bin', TMPDIR=str(scratch),
                           CODEX_HOME=str(home / '.codex'), OZAGIA_STATE_DIR=str(home / 'state'),
                           HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1',
                           NO_PROXY='127.0.0.1', GIT_CONFIG_NOSYSTEM='1')
                subprocess.run([sys.executable, '-IB', Path(__file__).resolve(), name, url, exe],
                               env=env, cwd=root, check=True, timeout=110)
        finally:
            server.shutdown()
        for path, seen in server.seen.items():
            check(seen == [[PROMPTS[0]], [PROMPTS[1]], [PROMPTS[0], PROMPTS[2], REPLIES[0]]],
                  (path, seen))
            print(f'{path}: three requests; A retained prior prompt and reply; B isolated')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        main()
    elif sys.argv[1] == 'ozagia':
        ozagia(sys.argv[2])
    else:
        codex(sys.argv[3], sys.argv[2])
