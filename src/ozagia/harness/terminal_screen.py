"""Full-screen Ozagia workspace. Only this module owns the terminal display."""
from __future__ import annotations

import curses
import math
import os
import queue
import signal
import sys
import threading
import time
import unicodedata
from collections import deque
from uuid import uuid4

from ozagia.core.outcomes import OutcomeError
from ozagia.core.outcomes.quota import active_hard_window_ids
from ozagia.harness import launch_status
from ozagia.harness.coordinator import (
    Assignment, Continuation, Coordinator, Plan, WorkerCancellation, workspace_revision,
)
from ozagia.harness.coordinator_admission import Admission, forecast_for_goal, recorded_duration, review_if_needed
from ozagia.harness.terminal_catalog import Catalog, read_record, save_record
from ozagia.harness.terminal_workspace import HELP, display


def cells(text: str) -> int:
    return sum(0 if unicodedata.combining(char) else
               2 if unicodedata.east_asian_width(char) in 'WF' else 1 for char in text)


def wrap(text: str, width: int) -> list[str]:
    rows = []
    for line in text.expandtabs(4).split('\n'):
        row = ''
        used = 0
        for char in line:
            size = cells(char)
            if used + size > width and row:
                rows.append(row)
                row, used = '', 0
            row += char
            used += size
        rows.append(row)
    return rows


class Editor:
    def __init__(self, text=''):
        self.text = text
        self.cursor = len(text)

    def edit(self, key):
        pos = self.cursor
        if key == curses.KEY_LEFT:
            self.cursor = max(0, pos - 1)
        elif key == curses.KEY_RIGHT:
            self.cursor = min(len(self.text), pos + 1)
        elif key in (curses.KEY_HOME, '\x01'):
            self.cursor = self.text.rfind('\n', 0, pos) + 1
        elif key in (curses.KEY_END, '\x05'):
            end = self.text.find('\n', pos)
            self.cursor = len(self.text) if end == -1 else end
        elif key in (curses.KEY_BACKSPACE, '\x7f', '\b') and pos:
            self.text = self.text[:pos - 1] + self.text[pos:]
            self.cursor -= 1
        elif key == curses.KEY_DC:
            self.text = self.text[:pos] + self.text[pos + 1:]
        elif isinstance(key, str) and (key.isprintable() or key == '\n'):
            self.text = self.text[:pos] + key + self.text[pos:]
            self.cursor += 1


