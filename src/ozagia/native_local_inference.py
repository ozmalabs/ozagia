"""Inspect inventory, review local chat and manage one explicitly named deployment."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path

from .native_chat import Conversation, row
from .native_chat_search import HistorySearch
from .native_chat_owner import CAP, RESERVE, ChatOwner, chat_directory
from .native_models import Models
from .native_navigation import Workspace
from .native_ollama import Inventory
from .native_workspace import run_native, run_terminal


class Inference:
    def __init__(self, owner, executor, archives=None):
        self.owner = owner
        self.inventory = Inventory()
        self.chat = Conversation(owner, executor, owner.model)
        self.search = HistorySearch({'Active': owner, **(archives or {})})
        self.models = Models(executor)
        self.child = None
        self._validate()

    def _refresh(self):
        self.inventory.open('refresh')
        self._validate()

    def _validate(self):
        model = self.inventory.models.get(self.owner.model)
        if model is None or model.digest != self.owner.digest:
            raise ValueError('deployment changed')

    def view(self):
        if self.child:
            return self.child.view()
        model = self.inventory.models[self.owner.model]
        usage = f'{self.chat.remaining:,} of {CAP:,} units available · {RESERVE:,} required per message'
        if self.chat.history and self.chat.history[-1]['status'] == 'unknown':
            usage = f'Unknown outcome · {RESERVE:,} units held · further messages blocked'
        rows = [row('chat', 'Conversation', f'{len(self.chat.history)} turns · plaintext history in your private directory\n{usage}'),
                row('inventory', 'Compare installed models', model.summary()),
                row('refresh', 'Refresh residency', model.digest)]
        if self.models.job is not None:
            rows.append(row('result', 'Inspect residency result', self.models.view()['title']))
        else:
            rows.append(row('manage', 'Manage model memory', 'Review one load or unload · affects other local clients'))
        rows.append(row('history', 'Search conversations', 'Local only · ' + ', '.join(self.search.owners)))
        return dict(title=self.owner.model, show_details=True, rows=rows)

    def open(self, key):
        if self.child:
            page = self.child.open(key)
            if page is None or (self.child is self.models and key == 'return'):
                return self._leave()
            return page
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('unavailable control')
        if key == 'refresh':
            self._refresh()
        elif key == 'history':
            self.child = self.search
        elif key == 'inventory':
            self._refresh()
            self.child = self.inventory
        elif key == 'chat':
            if self.models.job is not None and (not self.models.job.done() or not self.models.job.result().startswith('Verified ')):
                return dict(self.view(), title='Residency uncertain · inspect inventory and reopen before chatting')
            self.child = self.chat
        elif key == 'result':
            self.child = self.models
        elif key == 'manage':
            self.models.open('refresh')
            choice = self.models.choices.get(self.owner.model)
            if not choice or choice.digest != self.owner.digest:
                return dict(self.view(), title='Residency unavailable · check model identity and aliases')
            self.models.open(choice.name)
            self.child = self.models
        return self.view()

    def submit(self, value):
        if self.child is self.search:
            return self.search.submit(value)
        if self.child is not self.chat:
            raise ValueError('no conversation open')
        return self.chat.submit(value)

    def tick(self):
        if self.child in (self.chat, self.models):
            return self.child.tick()

    def _leave(self):
        refresh = self.child is not self.search
        self.child = None
        if refresh:
            self._refresh()
        return self.view()

    def back(self):
        if self.child is None:
            return None
        if self.child is self.chat and self.chat.job is not None and self.chat.selected is None:
            return self.chat.tick() or self.chat.view()
        if self.child is self.models:
            if self.models.job is not None and not self.models.job.done():
                return self.models.view()
            self.models.back()
            return self._leave()
        return self.child.back() or self._leave()


class InferenceWorkspace(Workspace):
    def __init__(self, controller):
        super().__init__({}, 'Live local inference', factories={'inference': lambda: controller}, demo=True)
        self.browse('inference')

    def _status(self, view):
        view['local_inference'] = True

    def _monitor_allowed(self):
        return self.section == 'inference'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--live', action='store_true', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--terminal', action='store_true')
    parser.add_argument('--also-read', action='append', default=[], type=Path, metavar='DIR',
                        help='include an existing same-model ledger in local search (up to four)')
    args = parser.parse_args(argv)
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        parser.error('set OZAGIA_EVAL_LIVE=1 to enable local inference')
    if len(args.also_read) > 4 or len(set([args.state_dir, *args.also_read])) != 1 + len(args.also_read):
        parser.error('use up to four distinct additional conversation directories')
    try:
        with ExitStack() as stack:
            archives = {}
            for i, path in enumerate(args.also_read, 1):
                if not path.is_absolute() or not path.is_dir():
                    raise ValueError('expected existing chat directory')
                directory = stack.enter_context(chat_directory(path))
                if not (directory / 'scope').exists():
                    raise ValueError('no saved chat')
                archives[f'Archive {i}'] = ChatOwner(directory, args.model)
            root = stack.enter_context(chat_directory(args.state_dir))
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            controller = Inference(ChatOwner(root, args.model), pool, archives)
            (run_terminal if args.terminal else run_native)(InferenceWorkspace(controller))
    except Exception:
        parser.error('check local model, service and private conversation directory')


if __name__ == '__main__':
    main()
