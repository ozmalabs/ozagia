"""Review each turn of a private conversation with a trusted local Ollama service."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from .native_navigation import Workspace
from .native_chat_owner import CAP, RESERVE, ChatOwner, chat_directory
from .native_workspace import run_native, run_terminal


def row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


def text(value):
    return ''.join(c if c == '\n' or c.isprintable() else ' ' for c in value)[:8192]


class Conversation:
    def __init__(self, owner, executor, model):
        self.owner, self.executor, self.model = owner, executor, model
        self.history = owner.history()
        self.job = self.plan = self.selected = None
        self.draft = ''
        self.composing = self.blocked = False
        self.notice = ''

    @property
    def remaining(self):
        return CAP - sum((r['input'] + r['output']) if r['status'] == 'completed' else RESERVE
                         for r in self.history)

    def view(self):
        if self.selected is not None:
            turn = self.history[self.selected]
            usage = (f"Input {turn['input']} · output {turn['output']}" if turn['status'] == 'completed'
                     else f'{RESERVE} units held · usage unavailable')
            return dict(title=f'Turn {self.selected + 1} · {turn["status"]}', show_details=True, rows=[
                row('return', 'Return to conversation', self.model),
                row('prompt', 'You', text(turn['question'])),
                row('reply', 'Local model', text(turn.get('answer') or 'No answer available')),
                row('usage', 'Reported tokens', usage)])
        if self.composing:
            return dict(title=self.notice or 'Compose · ' + self.model, show_details=True,
                        input=dict(label='Message · one line', value=self.draft),
                        rows=[row('discard', 'Discard draft', 'History stays on this machine. Only enter text suitable for the local model.')])
        if self.plan is not None:
            p = self.plan
            context = self.history[len(self.history) - p['context_turns']:]
            included = '\n'.join(f"You: {json.dumps(turn['question'], ensure_ascii=False)}\n"
                                 f"Model: {json.dumps(turn['answer'], ensure_ascii=False)}" for turn in context)
            return dict(title='Review next turn', show_details=True, rows=[
                row('send', 'Send message', f"{p['model']} · {p['digest']}\nReserve {p['reserve']} token units · "
                    f"{p['remaining']} available before reservation · prior turns included: {p['context_turns']}"),
                row('edit', 'Edit message', self.draft), row('context', 'Included history', included or 'None'),
                row('discard', 'Discard draft', 'No request sent')],
                reviews={'send': 'New message: ' + self.draft + '\n127.0.0.1:11434 · saves this conversation locally'
                         + '\nIncluded history: ' + (included or 'None')})
        rows = []
        remaining = self.remaining
        if self.job is not None:
            rows.append(row('progress', 'Check progress', 'One request in flight · closing waits for completion'))
        elif self.history and self.history[-1]['status'] == 'unknown':
            rows.append(row('held', 'Unknown outcome · sending blocked', f'{RESERVE} token units held · no retry'))
        elif self.blocked:
            rows.append(row('held', 'Sending paused', 'Reopen this conversation to check its ledger. No automatic retry.'))
        elif remaining < RESERVE:
            rows.append(row('held', 'Budget exhausted', f'{remaining} remaining · each turn requires {RESERVE}'))
        else:
            rows.append(row('compose', 'New message', f'{remaining} of {CAP} token units available · no tools or attached files'))
        for i in reversed(range(len(self.history))):
            turn = self.history[i]
            reply = text(turn.get('answer') or 'No answer available')
            if len(reply) > 360:
                reply = reply[:357] + '…'
            rows.append(row(f'turn:{i}', f"Turn {i + 1} · {turn['status']}",
                            'You: ' + text(turn['question']) + '\nModel: ' + reply))
        return dict(title=self.notice or f'{self.model} · {len(self.history)} turns', show_details=True,
                    watching=self.job is not None, rows=rows)

    def open(self, key):
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('expired chat control')
        if key == 'send':
            plan, self.plan = self.plan, None
            # The worker rechecks model identity and the exact reviewed revision
            # before reserving. Avoid duplicate network calls on the UI thread.
            if self.owner.history() != self.history:
                self.draft = ''
                self.blocked = True
                return self.view()
            self.job = self.executor.submit(self.owner.send, self.draft, plan['revision'])
            self.draft = ''
        elif key in ('compose', 'edit'):
            self.notice = ''
            self.composing, self.plan = True, None
        elif key in ('discard', 'return'):
            return self.back()
        elif key.startswith('turn:'):
            self.selected = int(key.split(':')[1])
        elif key == 'progress':
            return self.tick() or self.view()
        return self.view()

    def submit(self, value):
        if not self.composing:
            raise ValueError('no draft')
        value = value.strip()
        if not value or not value.isprintable() or len(value.encode()) > 512:
            self.notice = 'Enter one visible line of at most 512 UTF-8 bytes'
            return self.view()
        self.draft = value
        try:
            self.plan = self.owner.preview(value)
        except ValueError:
            self.notice = 'Cannot prepare message · check model, question and budget'
            return self.view()
        self.composing = False
        self.notice = ''
        return self.view()

    def tick(self):
        if self.selected is not None or self.job is None or not self.job.done():
            return None
        job, self.job = self.job, None
        try:
            job.result()
        except Exception:
            self.blocked = True
        self.history = self.owner.history()
        return self.view()

    def back(self):
        if self.selected is not None:
            prior, self.selected = self.selected, None
            return dict(self.view(), focus=f'turn:{prior}')
        if self.composing or self.plan is not None:
            self.draft = self.notice = ''
            self.composing, self.plan = False, None
            return self.view()
        return None


class ChatWorkspace(Workspace):
    def __init__(self, chat):
        super().__init__({}, 'Local chat', factories={'inference': lambda: chat}, demo=True)
        self.browse('inference')

    def _status(self, view):
        view['local_chat'] = True

    def _monitor_allowed(self):
        return self.section == 'inference'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--live', action='store_true', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--terminal', action='store_true')
    args = parser.parse_args(argv)
    if os.getenv('OZAGIA_EVAL_LIVE') != '1':
        parser.error('set OZAGIA_EVAL_LIVE=1 to enable live local chat')
    try:
        with chat_directory(args.state_dir) as folder, ThreadPoolExecutor(max_workers=1) as executor:
            owner = ChatOwner(folder, args.model)
            shell = ChatWorkspace(Conversation(owner, executor, args.model))
            (run_terminal if args.terminal else run_native)(shell)
    except Exception:
        parser.error('local chat unavailable · check model, private directory and active sessions')


if __name__ == '__main__':
    main()