class Screen:
    def __init__(self, window, workspace, exe, options):
        self.window = window
        self.workspace = workspace
        self.exe = exe
        self.options = options
        self.messages = deque(maxlen=1000)
        self.workers = {}
        self.worker_logs = {}
        self.worker_directory = workspace.store.directory / 'coordinator-workers'
        self.worker_view = False
        self.observed_session = None
        self.worker_sources = {}
        self.worker_selection = self.worker_scroll = 0
        self.continuation = None
        self.report_context = ''
        self.reviewing_workers = False
        self.redirected = False
        self.catalog = Catalog(workspace)
        self.session_id = uuid4().hex
        self.session_lock = None
        self.attached_workers = set()
        self.navigation = []
        self.nav_selection = 0
        self.nav_detail = None
        self.composer = Editor()
        self.answer = Editor()
        self.events = queue.Queue()
        self.question = None
        self.closing = threading.Event()
        self.worker = None
        self.cancellation = None
        self.sidebar = True
        self.scroll = 0
        self.previous_rows = 0
        self.previous_body = None
        self.palette = None
        self.selection = 0
        self.model = next((value for flag, value in zip(options, options[1:])
                           if flag in {'-m', '--model'}), 'Default model')
        self.commands = [tuple(line.split(maxsplit=1)) for line in HELP.splitlines()]
        self.commands.append(('/help', 'Show all workspace commands'))
        self.commands.extend([('/coordinate', 'REQUEST · Plan and delegate a read-only investigation'),
                              ('/workers', 'Inspect worker sessions'),
                              ('/sessions', 'Switch or resume a coordinator session'),
                              ('/projects-view', 'Browse projects, goals and tasks')])
        self.commands_with_argument = {'/link', '/reference', '/refresh', '/draft',
                                       '/review-draft', '/record-post', '/verify-post', '/open', '/coordinate'}
        self.accent = curses.A_BOLD
        if curses.has_colors():
            curses.start_color()
            try:
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                self.accent |= curses.color_pair(1)
            except curses.error:
                pass
        self.window.timeout(80)
        curses.set_escdelay(25)

    def work(self, request, follow_up):
        def emit(kind, text):
            self.events.put(('message', (kind, text)))

        def prompt(label=''):
            reply = queue.Queue()
            self.events.put(('prompt', (label or 'Update line · enter . to finish', reply)))
            while not self.closing.is_set():
                try:
                    result = reply.get(timeout=0.1)
                except queue.Empty:
                    continue
                if result is not None:
                    return result
                break
            raise EOFError

        old_output, old_prompt = self.workspace.output, self.workspace.prompt
        self.workspace.output = lambda *parts: emit('Workspace', ' '.join(map(str, parts)))
        self.workspace.prompt = prompt
        try:
            if follow_up or request.startswith('/coordinate ') or not request.startswith('/'):
                self.coordinate(request, follow_up, emit)
            elif request.startswith('/'):
                command, _, argument = request.partition(' ')
                self.workspace.command(command, argument.strip())
        except (EOFError, KeyboardInterrupt):
            emit('Status', 'Cancelled.')
        except (OSError, ValueError, OutcomeError) as exc:
            if not self.cancellation or not self.cancellation.requested:
                emit('Status', 'Could not complete the request: ' + display(exc))
        finally:
            self.workspace.output, self.workspace.prompt = old_output, old_prompt
            self.events.put(('done', None))

    def coordinate(self, request, follow_up, emit):
        coordinator = Coordinator(self.exe, self.options,
                                  lambda event, value: self.events.put((event, value)),
                                  self.cancellation, self.worker_directory)
        if follow_up:
            assignment, revision, admission, observed, baseline, kind = follow_up
            if workspace_revision(self.workspace.root) != revision:
                emit('Continuation', 'Paused: the reviewed workspace revision changed.')
                return
            plan = Plan(assignment.task, (assignment,), None, model=coordinator.model)
            plan = review_if_needed(coordinator, admission, plan, emit,
                                    observed=observed if baseline is not None and observed is not None
                                    and observed > baseline else None,
                                    prior_upper=baseline, prior_kind=kind)
            if plan:
                if plan.workers != (assignment,):
                    emit('Revised follow-up', '; '.join(f'{step.title} — {step.task}' for step in plan.workers))
                self.report(coordinator.batch(plan.workers, context=self.report_context, admission=admission), emit)
            return
        goal = request.removeprefix('/coordinate ').strip()
        store = self.workspace.store
        if goal == 'estimate' and self.workspace.intent:
            duration = recorded_duration(forecast_for_goal(store, self.workspace.intent))
            if duration:
                emit('Estimate', duration)
                return
        if self.workspace.request is None:
            self.workspace.request = goal
        intent_revision = None
        if self.workspace.intent:
            intent_revision = store.inspect(self.workspace.intent)['intent']['revision_hash']
            Admission(store, self.workspace.intent, intent_revision).check()
        emit('Coordinator', 'Preparing a plan to delegate this request.')
        context = '\n'.join(f'{kind}: {text[:750]}' for kind, text in list(self.messages)[-8:]
                            if kind in {'You', 'Plan', 'Coordinator report'})
        contents = goal + ('\n\nRecent coordinator context:\n' + context if context else '')
        state = store.materialize()
        active_caps = active_hard_window_ids(state, at_ms=int(time.time() * 1000))
        if active_caps:
            if not self.workspace.intent:
                submitted = store.submit_intent(goal)
                self.workspace.intent = submitted['intent_id']
                intent_revision = submitted['revision_hash']
            admission = Admission(store, self.workspace.intent, intent_revision)
            planning = Assignment('Plan coordinator request', goal[:600], 1)
            attempt = admission.start(self.session_id, planning, 'plan')
            status = 'Needs review'
            try:
                plan = coordinator.plan(contents)
                status = 'Reported'
            finally:
                admission.finish(attempt, planning, 'Stopped' if self.cancellation.requested else status)
        else:
            plan = coordinator.plan(contents)
        if self.cancellation.requested:
            return
        if plan.kind == 'estimate':
            emit('Estimate', 'A worker will provide a heuristic estimate. Use “estimate” on a saved goal '
                 'to view its recorded comparable-run forecast.')
        revision = workspace_revision(self.workspace.root)
        emit('Plan', f'{plan.kind.capitalize()} · {plan.goal}\nWorkspace: {self.workspace.root}'
             f' · up to {plan.steps} worker steps\n' + '\n'.join(
                 f'{step.title} — {step.task}' for step in plan.workers))
        if plan.follow_up:
            emit('Proposed continuation', f'{plan.follow_up.title} — {plan.follow_up.task}')
            if revision is None:
                emit('Continuation', 'Automatic continuation requires a clean Git checkout.')
        if plan.boundary:
            emit('Coordinator', 'Needs a scope decision: ' + plan.boundary +
                 '\nNo workers started. Reply with a narrower request or use an interface that supports the required permission.')
            return
        if not self.workspace.intent:
            submitted = store.submit_intent(goal)
            self.workspace.intent = submitted['intent_id']
            intent_revision = submitted['revision_hash']
        admission = Admission(store, self.workspace.intent, intent_revision)
        admission.check()
        original = plan
        plan = review_if_needed(coordinator, admission, plan, emit)
        if plan is None:
            return
        if plan != original:
            emit('Revised plan', f'{plan.steps} worker steps · ' + '; '.join(
                f'{step.title} — {step.task}' for step in plan.workers))
        baseline = admission.budget(plan)['upper_per_worker'] if plan.follow_up else None
        recorded = store.append_event(self.workspace.intent, 'terminal.coordinator_plan', {
            'request': goal, 'outcome': plan.goal, 'kind': plan.kind,
            'workers': [{'title': item.title, 'task': item.task, 'steps': item.steps} for item in plan.workers],
            'follow_up': ({'title': plan.follow_up.title, 'task': plan.follow_up.task, 'steps': plan.follow_up.steps}
                          if plan.follow_up else None),
            'workspace_revision': revision.decode('ascii') if revision else None,
        }, expected_revision_hash=intent_revision)
        reports = coordinator.batch(plan.workers, kind=plan.kind, admission=admission)
        self.report(reports, emit, kind=plan.kind)
        if (plan.follow_up and revision and not self.cancellation.requested
                and all(status == 'Reported' for _, status, _, _ in reports)):
            context = '\n'.join(f'{title}: {answer}' for title, _, answer, _ in reports)
            observed = (admission.observed_peak(recorded['record']['seq'], {row[3] for row in reports})
                        if baseline is not None else None)
            self.events.put(('offer', (plan.follow_up, revision, context, admission, observed, baseline, plan.kind)))
        elif plan.follow_up:
            emit('Continuation', 'Waiting: a worker needs review or the workspace could not be pinned.')

    def report(self, reports, emit, *, kind='investigation'):
        lines = []
        for title, status, answer, _ in reports:
            notes = [line.strip() for line in answer.splitlines() if line.strip()]
            summary = '\n'.join(notes[:3 if kind == 'estimate' else 1])
            lines.append(f'{title} · {status}' + (f' — {summary[:320]}' if summary else ''))
        emit('Coordinator report', '\n'.join(lines) + '\nWorker observations are unverified. Ctrl+W opens details.')

    def submit(self, request, *, follow_up=None):
        self.pause()
        if request == '/workers':
            self.open_workers()
            return
        if request in {'/sessions', '/projects-view'}:
            self.open_catalog(request)
            return
        if request == '/coordinate':
            self.composer = Editor('/coordinate ')
            return
        if request == '/new':
            self.save_session()
            if self.session_lock:
                self.session_lock.close()
                self.session_lock = None
            self.session_id = uuid4().hex
            self.attached_workers.clear()
            self.worker_sources.clear()
            self.messages.clear()
            self.workers.clear()
            self.worker_logs.clear()
        self.messages.append(('You', request))
        self.scroll = 0
        coordinated = follow_up or request.startswith('/coordinate ') or not request.startswith('/')
        self.reviewing_workers = False
        self.redirected = False
        self.cancellation = WorkerCancellation() if coordinated else None
        self.worker = threading.Thread(target=self.work, args=(request, follow_up), daemon=True)
        self.save_session()
        self.worker.start()

    def read_events(self):
        changed = False
        while True:
            try:
                event, data = self.events.get_nowait()
            except queue.Empty:
                return changed
            changed = True
            if event == 'done':
                if self.cancellation and self.cancellation.requested:
                    self.messages.append(('Status', 'Request interrupted.'))
                self.worker = self.cancellation = None
                self.save_session()
            elif event == 'worker':
                worker_id, *row = data
                self.workers[worker_id] = row
                new = worker_id not in self.attached_workers
                self.attached_workers.add(worker_id)
                if new:
                    self.worker_sources[worker_id] = self.session_id
                    self.save_session()
            elif event == 'worker_log':
                worker_id, line = data
                self.worker_logs.setdefault(worker_id, []).append(line)
            elif event == 'offer':
                assignment, revision, self.report_context, *review = data
                self.follow_up_review = review
                if (not self.composer.text and not self.reviewing_workers and not self.redirected
                        and not self.cancellation.requested):
                    self.continuation = Continuation.arm(assignment, revision)
                else:
                    self.messages.append(('Continuation', 'Paused because you are reviewing or redirecting the work.'))
            elif event == 'prompt':
                self.question = data
                self.answer = Editor()
                self.scroll = 0
            else:
                self.messages.append(data)

    def pause(self):
        if self.continuation and self.continuation.deadline is not None:
            self.continuation.pause()
            self.messages.append(('Continuation', 'Paused. Your input can redirect the coordinator.'))

    def open_workers(self):
        self.reviewing_workers = True
        self.worker_view = True
        for worker_id in sorted(self.attached_workers):
            if worker_id in self.workers:
                continue
            if data := read_record(self.worker_directory / f'{worker_id}.json'):
                self.workers[worker_id] = (data['title'], data['state'], '', data['session'])
                self.worker_logs[worker_id] = data['transcript']

    def save_session(self):
        if not self.messages:
            return
        try:
            if self.session_lock is None:
                self.session_lock = self.catalog.lock_session(self.session_id)
            if self.session_lock is None:
                raise ValueError('The session is open in another terminal.')
            save_record(self.catalog.directory / f'{self.session_id}.json', {
                'id': self.session_id, 'updated': time.time(), 'root': str(self.workspace.root),
                'session': self.workspace.session, 'request': self.workspace.request,
                'intent': self.workspace.intent, 'workers': sorted(self.attached_workers),
                'worker_sources': self.worker_sources,
                'messages': [[kind, text[:2000]] for kind, text in list(self.messages)[-150:]],
                'draft': self.composer.text[:10000], 'scroll': self.scroll,
            })
        except ValueError as exc:
            self.messages.append(('Status', 'Could not save the session: ' + display(exc)))

    def open_catalog(self, view):
        self.pause()
        self.nav_detail = None
        self.reviewing_workers = True
        if view == '/sessions':
            self.save_session()
            sessions = self.catalog.sessions()
            for row in sessions:
                row['active_elsewhere'] = row['id'] != self.session_id and self.catalog.session_active(row['id'])
            self.navigation = [('Sessions', sessions, None)]
        else:
            try:
                self.navigation = [('Projects', self.catalog.projects(), None)]
            except (OSError, ValueError) as exc:
                self.messages.append(('Status', 'Projects unavailable: ' + display(exc)))
        self.nav_selection = 0

    def resume(self, row, *, new=False):
        if row.get('root') != str(self.workspace.root):
            self.nav_detail = 'This saved session belongs to a different workspace.'
            return
        if row.get('active_elsewhere') and not new:
            self.navigation = []
            self.worker_view = self.reviewing_workers = True
            self.observed_session = row['id']
            self.worker_selection = self.worker_scroll = 0
            return
        if self.worker:
            self.nav_detail = 'This terminal has an active turn. Return to it or stop it before switching.'
            return
        if not new and row['id'] == self.session_id:
            self.navigation = []
            return
        next_id = uuid4().hex if new else row['id']
        next_lock = self.catalog.lock_session(next_id)
        if next_lock is None:
            self.nav_detail = 'Open in another terminal. Use N to start a separate session with its saved workers.'
            return
        self.save_session()
        if self.session_lock:
            self.session_lock.close()
        self.session_lock = next_lock
        self.workspace.reset()
        self.session_id = next_id
        self.attached_workers = {item for item in row.get('workers', [])
                                 if isinstance(item, str) and len(item) == 32 and item.isalnum()}
        self.worker_sources = {item: row.get('worker_sources', {}).get(item, row['id'])
                               for item in self.attached_workers}
        self.workers.clear()
        self.worker_logs.clear()
        self.messages.clear()
        self.composer = Editor('' if new else row.get('draft', ''))
        self.scroll = 0 if new else row.get('scroll', 0)
        if new:
            self.messages.append(('Coordinator', 'New session attached to saved worker records. Ctrl+W inspects them.'))
        else:
            self.workspace.session = row.get('session')
            self.workspace.request = row.get('request')
            self.workspace.intent = row.get('intent')
            self.messages.extend(tuple(item) for item in row.get('messages', []))
        self.navigation = []
        self.save_session()

    def continue_work(self, *, immediate=False):
        if not self.continuation or self.worker:
            return False
        choice = self.continuation.take(self.continuation.revision, immediate=immediate)
        if choice is None:
            return False
        self.submit('Continue: ' + choice.title,
                    follow_up=(choice, self.continuation.revision, *self.follow_up_review))
        return True

    def put(self, y, x, text, width, attr=0):
        height, columns = self.window.getmaxyx()
        width = min(width, columns - x - 1)
        if width < 1 or not 0 <= y < height:
            return
        try:
            self.window.addstr(y, x, wrap(display(text), width)[0], attr)
        except curses.error:
            pass

    def choices(self):
        search = self.palette.text.casefold()
        return [(command, label) for command, label in self.commands
                if search in f'{command} {label}'.casefold()]

    def paint(self):
        w = self.window
        height, width = w.getmaxyx()
        w.erase()
        if height < 9 or width < 24:
            self.put(0, 0, 'Enlarge terminal · Ctrl+C exits', width)
            w.refresh()
            return
        if self.worker_view:
            self.paint_workers(height, width)
            w.refresh()
            return
        if self.navigation:
            self.paint_catalog(height, width)
            w.refresh()
            return
        side = self.sidebar and width >= 92
        body = width - 32 if side else width
        self.put(0, 0, '  OZAGIA  /  WORKSPACE', width, self.accent)
        self.put(1, 2, str(self.workspace.root), width - 3, curses.A_DIM)
        self.put(2, 1, '─' * (width - 3), width - 2, curses.A_DIM)
        if side:
            self.put(4, body + 2, 'WORKSPACE', 28, self.accent)
            goal = self.workspace.intent or 'Unsaved conversation'
            graph = launch_status.read(os.environ.get(launch_status.ENV_LAUNCH_STATUS)) or {}
            for y, text in enumerate(['Goal', goal, '', 'Repository graph',
                                      graph.get('phase', 'Unavailable'), '',
                                      'Agent · OpenCode', self.model, '',
                                      '/scope  Review scope', '/work   Saved goals'], 6):
                if y < height - 2:
                    self.put(y, body + 2, text, 28, curses.A_DIM if y in (6, 9) else 0)
            for y in range(3, height - 1):
                self.put(y, body, '│', 1, curses.A_DIM)

        editor = self.answer if self.question else self.composer
        rows = wrap(editor.text, body - 5)
        prefix = wrap(editor.text[:editor.cursor], body - 5)
        cursor_line, cursor_x = len(prefix) - 1, cells(prefix[-1])
        if cursor_line + 1 < len(rows) and cursor_x == body - 5:
            cursor_line, cursor_x = cursor_line + 1, 0
        first = max(0, cursor_line - 2)
        editor_rows = rows[first:first + 3]
        top = height - len(editor_rows) - 3
        transcript = []
        for kind, text in self.messages:
            if kind in {'Backend', 'Ozagia', 'Tool report', 'Turn result', 'Task activity'}:
                continue
            transcript.append((kind.upper(), self.accent))
            transcript.extend((line, curses.A_DIM if kind == 'Tool report' else 0)
                              for line in wrap(text, body - 5))
            transcript.append(('', 0))
        if not transcript:
            transcript = [('What would you like to do?', curses.A_BOLD),
                          ('Ask a question or describe a change.', curses.A_DIM),
                          ('A project is optional. Ctrl+P opens commands.', curses.A_DIM)]
        activity = [(title, detail) for title, status, detail, _ in self.workers.values()
                    if status == 'Running']
        countdown = self.continuation and self.continuation.deadline is not None
        if countdown:
            seconds = max(0, math.ceil(self.continuation.deadline - time.monotonic()))
            activity.append((f'Next · {self.continuation.assignment.title} · {seconds}s',
                             'Enter Continue now · Esc Pause · type to redirect'))
        if activity:
            limit = max(0, top - 5)
            lines = [line for title, detail in activity for line in (title, detail)]
            if len(lines) > limit:
                lines = lines[-limit:] if limit else []
            for y, line in enumerate(lines, top - len(lines)):
                self.put(y, 2, line, body - 4, curses.A_BOLD)
        else:
            lines = []
        available = top - 3 - len(lines)
        if self.scroll and self.previous_body == body:
            self.scroll += max(0, len(transcript) - self.previous_rows)
        self.scroll = min(self.scroll, max(0, len(transcript) - available))
        self.previous_rows, self.previous_body = len(transcript), body
        end = len(transcript) - self.scroll
        for y, (line, attr) in enumerate(transcript[max(0, end - available):end], 3):
            self.put(y, 2, line, body - 4, attr)
        label = self.question[0] if self.question else 'Message Ozagia'
        if self.worker and self.workers and not self.question:
            label = 'Coordinator active · Ctrl+W Workers'
        elif self.cancellation and not self.question:
            label = 'Coordinator working'
        self.put(top, 1, '─ ' + label, body - 2, self.accent)
        for y, line in enumerate(editor_rows, top + 1):
            self.put(y, 1, '›', 1, self.accent)
            self.put(y, 3, line, body - 4)
        hints = ('Enter Reply   Esc Cancel' if self.question else
                 'Esc Stop   Ctrl+W Workers   PgUp/PgDn Scroll' if self.cancellation else
                 'Enter Send   / Commands   Ctrl+W Workers   Ctrl+B Scope   Ctrl+Q Quit')
        if self.scroll:
            hints = 'End Latest   ' + hints
        self.put(height - 1, 0, ' ' + hints, width - 1, curses.A_REVERSE)
        if self.palette is not None:
            self.paint_palette(height, width)
        else:
            w.move(top + 1 + cursor_line - first, 3 + cursor_x)
        w.refresh()

    def paint_workers(self, height, width):
        self.put(0, 1, 'WORKER SESSIONS · Esc Back', width - 2, self.accent)
        entries = list(self.workers.items())
        logs = self.worker_logs
        if not self.observed_session:
            for index, (worker_id, row) in enumerate(entries):
                source = self.worker_sources.get(worker_id, self.session_id)
                if source == self.session_id or row[1] != 'Running':
                    continue
                if data := read_record(self.worker_directory / f'{worker_id}.json'):
                    state = data['state']
                    if state == 'Running' and not self.catalog.session_active(source):
                        state = 'Interrupted'
                    entries[index] = (worker_id, (data['title'], state, data.get('detail', ''), data['session']))
                    logs[worker_id] = data['transcript']
        if self.observed_session:
            entries, logs = [], {}
            saved = read_record(self.catalog.directory / f'{self.observed_session}.json') or {}
            active = self.catalog.session_active(self.observed_session)
            for worker_id in saved.get('workers', []):
                if isinstance(worker_id, str) and len(worker_id) == 32 and worker_id.isalnum():
                    if data := read_record(self.worker_directory / f'{worker_id}.json'):
                        state = data['state'] if active or data['state'] != 'Running' else 'Interrupted'
                        entries.append((worker_id, (data['title'], state, data.get('detail', ''), data['session'])))
                        logs[worker_id] = data['transcript']
        if not entries:
            self.put(2, 1, 'No workers have started.', width - 2)
            return
        self.worker_selection = min(self.worker_selection, len(entries) - 1)
        worker_id, row = entries[self.worker_selection]
        title, state, _, session = row
        self.put(2, 1, f'{self.worker_selection + 1}/{len(entries)} · {title} · {state}', width - 2, self.accent)
        self.put(3, 1, f'Session: {session or "not yet reported"}', width - 2, curses.A_DIM)
        log = [line for message in logs.get(worker_id, ())
               for line in wrap(message, width - 4)]
        page = height - 6
        self.worker_scroll = min(max(0, len(log) - page), self.worker_scroll)
        end = len(log) - self.worker_scroll
        for y, line in enumerate(log[max(0, end - page):end], 5):
            self.put(y, 2, line, width - 3)
        self.put(height - 1, 0, ' ↑/↓ Worker   PgUp/PgDn Transcript   Esc Back', width - 1, curses.A_REVERSE)

    def paint_catalog(self, height, width):
        label, rows, _ = self.navigation[-1]
        self.put(0, 1, ' / '.join(part for part, _, _ in self.navigation).upper(), width - 2, self.accent)
        page = max(1, height - 7)
        first = max(0, self.nav_selection - page + 1)
        for index, row in enumerate(rows[first:first + page], first):
            if label == 'Sessions':
                request = row.get('request') or next((text for kind, text in row.get('messages', [])
                                                       if kind == 'You'), 'Coordinator session')
                state = ('Running here' if self.worker else 'Current') if row['id'] == self.session_id else (
                    'Open elsewhere' if row.get('active_elsewhere') else 'Saved')
                title = f'{state} · {request} · {len(row.get("workers", []))} workers'
            elif label == 'Projects':
                title = f'{row.name} · {row.project_id}'
            elif label == 'Goals':
                title = f'{row["state"]} · {row["requested_outcome"]}'
            else:
                blocked = ' · Blocked' if row.get('blocked_by') else ''
                title = f'{row["priority"]} · {row["state"]}{blocked} · {row["title"]}'
            self.put(2 + index - first, 1, title, width - 2,
                     curses.A_REVERSE if index == self.nav_selection else 0)
        if not rows:
            self.put(2, 1, 'No records in this view.', width - 2)
        if self.nav_detail:
            for index, line in enumerate(wrap(self.nav_detail, width - 4)[-3:]):
                self.put(height - 4 + index, 1, line, width - 2)
        footer = {'Sessions': 'Enter Open   N New with same workers',
                  'Tasks': 'Enter Details   R Investigate   P Priority   S Manual start'}.get(label, 'Enter Open')
        self.put(height - 1, 0, f' ↑/↓ Select   {footer}   Esc Back', width - 1, curses.A_REVERSE)

    def catalog_key(self, key):
        label, rows, project = self.navigation[-1]
        if key == '\x1b':
            self.navigation.pop()
            self.nav_detail = None
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            self.nav_selection = max(0, min(len(rows) - 1, self.nav_selection + (1 if key == curses.KEY_DOWN else -1)))
            self.nav_detail = None
        elif rows and key in ('\r', curses.KEY_ENTER, 'n', 's', 'y', 'p', 'r'):
            row = rows[self.nav_selection]
            try:
                if label == 'Sessions' and key in ('\r', curses.KEY_ENTER, 'n'):
                    self.resume(row, new=key == 'n')
                elif label == 'Projects' and key in ('\r', curses.KEY_ENTER):
                    self.navigation.append(('Goals', self.catalog.goals(row), row))
                    self.nav_selection = 0
                elif label == 'Goals' and key in ('\r', curses.KEY_ENTER):
                    tasks = [dict(work, intent_id=row['intent_id'])
                             for work in row.get('current_revision_work', [])]
                    for work in tasks:
                        work['priority'] = self.catalog.priority(project, work)
                    self.navigation.append(('Tasks', tasks, project))
                    self.nav_selection = 0
                elif label == 'Tasks':
                    if key == 'r':
                        if project.root != self.workspace.root:
                            self.nav_detail = 'Open this project as the terminal workspace to investigate its tasks.'
                        elif self.worker or self.composer.text:
                            self.nav_detail = 'Return to the current turn or save your draft before starting this investigation.'
                        else:
                            self.composer = Editor(f'/coordinate Investigate {row["work_id"]}: {display(row["title"])}')
                            self.navigation = []
                    elif key == 'p':
                        priorities = ('Normal', 'High', 'Low')
                        value = priorities[(priorities.index(row['priority']) + 1) % len(priorities)]
                        row['priority'] = self.catalog.priority(project, row, value)
                        self.nav_detail = f'Local priority: {value}. Worker scheduling is unchanged.'
                    elif key == 's':
                        self.nav_detail = f'Record manual start for {row["title"]}? Press y to confirm, Esc to leave.'
                    elif key == 'y' and self.nav_detail and self.nav_detail.startswith('Record manual start for '):
                        result = self.catalog.start_manual(project, row)
                        row['state'] = 'running'
                        self.nav_detail = f'Attempt recorded: {result["attempt_id"]}. No worker was launched.'
                    elif key in ('\r', curses.KEY_ENTER):
                        names = {work['work_id']: work['title'] for work in rows}
                        dependencies = ', '.join(names.get(ref, ref) for ref in row.get('depends_on', []))
                        downstream = ', '.join(work['title'] for work in rows
                                               if row['work_id'] in work.get('depends_on', []))
                        self.nav_detail = ('Depends on: ' + (dependencies or 'None') + '\nBlocking: '
                                           + (downstream or 'None') + '\nLocal priority: ' + row['priority'])
            except (OutcomeError, OSError, ValueError, KeyError) as exc:
                self.nav_detail = display(exc)

    def paint_palette(self, height, width):
        size = min(width - 4, 66)
        left = (width - size) // 2
        top = max(3, height // 5)
        count = min(10, height - top - 4)
        matches = self.choices()
        self.selection = min(self.selection, max(0, len(matches) - 1))
        first = max(0, self.selection - count + 1)
        for y in range(top, top + count + 3):
            self.put(y, left, ' ' * size, size, curses.A_REVERSE)
        self.put(top, left, ' Commands · Enter select · Esc close', size, curses.A_REVERSE | curses.A_BOLD)
        query = self.palette.text[-max(1, size // 2 - 2):]
        self.put(top + 1, left, ' / ' + query, size, curses.A_REVERSE)
        for index, (command, label) in enumerate(matches[first:first + count], first):
            marker = '›' if index == self.selection else ' '
            self.put(top + 2 + index - first, left, f' {marker} {command}  {label}', size,
                     curses.A_REVERSE | (curses.A_BOLD if index == self.selection else 0))
        if not matches:
            self.put(top + 2, left, '  No matching commands', size, curses.A_REVERSE)
        self.window.move(top + 1, min(left + 3 + cells(query), left + size - 1))

    def key(self, key):
        if key in ('\x03', '\x11'):
            return False
        if self.navigation:
            self.catalog_key(key)
            return True
        if key == '\t' and not self.question and not self.palette and not self.worker_view:
            self.open_catalog('/sessions')
            return True
        if key == '\x17':
            self.pause()
            if self.worker_view:
                self.worker_view = False
                self.observed_session = None
            else:
                self.open_workers()
            return True
        if self.worker_view:
            if key == '\x1b':
                self.worker_view = False
                self.observed_session = None
            elif key in (curses.KEY_UP, curses.KEY_DOWN):
                self.worker_selection = max(0, self.worker_selection + (1 if key == curses.KEY_DOWN else -1))
                self.worker_scroll = 0
            elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                self.worker_scroll = max(0, self.worker_scroll + (8 if key == curses.KEY_PPAGE else -8))
            return True
        if key in ('\r', curses.KEY_ENTER) and not self.composer.text and self.continue_work(immediate=True):
            return True
        self.pause()
        if key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
            direction = 1 if key == curses.KEY_PPAGE else -1
            self.scroll = max(0, self.scroll + direction * max(1, self.window.getmaxyx()[0] - 8))
        elif key == curses.KEY_END and self.scroll and self.palette is None:
            self.scroll = 0
        elif (key == curses.KEY_HOME and self.palette is None and not self.question
              and not self.composer.text):
            self.scroll = self.previous_rows
        elif self.palette is not None:
            if key == '\x1b':
                self.palette = None
            elif key in (curses.KEY_UP, curses.KEY_DOWN):
                self.selection = max(0, self.selection + (1 if key == curses.KEY_DOWN else -1))
            elif key in ('\r', curses.KEY_ENTER):
                choices = self.choices()
                typed = '/' + self.palette.text.strip()
                name, _, argument = typed.partition(' ')
                if argument and any(command == name for command, _ in self.commands):
                    self.palette = None
                    self.submit(typed)
                elif choices:
                    command, _ = choices[self.selection]
                    self.palette = None
                    if command in self.commands_with_argument:
                        self.composer = Editor(command + ' ')
                    elif command == '/quit':
                        return False
                    else:
                        self.submit(command)
            else:
                self.palette.edit(key)
                self.selection = 0
        elif self.question:
            if key in ('\r', curses.KEY_ENTER, '\x1b'):
                self.question[1].put(None if key == '\x1b' else self.answer.text)
                self.question = None
            else:
                self.answer.edit(key)
        elif key == '\x02':
            self.sidebar = not self.sidebar
        elif self.worker:
            if key == '\x1b' and self.cancellation:
                self.cancellation.cancel()
            else:
                old = self.composer.text
                self.composer.edit(key)
                self.redirected |= old != self.composer.text
        elif key == '\x10' or (key == '/' and not self.composer.text):
            self.palette, self.selection = Editor(), 0
        elif key in ('\r', curses.KEY_ENTER):
            request = self.composer.text.strip()
            if request == '/quit':
                return False
            if request:
                self.composer = Editor()
                self.submit(request)
        else:
            self.composer.edit(key)
        return True

    def read_key(self):
        key = self.window.get_wch()
        if key != '\x1b':
            return key
        self.window.timeout(25)
        prefix = ''
        try:
            for expected in '[200~':
                part = self.window.get_wch()
                if part != expected:
                    curses.unget_wch(part)
                    for char in reversed(prefix):
                        curses.unget_wch(char)
                    return key
                prefix += part
        except curses.error:
            for char in reversed(prefix):
                curses.unget_wch(char)
            return key
        finally:
            self.window.timeout(80)
        pasted = []
        self.pause()
        try:
            while pasted[-6:] != ['\x1b', '[', '2', '0', '1', '~']:
                part = self.window.get_wch()
                if isinstance(part, str):
                    pasted.append(part)
        except curses.error:
            return None
        editor = self.palette if self.palette is not None else self.answer if self.question else self.composer
        if not self.worker_view:
            paste = display(''.join(pasted[:-6]).replace('\r\n', '\n').replace('\r', '\n'))
            editor.text = editor.text[:editor.cursor] + paste + editor.text[editor.cursor:]
            editor.cursor += len(paste)
            self.selection = 0
            if self.worker and editor is self.composer and paste:
                self.redirected = True
        return None

    def run(self):
        try:
            redraw = True
            last_paint = 0.0
            while True:
                if self.read_events() or redraw or time.monotonic() - last_paint >= 1.0:
                    self.paint()
                    last_paint = time.monotonic()
                    redraw = False
                try:
                    key = self.read_key()
                except curses.error:
                    if self.continue_work():
                        redraw = True
                    continue
                if key is not None and not self.key(key):
                    return 0
                redraw = True
        finally:
            self.closing.set()
            if self.cancellation:
                self.cancellation.cancel()
            if self.question:
                self.question[1].put(None)
            if self.worker and self.cancellation:
                self.worker.join(timeout=1.0)
            self.read_events()
            self.save_session()
            if self.session_lock:
                self.session_lock.close()


def run_screen(workspace, exe, options):
    def terminate(*_):
        raise SystemExit(143)

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        def start(window):
            curses.raw()
            curses.nonl()
            sys.stdout.write('\x1b[?2004h')
            sys.stdout.flush()
            try:
                return Screen(window, workspace, exe, options).run()
            finally:
                sys.stdout.write('\x1b[?2004l')
                sys.stdout.flush()

        return curses.wrapper(start)
    finally:
        signal.signal(signal.SIGTERM, previous)
