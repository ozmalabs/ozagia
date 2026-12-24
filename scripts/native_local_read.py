"""One reviewed synthetic question against an installed local Ollama model."""
import argparse
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment
from ozagia.native_navigation import Workspace
from ozagia.native_workspace import run_terminal

MODEL = 'gemma3:4b'
PROMPT = 'Project: Atlas. Reply with just the project name.'
TASK = 'local-model-check'
LIMIT = 256


def request(path, body=None):
    client = HTTPConnection('127.0.0.1', 11434, timeout=90)
    try:
        client.request('GET' if body is None else 'POST', path,
                       None if body is None else json.dumps(body), {'Content-Type': 'application/json'})
        with client.getresponse() as response:
            data = response.read(65537)
            if response.status != 200 or len(data) > 65536:
                raise ValueError('local endpoint refused the request')
            return json.loads(data)
    finally:
        client.close()


def installed():
    digest, = [m['digest'] for m in request('/api/tags')['models'] if m['name'] == MODEL]
    if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('invalid local digest')
    return digest


class Probe:
    def __init__(self, root):
        self.owner = LocalAssignmentOwner(root / 'probe.db', self.dispatch)
        self.evidence = None
        self.digest = installed()

    def dispatch(self, deployment, task):
        if (deployment, task) != (MODEL, TASK) or installed() != self.digest:
            return
        row, = self.owner.recover()
        if row['state'] != 'reserved' or row['budget_state'] != 'reserved':
            return
        reply = request('/api/generate', dict(model=MODEL, prompt=PROMPT, stream=False,
                        options=dict(temperature=0, num_predict=8, num_ctx=2048)))
        counts = (reply['prompt_eval_count'], reply['eval_count'])
        if (reply['model'] != MODEL or reply['done'] is not True or reply.get('done_reason') != 'stop'
                or any(type(x) is not int or x < 1 for x in counts) or counts[1] > 8
                or sum(counts) > LIMIT or installed() != self.digest):
            return
        self.evidence = dict(assignment_id=row['id'], task_id=TASK, principal='operator', policy_revision='1',
                             read_only=True, deployment=MODEL, actual_spend=sum(counts), usage=counts,
                             matched=reply['response'].strip() == 'Atlas')

    def view(self):
        records = self.owner.recover()
        if records:
            row, = records
            receipt = row['receipt']
            label, detail = 'Unknown · no retry', '256 token units held until the disposable drill closes'
            if row['state'] == 'completed':
                label = 'Answer matched' if receipt['matched'] else 'Answer mismatch'
                prompt, generated = receipt['usage']
                detail = f'Input {prompt} · output {generated} · settled {row["budget_amount"]} token units'
            return dict(title='Local read result', show_details=True,
                        rows=[dict(id='receipt', label=label, detail=detail)])
        if installed() != self.digest:
            raise ValueError('model changed')
        return dict(title='Live local read · disposable ledger', show_details=True,
                    rows=[dict(id='read', label='Run one local question',
                               detail=f'{MODEL} · {self.digest} · 127.0.0.1:11434 · reserve 256 token units')],
                    reviews={'read': f'{PROMPT} · max 8 generated tokens · no tools or fallback'})

    def open(self, key):
        if key == 'read' and not self.owner.recover():
            source = Provenance('explicit', 'probe', 1)
            policy = resolve_policy([IntentRule('locality', 'host_only', 'mandatory', source),
                                     IntentRule('budget_cap', LIMIT, 'mandatory', source)])
            catalog = CatalogSnapshot(self.digest, (Deployment(MODEL, True, True, ('answer',), None, LIMIT),))
            result = self.owner.assign(authority=Authority('operator', TASK, '1', True, True, True),
                                       task='question', policy=policy, catalog=catalog, capability='answer',
                                       max_cost=LIMIT, ttl=300, enabled=True)
            if result.status == 'unknown' and self.evidence:
                self.owner.reconcile(result.assignment_id, owner_lookup=lambda _: self.evidence)
            if not self.owner.recover():
                raise ValueError('no reservation')
        return self.view()

    def back(self):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True)
    parser.parse_args()
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        parser.error('set OZAGIA_EVAL_LIVE=1 to enable local evaluation')
    with TemporaryDirectory() as folder:
        try:
            probe = Probe(Path(folder))
        except Exception:
            parser.error('local Ollama model unavailable')
        ws = Workspace({}, 'Live Ollama', factories={'inference': lambda: probe}, demo=True)
        ws.browse('inference')
        run_terminal(ws)
        rows = probe.owner.recover()
        return 0 if rows and rows[0]['state'] == 'completed' and rows[0]['receipt']['matched'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
