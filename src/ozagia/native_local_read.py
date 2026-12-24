"""One reviewed fixed or operator-entered question against a local Ollama model."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory

from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment
from ozagia.native_navigation import Workspace
from ozagia.native_workspace import run_native, run_terminal
from ozagia.native_ollama import Inventory

MODEL = 'gemma3:4b'
PROMPT = 'Project: Atlas. Reply with just the project name.'
TASK = 'local-model-check'
LIMIT = 256
HOST = '127.0.0.1'
PORT = 11434
OPTIONS = dict(temperature=0, num_predict=8, num_ctx=2048)


def scope(digest):
    settings = dict(version=1, host=HOST, port=PORT, task=TASK, principal='operator', policy_revision='1',
                    model=MODEL, digest=digest, prompt=PROMPT, options=OPTIONS, limit=LIMIT, expected='Atlas')
    return sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


@contextmanager
def private_directory(root):
    import fcntl

    if not root.is_absolute() or '..' in root.parts or root == root.parent:
        raise ValueError('expected absolute private path')
    uid = os.geteuid()
    for parent in reversed(root.parents):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid)
                or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)):
            raise ValueError('unsafe ancestor')
    root.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('expected owner-only directory')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        entries = set(os.listdir(fd))
        if entries and entries not in ({'probe.db', 'scope'}, {'probe.db', 'scope', 'probe.db-journal'}):
            raise ValueError('unexpected or incomplete state')
        for name in entries:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError('unsafe state file')
        yield root
    finally:
        os.close(fd)


def prepare(root, binding):
    marker = root / 'scope'
    path = root / 'probe.db'
    if marker.exists():
        if marker.stat().st_size != len(binding) or marker.read_text() != binding:
            raise ValueError('scope changed')
        with closing(sqlite3.connect(path)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if (tables != {'assignments', 'budget_reservations', 'usage', 'evaluation'}
                    or db.execute('SELECT scope FROM evaluation').fetchall() != [(binding,)]):
                raise ValueError('incomplete database')
        return
    with os.fdopen(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
        stream.write(binding)
        stream.flush()
        os.fsync(stream.fileno())
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE evaluation (scope TEXT PRIMARY KEY)')
        db.execute('INSERT INTO evaluation VALUES (?)', (binding,))
        db.execute('CREATE TABLE usage (id TEXT PRIMARY KEY, scope TEXT, input INTEGER, output INTEGER, matched INTEGER)')


def request(path, body=None):
    client = HTTPConnection(HOST, PORT, timeout=90 if path == '/api/generate' else 2)
    try:
        client.request('GET' if body is None else 'POST', path,
                       None if body is None else json.dumps(body), {'Content-Type': 'application/json'})
        with client.getresponse() as response:
            limit = 1048576 if path == '/api/show' else 65536
            data = response.read(limit + 1)
            if response.status != 200 or len(data) > limit:
                raise ValueError('local endpoint refused the request')
            return json.loads(data)
    finally:
        client.close()


def installed(name=MODEL):
    tag, = [m for m in request('/api/tags')['models'] if m['name'] == name]
    if tag.get('remote_model') or tag.get('remote_host') or name.lower().endswith((':cloud', '-cloud')):
        raise ValueError('remote model unavailable')
    digest = tag['digest']
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('invalid local digest')
    return digest


class Probe:
    model = MODEL
    limit = LIMIT

    def current(self):
        return scope(installed()) == self.binding

    def __init__(self, root, *, persistent=False):
        self.persistent = persistent
        self.digest = installed()
        self.binding = scope(self.digest)
        self.path = root / 'probe.db'
        if persistent:
            prepare(root, self.binding)
        self.owner = LocalAssignmentOwner(self.path, self.dispatch)
        self.evidence = None
        if persistent:
            self.restore()

    def receipt(self, ident, counts, matched):
        return dict(assignment_id=ident, task_id=TASK, principal='operator', policy_revision='1',
                    read_only=True, deployment=MODEL, actual_spend=sum(counts), usage=list(counts), matched=matched)

    def restore(self):
        records = self.owner.recover()
        with closing(sqlite3.connect(self.path)) as db:
            usage = db.execute('SELECT * FROM usage').fetchall()
            budgets = db.execute('SELECT principal,policy_revision FROM budget_reservations').fetchall()
            count, = db.execute('SELECT count(*) FROM assignments').fetchone()
        if count != len(records) or budgets != [('operator', '1')] * count or count > 1:
            raise ValueError('invalid ledger')
        if not records and not usage:
            return
        row, = records
        if (row['task'] != TASK or row['state'] != row['budget_state']
                or row['state'] not in ('completed', 'reserved', 'unknown')):
            raise ValueError('unexpected assignment')
        if row['state'] != 'completed' and (row['budget_amount'] != str(LIMIT) or row['receipt'] is not None):
            raise ValueError('invalid hold')
        if not usage and row['state'] != 'completed':
            return
        (ident, binding, prompt, generated, matched), = usage
        if (ident != row['id'] or binding != self.binding or type(matched) is not int or matched not in (0, 1)
                or not valid_counts((prompt, generated))):
            raise ValueError('invalid usage')
        evidence = self.receipt(ident, (prompt, generated), bool(matched))
        if row['state'] == 'completed':
            amount = str(evidence['actual_spend'])
            if row['budget_amount'] != amount or row['receipt'] != dict(evidence, actual_spend=amount):
                raise ValueError('invalid settlement')
        else:
            self.owner.reconcile(ident, owner_lookup=lambda key: evidence if key == ident else None)

    def dispatch(self, deployment, task):
        if (deployment, task) != (MODEL, TASK) or scope(installed()) != self.binding:
            return
        row, = self.owner.recover()
        if row['state'] != 'reserved' or row['budget_state'] != 'reserved':
            return
        reply = request('/api/generate', dict(model=MODEL, prompt=PROMPT, stream=False, options=OPTIONS))
        counts = (reply['prompt_eval_count'], reply['eval_count'])
        if (reply['model'] != MODEL or reply['done'] is not True or reply.get('done_reason') != 'stop'
                or not valid_counts(counts) or scope(installed()) != self.binding):
            return
        matched = reply['response'].strip() == 'Atlas'
        if self.persistent:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('PRAGMA synchronous=FULL')
                db.execute('INSERT INTO usage VALUES (?, ?, ?, ?, ?)', (row['id'], self.binding, *counts, matched))
        self.evidence = self.receipt(row['id'], counts, matched)

    def view(self):
        records = self.owner.recover()
        if records:
            row, = records
            receipt = row['receipt']
            label = 'Unknown · no retry'
            detail = '256 token units held' + ('' if self.persistent else ' until the disposable drill closes')
            if row['state'] == 'completed':
                label = 'Answer matched' if receipt['matched'] else 'Answer mismatch'
                prompt, generated = receipt['usage']
                detail = f'Input {prompt} · output {generated} · settled {row["budget_amount"]} token units'
            return dict(title='Local read result', show_details=True,
                        rows=[dict(id='receipt', label=label, detail=detail)])
        if scope(installed()) != self.binding:
            raise ValueError('model changed')
        mode = 'persistent' if self.persistent else 'disposable'
        return dict(title=f'Live local read · {mode} ledger', show_details=True,
                    rows=[dict(id='read', label='Run one local question',
                               detail=f'{MODEL} · {self.digest} · 127.0.0.1:11434 · reserve 256 token units')],
                    reviews={'read': f'{PROMPT} · max 8 generated tokens · no tools or fallback'})

    def open(self, key):
        if key == 'read' and not self.owner.recover():
            if not self.current():
                raise ValueError('scope changed')
            source = Provenance('explicit', 'probe', 1)
            policy = resolve_policy([IntentRule('locality', 'host_only', 'mandatory', source),
                                     IntentRule('budget_cap', self.limit, 'mandatory', source)])
            catalog = CatalogSnapshot(self.digest, (Deployment(self.model, True, True, ('answer',), None, self.limit),))
            result = self.owner.assign(authority=Authority('operator', TASK, '1', True, True, True),
                                       task='question', policy=policy, catalog=catalog, capability='answer',
                                       max_cost=self.limit, ttl=300, enabled=True)
            if result.status == 'unknown' and self.evidence:
                self.owner.reconcile(result.assignment_id, owner_lookup=lambda _: self.evidence)
            if not self.owner.recover():
                raise ValueError('no reservation')
        return self.view()

    def back(self):
        return None


def valid_counts(counts):
    return (all(type(x) is int and x >= 1 for x in counts)
            and counts[1] <= OPTIONS['num_predict'] and sum(counts) <= LIMIT)


class EvaluationInventory(Inventory):
    """Expose only the fixed evaluation on its matching local model detail."""

    def __init__(self, probe, executor):
        self.probe = probe
        self.executor = executor
        self.job = None
        self.reading = False
        super().__init__()

    def view(self):
        if self.reading:
            if self.job is not None:
                if self.job.done():
                    return self.job.result()
                return dict(title='Running local evaluation', watching=True, show_details=True,
                            rows=[dict(id='wait', label='Check progress',
                                       detail='Back leaves the request running. Closing waits for completion.')])
            return self.probe.view()
        page = super().view()
        if self.selected == MODEL and self.models[MODEL].digest == self.probe.digest:
            page['rows'].insert(1, dict(id='evaluation', label='Local evaluation',
                                        detail='Review the fixed Atlas question or inspect its saved receipt'))
        return page

    def open(self, key):
        if self.reading:
            if self.job is not None:
                return self.view()
            if key == 'read':
                self.job = self.executor.submit(self.probe.open, key)
                return self.view()
            return self.probe.open(key)
        if key == 'evaluation' and key in {row['id'] for row in self.view()['rows']}:
            self.reading = True
            return self.view()
        return super().open(key)

    def tick(self):
        if self.reading and self.job is not None and self.job.done():
            return self.view()
        return None

    def back(self):
        if self.reading:
            self.reading = False
            return dict(self.view(), focus='evaluation')
        return super().back()


class EvaluationWorkspace(Workspace):
    def __init__(self, controller):
        super().__init__({}, 'Live Ollama', factories={'inference': lambda: controller}, demo=True)
        self.browse('inference')

    def _status(self, view):
        view['local_evaluation'] = True

    def _monitor_allowed(self):
        return self.section == 'inference' and isinstance(self.controllers.get('inference'), EvaluationInventory)


def _local_completion(model, digest):
    if installed(model) != digest:
        return False
    metadata = request('/api/show', {'model': model})
    return (not metadata.get('remote_model') and not metadata.get('remote_host')
            and metadata.get('details', {}).get('format') == 'gguf'
            and isinstance(metadata.get('capabilities'), list) and 'completion' in metadata['capabilities'])


class Question(Probe):
    """One non-persistent operator question. Never attach files or project state."""
    limit = 1024

    def __init__(self, root):
        self.owner = LocalAssignmentOwner(root / 'question.db', self.dispatch)
        self.model = self.digest = self.evidence = self.answer = None
        self.prompt = ''
        self.truncated = False

    def current(self):
        return bool(self.prompt) and _local_completion(self.model, self.digest)

    def dispatch(self, deployment, task):
        if (deployment, task) != (self.model, TASK) or not self.current():
            return
        row, = self.owner.recover()
        if row['state'] != 'reserved' or row['budget_state'] != 'reserved':
            return
        reply = request('/api/generate', dict(model=self.model, prompt=self.prompt, stream=False,
                                               options=dict(temperature=0, num_predict=128, num_ctx=2048)))
        counts = (reply['prompt_eval_count'], reply['eval_count'])
        if (reply['model'] != self.model or reply['done'] is not True or reply['done_reason'] not in ('stop', 'length')
                or any(type(n) is not int or n < 1 for n in counts) or counts[1] > 128
                or sum(counts) > self.limit or not self.current() or not isinstance(reply['response'], str)):
            return
        answer = ''.join(c if c == '\n' or c.isprintable() else ' ' for c in reply['response']).strip()
        self.truncated = len(answer) > 2048 or reply['done_reason'] == 'length'
        self.answer = answer[:2048]
        self.evidence = dict(assignment_id=row['id'], task_id=TASK, principal='operator', policy_revision='1',
                             read_only=True, deployment=self.model, actual_spend=sum(counts), usage=list(counts))

    def view(self):
        records = self.owner.recover()
        if records:
            row, = records
            if row['state'] != 'completed':
                return dict(title='Uncertain result', show_details=True, rows=[dict(
                    id='held', label='No retry', detail='1,024 token units held until this evaluation closes')])
            sent, received = row['receipt']['usage']
            return dict(title='Local model response', show_details=True, rows=[
                dict(id='answer', label='Partial answer' if self.truncated else 'Answer',
                     detail=self.answer or 'No visible answer returned'),
                dict(id='usage', label=self.model, detail=f'Input {sent} · output {received} · settled {sent + received} token units')])
        if not self.prompt:
            return dict(title='Ask ' + self.model, input=dict(label='Question · up to 512 UTF-8 bytes', value=''),
                        rows=[dict(id='cancel', label='Cancel question', detail='Only enter text suitable for the local service.')])
        if not self.current():
            raise ValueError('model changed')
        return dict(title='Prepared local question', show_details=True, rows=[
            dict(id='read', label='Send one question', detail=f'{self.model} · {self.digest} · 127.0.0.1:11434 · reserve 1,024 token units'),
            dict(id='edit', label='Edit question', detail=self.prompt)],
            reviews={'read': f'{self.prompt}\nUp to 128 generated tokens · no tools, project context or fallback'})


class Questions(EvaluationInventory):
    unavailable = None

    def view(self):
        if self.reading:
            return super().view()
        page = Inventory.view(self)
        if self.selected and (self.unavailable == self.selected or self.selected.lower().endswith((':cloud', '-cloud'))):
            page['title'] = 'Local completion unavailable · return and refresh inventory'
        elif self.selected and self.job and self.selected != self.probe.model:
            page['title'] = 'Question already submitted · inspect ' + self.probe.model
        elif self.selected and (self.job is None or self.selected == self.probe.model):
            label = 'Inspect question' if self.job else 'Ask this model'
            page['rows'].insert(1, dict(id='ask', label=label, detail='Single local question · disposable ledger'))
        return page

    def open(self, key):
        if key == 'refresh':
            self.unavailable = None
        if key == 'ask' and not self.reading:
            if self.job is None:
                model = self.models[self.selected]
                if not _local_completion(model.name, model.digest):
                    self.unavailable = model.name
                    return self.view()
                self.probe.model, self.probe.digest = model.name, model.digest
                self.probe.prompt = ''
            elif self.selected != self.probe.model:
                raise ValueError('wrong model')
            self.reading = True
            return self.view()
        if self.reading and self.job is None:
            if key == 'cancel':
                return self.back()
            if key == 'edit':
                value, self.probe.prompt = self.probe.prompt, ''
                page = self.view()
                page['input']['value'] = value
                return page
        return super().open(key)

    def submit(self, text):
        if not self.reading or self.job or self.probe.prompt:
            raise ValueError('expired question')
        if not text.strip() or len(text.encode()) > 512 or not text.isprintable():
            return dict(self.view(), title='Enter a visible question of 1–512 UTF-8 bytes')
        self.probe.prompt = text.strip()
        return self.view()

    def back(self):
        if self.reading:
            self.reading = False
            return dict(self.view(), focus='ask')
        return super().back()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True)
    parser.add_argument('--qt', action='store_true', help='review from model details in the native Qt inventory')
    parser.add_argument('--ask', action='store_true', help='choose an installed model and review one disposable question in Qt')
    parser.add_argument('--state-dir', type=Path, help='dedicated absolute owner-only directory for one evaluation')
    args = parser.parse_args()
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        parser.error('set OZAGIA_EVAL_LIVE=1 to enable local evaluation')
    if args.ask and (not args.qt or args.state_dir):
        parser.error('--ask requires --qt and a disposable ledger')
    try:
        with private_directory(args.state_dir) if args.state_dir else TemporaryDirectory() as folder:
            if args.ask:
                probe = Question(Path(folder))
                with ThreadPoolExecutor(max_workers=1) as executor:
                    run_native(EvaluationWorkspace(Questions(probe, executor)))
                rows = probe.owner.recover()
                return 0 if rows and rows[0]['state'] == 'completed' else 1
            probe = Probe(Path(folder), persistent=bool(args.state_dir))
            if args.qt:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    inventory = EvaluationInventory(probe, executor)
                    if MODEL not in inventory.models or inventory.models[MODEL].digest != probe.digest:
                        raise ValueError('inventory changed')
                    run_native(EvaluationWorkspace(inventory))
            else:
                run_terminal(EvaluationWorkspace(probe))
            rows = probe.owner.recover()
            return 0 if rows and rows[0]['state'] == 'completed' and rows[0]['receipt']['matched'] else 1
    except BlockingIOError:
        parser.error('local evaluation state busy')
    except Exception:
        parser.error('local Ollama model unavailable or evaluation state unsafe, damaged or changed')


if __name__ == '__main__':
    raise SystemExit(main())
