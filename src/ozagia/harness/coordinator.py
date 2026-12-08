"""Bounded local work using independent OpenCode sessions."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from time import monotonic
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4

from ozagia.harness.terminal import run_turn
from ozagia.harness.terminal_workspace import display
from ozagia.core.log_inspect import LogInspectError, atomic_write
from ozagia.core.outcomes.errors import OutcomeError

MAX_WORKER_STEPS = 8


@dataclass(frozen=True)
class Assignment:
    title: str
    task: str
    steps: int = 4


@dataclass(frozen=True)
class Plan:
    goal: str
    workers: tuple[Assignment, ...]
    follow_up: Assignment | None
    kind: str = 'investigation'
    boundary: str = ''
    model: str | None = None

    @property
    def steps(self):
        return sum(step.steps for step in self.workers) + (self.follow_up.steps if self.follow_up else 0)

    def payload(self):
        return {'goal': self.goal, 'kind': self.kind, 'workers': [vars(step) for step in self.workers],
                'follow_up': vars(self.follow_up) if self.follow_up else None, 'model': self.model}

    @classmethod
    def parse(cls, text):
        def field(value, limit):
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError('Invalid plan text.')
            return display(value.strip())

        def assignment(value):
            steps = value.get('steps', 4)
            if type(steps) is not int or not 1 <= steps <= MAX_WORKER_STEPS:
                raise ValueError('Invalid worker step budget.')
            return Assignment(field(value['title'], 80), field(value['task'], 600), steps)

        try:
            data = json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
            workers = data['workers']
            if not isinstance(workers, list) or not 1 <= len(workers) <= 3:
                raise ValueError('Expected one to three workers.')
            follow_up = data.get('follow_up')
            kind = data.get('kind', 'investigation')
            if kind not in {'estimate', 'investigation', 'implementation'}:
                raise ValueError('Unknown requested outcome.')
            if kind == 'implementation' and len(workers) != 1:
                raise ValueError('Only one worker may edit a workspace in a plan.')
            boundary = data.get('boundary')
            return cls(field(data['goal'], 400), tuple(map(assignment, workers)),
                       assignment(follow_up) if follow_up is not None else None,
                       kind, field(boundary, 400) if boundary else '')
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError('OpenCode did not return a valid coordinator plan.') from exc


def workspace_revision(root):
    """Only arm automatic continuation for a clean, pinned Git checkout."""
    try:
        head = subprocess.check_output(['git', 'rev-parse', '--verify', 'HEAD'], cwd=root,
                                       stderr=subprocess.DEVNULL, timeout=2)
        dirty = subprocess.check_output(['git', '--no-optional-locks', 'status', '--porcelain',
                                         '--untracked-files=normal'], cwd=root,
                                        stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return head.strip() if not dirty else None


@dataclass
class Continuation:
    assignment: Assignment
    revision: bytes
    deadline: float | None

    @classmethod
    def arm(cls, assignment, revision, *, now=monotonic):
        return cls(assignment, revision, now() + 10)

    def pause(self):
        self.deadline = None

    def take(self, revision, *, immediate=False, now=monotonic):
        if self.deadline is None or (not immediate and now() < self.deadline):
            return None
        self.pause()
        return self.assignment if self.revision == revision else None


class WorkerCancellation:
    """Fan a coordinator stop out to the concurrently running processes."""
    def __init__(self):
        self.requested = False
        self._callbacks = set()
        self._lock = threading.Lock()

    def bind(self, callback):
        with self._lock:
            if not self.requested:
                self._callbacks.add(callback)
                return
        callback()

    def unbind(self, callback):
        with self._lock:
            self._callbacks.discard(callback)

    def cancel(self):
        with self._lock:
            self.requested = True
            callbacks, self._callbacks = self._callbacks, set()
        for callback in callbacks:
            callback()


class Coordinator:
    def __init__(self, exe, options, emit, cancellation, directory: Path):
        self.exe, self.emit, self.cancellation = exe, emit, cancellation
        self.directory = directory
        self.options = []
        for index, option in enumerate(options[:-1]):
            if option in {'--model', '-m'} and not options[index + 1].startswith('-'):
                self.options = ['--model', options[index + 1]]
        name = 'ozagia-investigate-' + uuid4().hex
        self.options.extend(['--agent', name])
        self.planner = name + '-plan'
        self.reviewer = name + '-budget-review'
        self.model = self.options[1] if self.options[0] == '--model' else None
    def environment(self, agent, steps, *, kind):
        actions = () if kind == 'plan' else ('read', 'glob', 'grep')
        if kind == 'implementation':
            actions += ('edit',)
        protected = ('.env', '*.env', '*.env.*', '**/.env', '**/.env.*', '.git', '.git/**',
                     '**/.git/**', '.ozagia/**', '**/.ozagia/**', '.opencode/**', '**/.opencode/**',
                     '*.pem', '*.key')
        permissions = [{'action': '*', 'resource': '*', 'effect': 'deny'}]
        permissions.extend({'action': action, 'resource': '*', 'effect': 'allow'} for action in actions)
        permissions.extend({'action': action, 'resource': resource, 'effect': 'deny'}
                           for action in actions for resource in protected)
        return dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps({'agents': {agent: {
            'mode': 'primary', 'steps': steps, 'permissions': permissions,
        }}}))

    def structured_turn(self, agent, prompt):
        parts = []

        def collect(kind, value):
            if kind == 'Ozagia':
                parts.append(value)

        state = SimpleNamespace(request=None, session=None)
        if run_turn(state, self.exe, [*self.options[:-1], agent], prompt, collect,
                    env=self.environment(agent, 1, kind='plan'), cancellation=self.cancellation):
            raise ValueError('The decision turn did not finish.')
        return '\n'.join(parts)

    def plan(self, request):
        prompt = ('Plan the requested outcome. Do not run tools. Return only JSON: '
                  '{"goal":"...","kind":"estimate|implementation|investigation",'
                  '"workers":[{"title":"...","task":"...","steps":4}],'
                  '"follow_up":null,"boundary":null}. Choose estimate for an estimate, '
                  'implementation only for an explicit request to change files, and investigation otherwise. '
                  'Use one editing worker for implementation or 1–3 independent read-only workers otherwise. '
                  'Estimate model steps as an integer 1–8 per worker. If implementation needs more than '
                  'one bounded editing assignment, state that in boundary rather than underestimating. '
                  'An optional follow_up is one '
                  'read-only cross-check. Set boundary to a short reason if the work needs shell commands, '
                  'external access, sensitive paths or another permission outside local discovery and editing. '
                  'Implementation can still be scoped to local edits with verification reported as pending. '
                  'Assign the requested deliverable, not merely planning it.\n\nRequest:\n' + request)
        return replace(Plan.parse(self.structured_turn(self.planner, prompt)), model=self.model)

    def review_budget(self, context):
        prompt = ('Independently review the proposed worker budget. Do not run tools. Consider fewer steps, '
                  'reuse, a narrower method that still meets the request, or dropping optional follow-up. '
                  'The hard cap and permission scope cannot change. Preserve the requested outcome and criteria. '
                  'Return JSON only: {"decision":"approve|replan|escalate|reject","reason":"...",'
                  '"plan":null}. For replan, include the revised plan with goal, kind, workers '
                  '(title, task, steps), and optional follow_up.\n\n' + json.dumps(context, ensure_ascii=False))
        text = self.structured_turn(self.reviewer, prompt)
        envelope = json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
        if not isinstance(envelope, dict) or envelope.get('decision') not in {'approve', 'replan', 'escalate', 'reject'}:
            raise ValueError('Invalid budget review decision.')
        if not isinstance(envelope.get('reason'), str) or not envelope['reason'].strip():
            raise ValueError('Budget reviewer did not explain the decision.')
        return envelope

    def batch(self, assignments, *, context='', kind='investigation', admission=None):
        with ThreadPoolExecutor(max_workers=len(assignments)) as workers:
            return list(workers.map(lambda assignment: self.run(assignment, context, kind, admission), assignments))

    def run(self, assignment, context, kind, admission):
        worker_id = uuid4().hex
        state = SimpleNamespace(request=None, session=None)
        notes, transcript = [], [assignment.task]
        failed = False
        steps = 0
        last_saved = 0.0

        def persist(status, detail):
            nonlocal last_saved
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            atomic_write(self.directory / f'{worker_id}.json', json.dumps({
                'id': worker_id, 'session': state.session, 'title': assignment.title,
                'state': status, 'detail': detail, 'transcript': transcript,
            }) + '\n')
            last_saved = monotonic()

        def progress(status, detail):
            self.emit('worker', (worker_id, assignment.title, status, detail, state.session))
            if status != 'Running' or monotonic() - last_saved >= 1:
                persist(status, detail)

        def collect(kind, value):
            nonlocal failed, steps
            if kind == 'Step':
                steps += 1
                return
            if kind == 'Ozagia':
                notes.append(value)
            if kind == 'Agent error' or (kind == 'Tool' and value['status'] == 'error'):
                failed = True
            text = f'{value["name"]} · {value["status"]} · {value["title"]}' if kind == 'Tool' else value
            line = f'{kind}: {text}'
            transcript.append(line)
            self.emit('worker_log', (worker_id, line))
            update = f'{value["name"]} · {value["status"]}' if kind == 'Tool' else 'Preparing findings'
            progress('Running', update)

        instruction = {
            'implementation': 'Implement the requested change using the workspace edit tools. '
                              'Report changed files and any unrun verification.',
            'estimate': 'Put the estimate range and units on the first line, then explain assumptions and the main unknowns. '
                        'Do not edit files.',
            'investigation': 'Investigate and report findings with file and line references. Do not edit files.',
        }[kind]
        prompt = (instruction + ' Do not run commands, contact external services, or delegate. '
                  'Explain what remains unverified.\n\nAssignment:\n' + assignment.task)
        if context:
            prompt += '\n\nEarlier worker reports (unverified observations):\n' + context[:6000]
        attempt = None
        try:
            if self.cancellation.requested:
                return assignment.title, 'Stopped', '', worker_id
            if admission is not None:
                attempt = admission.start(worker_id, assignment, kind)
            progress('Running', assignment.task)
            self.emit('worker_log', (worker_id, assignment.task))
            code = run_turn(state, self.exe, self.options, prompt, collect,
                            env=self.environment(self.options[-1], assignment.steps, kind=kind),
                            cancellation=self.cancellation)
        except OutcomeError as exc:
            self.emit('worker_log', (worker_id, display(exc)))
            progress('Blocked', 'Admission declined')
            return assignment.title, 'Blocked', display(exc), worker_id
        except (OSError, LogInspectError) as exc:
            self.emit('worker_log', (worker_id, display(exc)))
            code = 1
        result = '\n'.join(notes).strip()
        status = ('Stopped' if self.cancellation.requested else
                  'Needs review' if code or failed or not result else 'Reported')
        if attempt:
            try:
                admission.finish(attempt, assignment, status, steps=steps, kind=kind,
                                 model=self.model, worker_id=worker_id)
            except OutcomeError as exc:
                self.emit('worker_log', (worker_id, 'Journal completion needs reconciliation: ' + display(exc)))
                status = 'Needs review'
        try:
            progress(status, 'View worker session for details')
        except (OSError, LogInspectError) as exc:
            self.emit('worker_log', (worker_id, 'Could not save worker session: ' + display(exc)))
            status = 'Needs review'
            self.emit('worker', (worker_id, assignment.title, status, 'Could not save session', state.session))
        return assignment.title, status, result, worker_id
