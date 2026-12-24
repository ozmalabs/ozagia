"""Review one local Ollama load or unload from the current inventory."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPConnection
import json
import os
import re
import time

from .native_navigation import Workspace
from .native_ollama import _fields, _inventory, _size
from .native_workspace import run_native, run_terminal


@dataclass(frozen=True)
class Choice:
    name: str
    digest: str
    loaded: bool

    @property
    def action(self):
        return 'Unload' if self.loaded else 'Load for 5 minutes'


def _local(row, name):
    return (row.get('model', name) == name and 'remote_host' not in row and 'remote_model' not in row
            and 'error' not in row)


def inventory():
    tags = _inventory('/api/tags')
    running = _inventory('/api/ps')
    for name, row in running.items():
        if name not in tags or tags[name]['digest'] != row['digest'] or not _local(row, name):
            raise ValueError('inconsistent running inventory')
    counts = Counter(t['digest'] for t in tags.values())
    choices = {}
    for name, row in sorted(tags.items()):
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*){0,2}:[A-Za-z0-9][A-Za-z0-9_.-]*', name)
                or name.lower().endswith((':cloud', '-cloud')) or not _local(row, name)
                or not _size(row['size']) or counts[row['digest']] != 1):
            continue
        choices[name] = Choice(name, row['digest'], name in running)
    return choices


def _post(path, body):
    limit = 1048576 if path == '/api/show' else 65536
    with closing(HTTPConnection('127.0.0.1', 11434, timeout=2 if path == '/api/show' else 90)) as client:
        client.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
        with client.getresponse() as response:
            data = response.read(limit + 1)
            if response.status != 200 or len(data) > limit:
                raise ValueError('invalid Ollama response')
            return json.loads(data.decode('utf-8'), object_pairs_hook=_fields)


def _check(choice):
    if inventory().get(choice.name) != choice:
        raise ValueError('inventory changed')
    info = _post('/api/show', {'model': choice.name})
    if (not _local(info, choice.name) or info.get('digest', choice.digest) != choice.digest
            or info['details']['format'] != 'gguf' or not isinstance(info['capabilities'], list)
            or 'completion' not in info['capabilities']):
        raise ValueError('local completion unavailable')


def apply(choice):
    try:
        _check(choice)
    except Exception:
        return 'Blocked · model unavailable or changed'
    try:
        reply = _post('/api/generate', dict(model=choice.name, stream=False, keep_alive=0 if choice.loaded else '5m'))
        expected = Choice(choice.name, choice.digest, not choice.loaded)
        if (reply['model'] == choice.name
                and reply['done'] is True and reply['done_reason'] == ('unload' if choice.loaded else 'load')
                and reply.get('response', '') == '' and _local(reply, choice.name)):
            # Ollama can acknowledge before the runner has left /api/ps.
            for delay in (0, .05, .15, .3, .5):
                if delay:
                    time.sleep(delay)
                current = inventory().get(choice.name)
                if current == expected:
                    return 'Verified unloaded' if choice.loaded else 'Verified loaded'
                if current != choice:
                    break
    except Exception:
        pass  # The service might already have acted. Never repeat the request.
    return 'Unknown · no retry'


class Models:
    def __init__(self, executor):
        self.executor = executor
        self.choices = inventory()
        self.selected = self.job = None

    def view(self):
        choice = self.selected
        if choice is None:
            rows = [dict(id='refresh', label='Refresh inventory', detail='127.0.0.1:11434 · installed candidates only')]
            rows.extend(dict(id=c.name, label=c.name, detail='Loaded' if c.loaded else 'Not loaded')
                        for c in self.choices.values())
            return dict(title='Choose a model', rows=rows, searchable=True, show_details=True)
        identity = f'{choice.name} · {choice.digest} · 127.0.0.1:11434'
        if self.job is not None:
            if self.job.done():
                return dict(title=self.job.result(), show_details=True, rows=[
                    dict(id='result', label=choice.action, detail=identity)])
            return dict(title='Checking model residency', watching=True, show_details=True, rows=[
                dict(id='wait', label='Check progress', detail='Closing waits for completion. No retry.')])
        return dict(title=choice.name, show_details=True, rows=[
            dict(id='return', label='Return to inventory', detail=identity),
            dict(id='apply', label=choice.action, detail=identity)], reviews={
                'apply': 'One live request · affects shared Ollama memory · no prompt or pull · no retry'})

    def open(self, key):
        if self.job is not None:
            return self.view()
        if self.selected is None:
            if key == 'refresh':
                self.choices = inventory()
            else:
                choice = self.choices[key]
                _check(choice)
                self.selected = choice
        elif key == 'return':
            return self.back()
        elif key == 'apply':
            self.job = self.executor.submit(apply, self.selected)
        else:
            raise ValueError('expired selection')
        return self.view()

    def tick(self):
        return self.view() if self.job and self.job.done() else None

    def back(self):
        if self.selected is None or self.job is not None:
            return None
        previous, self.selected = self.selected, None
        return dict(self.view(), focus=previous.name)


class ModelWorkspace(Workspace):
    def __init__(self, models):
        super().__init__({}, 'Live Ollama lifecycle', factories={'inference': lambda: models}, demo=True)
        self.browse('inference')

    def _status(self, view):
        view['local_models'] = True

    def _monitor_allowed(self):
        return self.section == 'inference'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--live', action='store_true', required=True)
    parser.add_argument('--qt', action='store_true', help='use the Qt host instead of the terminal')
    args = parser.parse_args(argv)
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        parser.error('set OZAGIA_EVAL_LIVE=1 to enable local model lifecycle requests')
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            models = Models(executor)
            (run_native if args.qt else run_terminal)(ModelWorkspace(models))
        return 0 if models.job and models.job.result().startswith('Verified ') else 1
    except Exception:
        parser.error('local lifecycle console unavailable; check Ollama residency before another attempt')


if __name__ == '__main__':
    raise SystemExit(main())
