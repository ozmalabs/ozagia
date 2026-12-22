"""Full-screen Ozagia workspace. Only this module owns the terminal display."""
from __future__ import annotations

import curses
import json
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
from ozagia.harness.agent_service_client import follow as follow_service, request as service_request
from ozagia.harness.agent_workflow import AgentWorkflow
from ozagia.harness.coordinator import Continuation, Plan, WorkerCancellation, useful_goal
from ozagia.harness.terminal_catalog import Catalog, read_record, save_record
from ozagia.harness.terminal_layout import MIN_COLUMNS, MIN_ROWS, WorkspaceLayout
from ozagia.harness.terminal_logo import get_header_lines
from ozagia.harness.terminal_reports import implementation_lines
from ozagia.harness.terminal_workspace import EXIT_COMMANDS, HELP, display
from ozagia.harness.workspace_brief import workspace_brief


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
    def __init__(self, window, workspace, exe, options, *, service=None, service_session=None):
        self.window = window
        self.workspace = workspace
        self.exe = exe
        self.options = options
        self.service = service
        self.service_turn = False
        self.messages = deque(maxlen=1000)
        self.workers = {}
        self.worker_logs = {}
        self.worker_counts = {}
        self.worker_roles = {}
        self.worker_changes = {}
        self.worker_signal_at = {}
        self.mouse_targets = {}
        self.workspace_goal = None
        self.display_goal = 'None set'
        self.project_rows = []
        self.brief_rows = []
        self.task_workers = set()
        self.work_tab = 'Project'
        self.worklog_scroll = dict.fromkeys(self.WORK_TABS, 0)
        self.plan_open = False
        self.plan_offset = 0
        self.current_plan = None
        self.activity_phase = ''
        self.project_status = 'None set'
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
        self.active_task = None
        self.cancellation = None
        self.scroll = 0
        self.previous_rows = 0
        self.previous_body = None
        self.palette = None
        self.selection = 0
        self.commands = [tuple(line.split(maxsplit=1)) for line in HELP.splitlines()]
        self.commands.append(('/help', 'Show all workspace commands'))
        self.commands.extend([('/coordinate', 'REQUEST · Plan and delegate a read-only investigation'),
                              ('/workers', 'Inspect worker sessions'),
                              ('/activity', 'Show the live coordinator and worker graph'),
                              ('/sessions', 'Switch or resume a coordinator session'),
                              ('/projects-view', 'Browse projects, goals and tasks')])
        self.commands_with_argument = {'/link', '/reference', '/refresh', '/draft',
                                       '/review-draft', '/record-post', '/verify-post', '/open', '/coordinate',
                                       '/implement'}
        self.accent = curses.A_BOLD
        self.working_accent = curses.A_BOLD
        self.goal_accent = curses.A_BOLD
        self.tab_accent = curses.A_BOLD | curses.A_REVERSE
        self.animate = not os.environ.get('OZAGIA_REDUCED_MOTION')
        if not os.environ.get('NO_COLOR') and curses.has_colors():
            try:
                curses.use_default_colors()
            except curses.error:
                pass  # Keep readable emphasis when terminal-default backgrounds aren't available.
            else:
                for pair, (attribute, color) in enumerate((
                    ('accent', curses.COLOR_CYAN), ('working_accent', curses.COLOR_GREEN),
                    ('goal_accent', curses.COLOR_YELLOW), ('tab_accent', curses.COLOR_MAGENTA),
                ), 1):
                    try:
                        curses.init_pair(pair, color, -1)
                    except curses.error:
                        continue
                    setattr(self, attribute, getattr(self, attribute) | curses.color_pair(pair))
        self.window.timeout(80)
        curses.set_escdelay(25)
        self.load_project_context()
        if service_session:
            self.session_id = service_session
            self.watch_service()

    def watch_service(self, request=None):
        self.service_turn = True
        self.cancellation = WorkerCancellation()

        def run():
            try:
                if request is not None:
                    service_request(self.service, 'submit', session=self.session_id, request=request)
                follow_service(self.service, self.session_id, self.closing,
                               lambda data: self.events.put(('service_snapshot', data)))
            except (OSError, ValueError) as exc:
                self.events.put(('message', ('Status', f'Agent service: {display(exc)}')))
            finally:
                self.events.put(('done', None))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def work(self, workflow, request, follow_up):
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

        try:
            workflow.submit(request, follow_up=follow_up, prompt=prompt)
        except (EOFError, KeyboardInterrupt):
            self.events.put(('message', ('Status', 'Cancelled.')))
        except (OSError, ValueError, OutcomeError) as exc:
            if not self.cancellation or not self.cancellation.requested:
                self.events.put(('message', ('Status', 'Could not complete the request: ' + display(exc))))
        finally:
            self.events.put(('done', None))

    def submit(self, request, *, follow_up=None):
        self.pause()
        if request == '/workers':
            self.open_workers()
            return
        if request == '/activity':
            self.select_work_tab('Activity')
            return
        if request in {'/sessions', '/projects-view'}:
            if self.service and request == '/sessions':
                self.messages.append(('Service', f'Session {self.session_id} · Reopen with ozagia agent-service tui --session {self.session_id}'))
                return
            self.open_catalog(request)
            return
        if request in {'/coordinate', '/implement'}:
            self.composer = Editor(request + ' ')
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
            self.worker_counts.clear()
            self.worker_roles.clear()
            self.worker_changes.clear()
            self.worker_signal_at.clear()
            self.load_project_status()
            self.current_plan = None
            self.plan_open = False
            self.plan_offset = 0
            self.work_tab = 'Project'
            self.worklog_scroll = dict.fromkeys(self.WORK_TABS, 0)
        self.active_task = ('You', request)
        self.messages.append(self.active_task)
        if follow_up or not request.startswith('/') or request.startswith(('/coordinate ', '/implement ')):
            self.current_plan = None
            self.plan_open = False
            self.plan_offset = 0
        self.activity_phase = 'Starting the request'
        self.task_workers.clear()
        self.scroll = 0
        self.previous_body = None
        coordinated = follow_up or request.startswith(('/coordinate ', '/implement ')) or not request.startswith('/')
        self.reviewing_workers = False
        self.redirected = False
        self.cancellation = WorkerCancellation() if coordinated else None
        if self.service and request != '/new':
            self.watch_service(request)
            return
        workflow = AgentWorkflow(self.workspace, self.exe, self.options, lambda event, data: self.events.put((event, data)),
                                 session_id=self.session_id, cancellation=self.cancellation,
                                 messages=tuple(self.messages), report_context=self.report_context, interactive_routing=True)
        self.worker = threading.Thread(target=self.work, args=(workflow, request, follow_up), daemon=True)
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
                self.active_task = None
                if not self.service_turn:
                    self.load_project_status()
                self.service_turn = False
                self.save_session()
            elif event == 'service_snapshot':
                self.workspace.intent = data.get('intent')
                self.workspace.request = data.get('request')
                self.load_project_context()
                self.messages.clear()
                self.messages.extend(tuple(item) for item in data['messages'])
                for kind, value in data.get('activity', {}).values():
                    if kind == 'plan':
                        try:
                            plan = Plan.parse(json.dumps(value))
                            if plan != self.current_plan:
                                self.current_plan = plan
                                self.plan_offset = 0
                        except ValueError:
                            pass
                    elif kind == 'worker':
                        worker_id, *row = value
                        self.workers[worker_id] = row
                        self.task_workers.add(worker_id)
                        self.attached_workers.add(worker_id)
                    elif kind == 'worker_counts':
                        worker_id, calls, edits = value
                        self.update_worker_counts(worker_id, calls, edits)
                    elif kind == 'worker_role':
                        self.worker_roles[value[0]] = value[1]
                    elif kind == 'edit_report':
                        worker_id, changes = value
                        reported = list(changes)
                        if reported != self.worker_changes.get(worker_id, []):
                            self.worker_signal_at[worker_id] = time.monotonic()
                        self.worker_changes[worker_id] = reported
                    elif kind == 'activity_phase':
                        self.activity_phase = value
                    elif kind == 'project_status':
                        self.project_status = self.goal_status_text(value)
                        self.display_goal = self.goal_label(value)
                if data['state'] == 'interrupted':
                    self.messages.append(('Status', 'The service turn was interrupted.'))
            elif event == 'worker':
                worker_id, *row = data
                self.workers[worker_id] = row
                self.task_workers.add(worker_id)
                new = worker_id not in self.attached_workers
                self.attached_workers.add(worker_id)
                if new:
                    self.worker_sources[worker_id] = self.session_id
                    self.save_session()
            elif event == 'worker_log':
                worker_id, line = data
                self.worker_logs.setdefault(worker_id, []).append(line)
            elif event == 'worker_counts':
                worker_id, calls, edits = data
                self.update_worker_counts(worker_id, calls, edits)
            elif event == 'worker_role':
                worker_id, role = data
                self.worker_roles[worker_id] = role
            elif event == 'implementation_report':
                for title, status, summary, worker_id in data:
                    calls, edits = self.worker_counts.get(worker_id, (0, 0))
                    text = f'{title} · {status} · {calls} calls · {edits} edits'
                    if summary:
                        text += '\n' + '\n'.join(summary)
                    self.messages.append(('Implementation agent report', text +
                                          '\nEdits do not verify the outcome. Ctrl+W opens the agent transcript.'))
            elif event == 'edit_report':
                worker_id, change = data
                self.worker_changes.setdefault(worker_id, []).append(change)
                self.worker_signal_at[worker_id] = time.monotonic()
            elif event == 'plan':
                self.current_plan = data
                self.plan_offset = 0
            elif event == 'activity_phase':
                self.activity_phase = data
            elif event == 'project_status':
                self.project_status = self.goal_status_text(data)
                self.display_goal = self.goal_label(data)
            elif event == 'workspace_goal':
                self.workspace_goal = data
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

    def load_project_context(self):
        try:
            projects = self.workspace.projects()
            links = (self.workspace.store.inspect(self.workspace.intent, events_limit=1)['project_links']
                     if self.workspace.intent else ())
            linked = {row['project_id'] for row in links}
        except (OSError, ValueError, OutcomeError):
            self.project_rows = [('Project registry unavailable', '')]
            self.brief_rows = []
            return
        self.project_rows = [(project['name'], 'Linked goal' if project['project_id'] in linked else 'Registered workspace')
                             for project in sorted(projects, key=lambda row: (row['project_id'] not in linked,
                                                                            row['name'].casefold()))]
        self.brief_rows = workspace_brief(self.workspace, projects)

    def load_project_status(self):
        self.load_project_context()
        self.project_status = 'None set'
        self.display_goal = 'None set'
        if self.workspace.intent:
            try:
                detail = self.workspace.store.inspect(self.workspace.intent)
                goal = detail['intent']
                if not useful_goal(goal.get('interpretation')) and not (
                        self.workspace_goal and self.workspace_goal[0] == self.workspace.intent
                        and useful_goal(self.workspace_goal[1])):
                    for event in reversed(detail['events']):
                        payload = event.get('payload', {})
                        data = payload.get('data', {})
                        if (payload.get('kind') == 'terminal.coordinator_plan'
                                and data.get('request') == goal['requested_outcome']):
                            label = useful_goal(data.get('outcome')) or useful_goal('; '.join(
                                title for worker in data.get('workers', [])
                                if (title := useful_goal(worker.get('title')))))
                            if label:
                                self.workspace_goal = (self.workspace.intent, label)
                                break
                self.project_status = self.goal_status_text(detail['intent'])
                self.display_goal = self.goal_label(detail['intent'])
            except (OSError, ValueError, OutcomeError):
                self.project_status = 'Saved goal status unavailable'
                self.display_goal = 'Unavailable'

    def goal_label(self, goal):
        if label := useful_goal(goal.get('interpretation')):
            return label
        if self.workspace_goal and self.workspace_goal[0] == goal['intent_id']:
            if label := useful_goal(self.workspace_goal[1]):
                return label
        return useful_goal(goal['requested_outcome']) or 'Goal summary unavailable'

    def goal_status_text(self, goal):
        state = display(goal['state']).replace('_', ' ').capitalize()
        return f'{state} · {self.goal_label(goal)}'

    def load_workers(self):
        for worker_id in sorted(self.attached_workers):
            if worker_id in self.worker_logs and not self.service:
                continue
            if data := read_record(self.worker_directory / f'{worker_id}.json'):
                status = 'Interrupted' if data['state'] == 'Running' and not self.worker else data['state']
                self.workers.setdefault(worker_id, (data['title'], status, data.get('detail', ''), data['session']))
                self.worker_logs[worker_id] = data['transcript']
                self.worker_counts.setdefault(worker_id, (data.get('calls', 0), data.get('edits', 0)))
                self.worker_roles.setdefault(worker_id, data.get('kind'))
                self.worker_changes.setdefault(worker_id, data.get('changes', []))

    def open_workers(self):
        self.reviewing_workers = True
        self.worker_view = True
        self.load_workers()

    def save_session(self):
        if self.service:
            return  # Service-owned session records are the source of truth.
        if not self.messages:
            return
        try:
            if self.session_lock is None:
                self.session_lock = self.catalog.lock_session(self.session_id)
            if self.session_lock is None:
                raise ValueError('The session is open in another terminal.')
            record = {
                'id': self.session_id, 'updated': time.time(), 'root': str(self.workspace.root),
                'session': self.workspace.session, 'request': self.workspace.request,
                'intent': self.workspace.intent, 'workers': sorted(self.attached_workers),
                'worker_sources': self.worker_sources,
                'messages': [[kind, text[:2000]] for kind, text in list(self.messages)[-150:]],
                'draft': self.composer.text[:10000],
                'scroll': self.scroll if self.work_tab == 'Project' else self.worklog_scroll['Project'],
                'plan': (dict(self.current_plan.payload(), boundary=self.current_plan.boundary)
                         if self.current_plan else None),
                'workspace_goal': self.workspace_goal,
            }
            if self.workspace.pending_plan is not None:
                record['pending_plan'] = self.workspace.pending_plan
            save_record(self.catalog.directory / f'{self.session_id}.json', record)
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
        self.worker_counts.clear()
        self.worker_roles.clear()
        self.worker_changes.clear()
        self.worker_signal_at.clear()
        self.workspace_goal = None
        self.task_workers.clear()
        self.work_tab = 'Project'
        self.worklog_scroll = dict.fromkeys(self.WORK_TABS, 0)
        self.previous_body = None
        self.current_plan = None
        self.plan_open = False
        self.plan_offset = 0
        self.messages.clear()
        self.composer = Editor('' if new else row.get('draft', ''))
        self.scroll = 0 if new else row.get('scroll', 0)
        if new:
            self.messages.append(('Coordinator', 'New session attached to saved worker records. Ctrl+W inspects them.'))
        else:
            self.workspace.session = row.get('session')
            self.workspace.request = row.get('request')
            self.workspace.intent = row.get('intent')
            self.workspace.pending_plan = row.get('pending_plan') if isinstance(row.get('pending_plan'), dict) else None
            saved_goal = row.get('workspace_goal')
            if (isinstance(saved_goal, list) and len(saved_goal) == 2
                    and all(isinstance(item, str) for item in saved_goal)):
                self.workspace_goal = tuple(saved_goal)
            for kind, text in row.get('messages', []):
                if kind == 'Implementation agent report' and 'Plan document: ' not in text:
                    header, _, body = text.partition('\n')
                    body = body.split('\nEdits do not verify the outcome.', 1)[0]
                    text = '\n'.join([header, *implementation_lines(self.workspace.root, body),
                                      'Edits do not verify the outcome. Ctrl+W opens the agent transcript.'])
                self.messages.append((kind, text))
            if row.get('plan'):
                try:
                    self.current_plan = Plan.parse(json.dumps(row['plan']))
                except ValueError:
                    pass  # Legacy or invalid plan records do not block resume.
        self.load_workers()
        self.load_project_status()
        if self.workspace.intent:
            try:
                detail = self.workspace.store.inspect(self.workspace.intent)
                active = [work for work in detail['work']
                          if work['revision_hash'] == detail['intent']['revision_hash']]
                milestones = {work['work_id']: work['title'] for work in active if work['kind'] == 'milestone'
                              and 'plan_order' in work['details']}
                if milestones and not any(kind == 'Project plan' and 'proposed tasks' in text
                                          for kind, text in self.messages):
                    self.messages = deque(((kind, text.replace(
                        'Plan document only. Milestones and tasks were not imported into project records.\n'
                        'Use /projects-view for records or /link PROJECT to link this goal.',
                        'This document was later converted into native project records.'))
                        for kind, text in self.messages), maxlen=self.messages.maxlen)
                    tasks = sum(work['details'].get('milestone_id') in milestones for work in active)
                    self.messages.append(('Project plan', f'{len(milestones)} milestones · {tasks} proposed tasks\n'
                                          'Saved in project records. Open /projects-view to inspect the plan.'))
            except (OSError, ValueError, OutcomeError):
                pass  # A journal error is already shown in the project status.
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
        width = min(width, columns - x - (y == height - 1))
        if width < 1 or not 0 <= y < height:
            return
        try:
            self.window.addstr(y, x, wrap(display(text), width)[0], attr)
        except curses.error:
            pass

    def title(self, y, x, text, width, attr=0):
        lines = wrap(display(text).replace('\n', ' '), width)
        if len(lines) > 1:
            text = wrap(lines[0], width - 1)[0] + '…'
        self.put(y, x, text, width, attr)

    def choices(self):
        search = self.palette.text.casefold()
        return [(command, label) for command, label in self.commands
                if search in f'{command} {label}'.casefold()]

    def transcript_rows(self, width, *, worklog=False):
        rows = []
        previous = None
        for message in self.messages:
            kind, text = message
            if (kind in {'Backend', 'Ozagia', 'Tool report', 'Turn result', 'Task activity'}
                    or (worklog and (kind == 'Agent-reported changes'
                                     or self.current_plan and kind in {'Plan', 'Revised plan'}))):
                continue
            if kind != previous:
                if rows:
                    rows.append(('', 0))
                rows.append((kind.upper(), self.accent))
                previous = kind
            rows.extend((line, 0) for line in wrap(text, width))
            if not worklog and self.worker and message is self.active_task:
                frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
                spinner = frames[int(time.monotonic() / 0.08) % len(frames)]
                stopping = self.cancellation and self.cancellation.requested
                rows.append((f'{spinner} {"Stopping…" if stopping else "Working…"}', self.working_accent))
        return rows

    def paint_overview(self, y, stop, width):
        def line(text, attr=0):
            nonlocal y
            if y < stop:
                self.title(y, 2, text, width - 4, attr)
                y += 1

        calls, edits = (sum(self.worker_counts.get(worker_id, (0, 0))[idx]
                           for worker_id in self.task_workers) for idx in (0, 1))
        coordinating = self.worker and self.cancellation is not None
        frame = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'[int(time.monotonic() / 0.08) % 10] if coordinating and self.animate else ''
        running = [worker_id for worker_id in self.workers if worker_id in self.task_workers
                   and self.workers[worker_id][1] == 'Running']
        coordinator_status = ('Waiting' if running else 'Working') if coordinating else 'Idle'
        active_count = f' · {len(running)} active' if running else ''
        line(f'{frame + " " if frame else ""}COORDINATOR · {coordinator_status}{active_count}',
             self.working_accent if coordinating else self.accent)
        if coordinating and not running:
            phase = 'Stopping the current work' if self.cancellation.requested else self.activity_phase
            line(phase)
        if running:
            worker_id = running[0]
            title, _, detail, _ = self.workers[worker_id]
            role = self.agent_role(worker_id)
            agent_calls, agent_edits = self.worker_counts.get(worker_id, (0, 0))
            state = 'Stopping · ' if self.cancellation and self.cancellation.requested else ''
            line(f'{role} · {state}{agent_calls} calls · {agent_edits} edits', self.working_accent)
            if stop - y >= 2:
                line(f'{title} — {detail}')
        elif self.task_workers and stop - y >= 2:
            line(f'Agent totals · {calls} calls · {edits} edits')
        fold = '[-]' if self.plan_open else '[+]'
        if y < stop:
            self.mouse_targets['plan'] = (0, y, width, y + 1)
        line(f'{fold} PLAN Ctrl+O · ' + (self.current_plan.goal if self.current_plan else 'No plan yet'), self.accent)
        if self.plan_open and self.current_plan:
            rows = []
            plan = self.current_plan
            if cells(plan.goal) > width - 19:
                rows.extend((text, 0) for text in wrap(plan.goal, width - 4))
            if plan.boundary:
                rows.extend((text, curses.A_BOLD) for text in wrap('Blocked: ' + plan.boundary, width - 4))
            assignments = [(
                item.title + (f' (after: {", ".join(item.depends_on)})' if item.depends_on else ''),
                item.task) for item in plan.workers]
            if plan.follow_up:
                assignments.append(('Follow-up: ' + plan.follow_up.title, plan.follow_up.task))
            for title, task in assignments:
                rows.extend((text, curses.A_BOLD) for text in wrap(title, width - 4))
                rows.extend(('  ' + text, 0) for text in wrap(task, width - 6))
            capacity = max(0, stop - y)
            if len(rows) > capacity and capacity:
                show_range = capacity > 1
                capacity -= int(show_range)
                self.plan_offset = min(self.plan_offset, len(rows) - capacity)
                if show_range:
                    line(f'↑/↓ Plan · {self.plan_offset + 1}–{self.plan_offset + capacity}/{len(rows)}', curses.A_DIM)
            else:
                self.plan_offset = 0
            for text, attr in rows[self.plan_offset:self.plan_offset + capacity]:
                line(text, attr)
        return y

    def agent_role(self, worker_id):
        return {'implementation': 'Implementation agent', 'investigation': 'Investigation agent',
                'estimate': 'Estimate agent', 'project-plan': 'Planning agent',
                'roadmap-review': 'Roadmap review agent'}.get(self.worker_roles.get(worker_id), 'Agent')

    def update_worker_counts(self, worker_id, calls, edits):
        previous = self.worker_counts.get(worker_id, (0, 0))
        self.worker_counts[worker_id] = (calls, edits)
        if calls > previous[0] or edits > previous[1]:
            self.worker_signal_at[worker_id] = time.monotonic()

    WORK_TABS = ('Project', 'Agents', 'Activity')

    def activity_rows(self, width):
        active = self.worker and self.cancellation is not None
        running = {worker_id for worker_id in self.task_workers
                   if active and worker_id in self.workers and self.workers[worker_id][1] == 'Running'}
        stopping = active and self.cancellation.requested
        state = 'Stopping' if stopping else 'Waiting for agents' if running else 'Working' if active else 'Idle'
        summary = f' · {len(running):02d} active' if running else ''
        rows = [(f'Coordinator · {state}{summary}', self.working_accent if active else curses.A_BOLD)]
        if active and self.activity_phase:
            rows.extend((line, 0) for line in wrap(self.activity_phase, width))
        if active and not running and not stopping:
            rows.append(('  ' + self.activity_signal(width - 2, 0), self.working_accent))
        worker_rows = {}
        workers = sorted(self.workers, key=lambda worker_id: worker_id not in running)
        for index, worker_id in enumerate(workers):
            title, status, detail, _ = self.workers[worker_id]
            if status == 'Running' and worker_id not in running:
                status = 'Last reported running'
            last = index == len(workers) - 1
            branch = '└─ ' if last else '├─ '
            indent = '   ' if last else '│  '
            start = len(rows)
            calls, edits = self.worker_counts.get(worker_id, (0, 0))
            rows.append((branch + f'{title} · {status}', self.working_accent if worker_id in running else curses.A_BOLD))
            if worker_id in running and not stopping:
                signal = self.activity_signal(width - 5, index, self.worker_signal_at.get(worker_id))
                rows.append((indent + '  ' + signal, self.working_accent))
            meta = f'{calls} calls · {edits} edits'
            if detail:
                meta += f' · {detail}'
            rows.extend((indent + line, 0) for line in wrap(meta, max(1, width - 3)))
            for change in self.worker_changes.get(worker_id, [])[-3:]:
                rows.extend((indent + '  ' + line, curses.A_DIM)
                            for line in wrap(f'Edit reported: {change}', max(1, width - 5)))
            worker_rows.update(dict.fromkeys(range(start, len(rows)), worker_id))
        if not workers:
            rows.append(('└─ No agent activity yet.', curses.A_DIM))
        return rows, worker_rows

    def activity_signal(self, width, lane, reported_at=None):
        length = max(1, min(width, 36))
        if not self.animate:
            return '─' * length
        now = time.monotonic()
        step = int(now * 12) + lane * 7
        # Moving packets indicate a reported running state, not measured tool throughput.
        pulses = '▒░···········'
        signal = [pulses[(step - column) % len(pulses)] for column in range(length)]
        if reported_at is not None:
            head = int((now - reported_at) * 32)
            for offset, mark in enumerate('█▓▒░'):
                column = head - offset
                if 0 <= column < length:
                    signal[column] = mark
        return ''.join(signal)

    def pane_rule(self, y, width, left, right, title='', *, x=0):
        self.put(y, x, left + '─' * (width - 2) + right, width, curses.A_DIM)
        if title:
            self.put(y, x + 2, f' {title} ', width - 4, self.accent)

    def pane_sides(self, start, stop, width):
        for y in range(start, stop):
            self.put(y, 0, '│', 1, curses.A_DIM)
            self.put(y, width - 1, '│', 1, curses.A_DIM)

    def paint_project_pane(self, x, width, bottom):
        self.pane_rule(2, width, '┌', '┐', 'PROJECTS', x=x)
        for y in range(3, bottom):
            self.put(y, x, '│', 1, curses.A_DIM)
            self.put(y, x + width - 1, '│', 1, curses.A_DIM)
        self.pane_rule(bottom, width, '└', '┘', x=x)
        rows = self.project_rows or [('None registered', '')]
        y = 3
        for name, status in rows:
            if y >= bottom - 1:
                break
            self.title(y, x + 2, name, width - 4, self.goal_accent)
            if status:
                self.title(y + 1, x + 2, status, width - 4, curses.A_DIM)
            y += 2
        for row in self.brief_rows[1:]:
            if y >= bottom - 1:
                break
            for line in wrap(row, width - 4):
                if y >= bottom - 1:
                    break
                self.title(y, x + 2, line, width - 4)
                y += 1
        self.title(bottom - 1, x + 2, '/projects-view', width - 4, self.accent)
        self.mouse_targets['project-browser'] = (x, 2, x + width, bottom + 1)

    def paint(self):
        w = self.window
        height, width = w.getmaxyx()
        self.mouse_targets.clear()
        w.erase()
        if height < MIN_ROWS or width < MIN_COLUMNS:
            self.put(0, 0, f'Resize to {MIN_COLUMNS}×{MIN_ROWS} · Ctrl+C exits', width)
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
        side = 28 if width >= 96 else 0
        body = width - side - 1 if side else width
        self.title(0, 2, f'ozAGIa · Ozma   /   {self.workspace.root.name}', width - 4, self.accent)
        self.title(1, 2, 'Goal: ' + self.display_goal, width - 4, self.goal_accent)
        if not side and self.project_rows:
            names = ', '.join(name for name, _ in self.project_rows)
            self.title(0, 2, f'ozAGIa · Ozma   /   {names}', width - 4, self.accent)

        editor = self.answer if self.question else self.composer
        rows = wrap(editor.text, body - 5)
        prefix = wrap(editor.text[:editor.cursor], body - 5)
        cursor_line, cursor_x = len(prefix) - 1, cells(prefix[-1])
        if cursor_line + 1 < len(rows) and cursor_x == body - 5:
            cursor_line, cursor_x = cursor_line + 1, 0
        editor_limit = min(3, max(1, height - 13))
        first = max(0, cursor_line - editor_limit + 1)
        editor_rows = rows[first:first + editor_limit]
        status_rows = max(6, height // 3) if self.plan_open else 4 if self.worker else 3 if self.task_workers else 2
        layout = WorkspaceLayout.fit(height, len(editor_rows), status_rows=status_rows)
        header_rows, overview_stop, log_bottom, top = layout.status, layout.worklog, layout.worklog_bottom, layout.composer
        if side:
            self.paint_project_pane(body + 1, side, log_bottom)
        status_start = header_rows + 1
        self.pane_rule(header_rows, body, '┌', '┐', 'STATUS')
        self.pane_sides(status_start, overview_stop, body)
        self.mouse_targets['status'] = (0, status_start, body, overview_stop)
        self.paint_overview(status_start, overview_stop, body)
        tabs = [(tab, f'[{tab}]' if tab == self.work_tab else tab) for tab in self.WORK_TABS]
        prefix = 'WORKLOG · ' if body >= 32 else ''
        log_title = prefix + ' '.join(label for _, label in tabs)
        if body >= 48:
            log_title += ' · Ctrl+T'
        self.pane_rule(overview_stop, body, '├', '┤', log_title)
        tab_x = 3 + cells(prefix)
        for tab, label in tabs:
            if tab == self.work_tab:
                self.put(overview_stop, tab_x, label, body - tab_x - 1, self.tab_accent)
            self.mouse_targets[tab] = (tab_x, overview_stop, tab_x + cells(label), overview_stop + 1)
            tab_x += cells(label) + 1
        self.pane_rule(log_bottom, body, '└', '┘')
        log_top = overview_stop + 1
        self.pane_sides(log_top, log_bottom, body)
        if self.work_tab == 'Project' and self.display_goal != 'None set' and log_top < log_bottom - 1:
            self.put(log_top, 2, 'Project status: ' + self.project_status.split(' · ', 1)[0], body - 4)
            log_top += 1
        transcript = self.transcript_rows(body - 5, worklog=True)
        agent_rows = {}
        if self.work_tab == 'Activity':
            transcript, agent_rows = self.activity_rows(body - 4)
        elif self.work_tab == 'Agents':
            transcript = []
            for worker_id, (title, status, detail, _) in self.workers.items():
                start = len(transcript)
                calls, edits = self.worker_counts.get(worker_id, (0, 0))
                transcript.extend((text, curses.A_BOLD) for text in wrap(f'{title} · {status}', body - 4))
                transcript.append((self.agent_role(worker_id), curses.A_DIM))
                transcript.extend(('  ' + text, 0) for text in wrap(f'{calls} calls · {edits} edits · {detail}', body - 6))
                for change in self.worker_changes.get(worker_id, [])[-3:]:
                    transcript.extend(('  ' + text, curses.A_DIM)
                                      for text in wrap(f'Edit reported: {change}', body - 6))
                agent_rows.update(dict.fromkeys(range(start, len(transcript)), worker_id))
            if not transcript:
                transcript = [('No agent activity yet.', curses.A_DIM)]
        welcome = not transcript
        if welcome:
            transcript = [(line, attr) for text, attr in (
                ('What would you like to do?', curses.A_BOLD),
                *((row, 0) for row in self.brief_rows),
                ('Ctrl+P opens the command menu.', curses.A_DIM),
            ) for line in wrap(text, body - 4)]
        activity = []
        countdown = self.continuation and self.continuation.deadline is not None
        if countdown:
            seconds = max(0, math.ceil(self.continuation.deadline - time.monotonic()))
            activity.append((f'Next · {self.continuation.assignment.title} · {seconds}s',
                             'Enter Continue now · Esc Pause · type to redirect'))
        if activity:
            limit = max(0, log_bottom - log_top - 1)
            lines = [line for title, detail in activity for line in (title, detail)]
            if len(lines) > limit:
                lines = lines[-limit:] if limit else []
            for y, line in enumerate(lines, log_bottom - len(lines)):
                self.put(y, 2, line, body - 4, curses.A_BOLD)
        else:
            lines = []
        available = max(0, log_bottom - log_top - len(lines))
        if self.work_tab != 'Activity' and self.scroll and self.previous_body == body:
            self.scroll += max(0, len(transcript) - self.previous_rows)
        self.scroll = min(self.scroll, max(0, len(transcript) - available))
        self.previous_rows, self.previous_body = len(transcript), body
        end = len(transcript) - self.scroll
        start = max(0, end - available)
        if self.work_tab == 'Activity':
            start, end = self.scroll, self.scroll + available
        elif welcome:
            start, end = 0, available
        for y, (line, attr) in enumerate(transcript[start:end], log_top):
            self.put(y, 2, line, body - 4, attr)
            if worker_id := agent_rows.get(start + y - log_top):
                self.mouse_targets[('agent', worker_id, y)] = (0, y, body, y + 1)
        self.mouse_targets['worklog'] = (0, log_top, body, log_bottom)
        label = self.question[0] if self.question else 'Message Ozagia'
        self.put(top, 1, '─ ' + label, body - 2, self.accent)
        for y, line in enumerate(editor_rows, top + 1):
            self.put(y, 1, '›', 1, self.accent)
            self.put(y, 3, line, body - 4)
        hints = ('^D Detach   Esc Stop   ^T Tabs   ^W Details' if self.service_turn else
                 'Enter Reply   Esc Cancel' if self.question else
                 'Esc Stop   ^O Plan   ^T Tabs   ^W Details' if self.cancellation else
                 'Enter Send   / Commands   ^O Plan   ^T Tabs   ^W Details')
        if self.scroll:
            hints = 'End Latest   ' + hints
        self.put(height - 1, 0, ' ' + hints, width - 1, curses.A_REVERSE)
        if self.palette is not None:
            self.paint_palette(height, width)
        else:
            w.move(top + 1 + cursor_line - first, 3 + cursor_x)
        w.refresh()

    def paint_workers(self, height, width):
        # Render logo header for worker view
        logo_lines = get_header_lines(width)
        for y, line in enumerate(logo_lines):
            self.put(y, 0, line, width, self.accent)
        logo_height = len(logo_lines)
        self.put(logo_height, 1, 'WORKER SESSIONS · Esc Back', width - 2, self.accent)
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
            self.put(logo_height + 2, 1, 'No workers have started.', width - 2)
            return
        self.worker_selection = min(self.worker_selection, len(entries) - 1)
        worker_id, row = entries[self.worker_selection]
        title, state, _, session = row
        self.put(logo_height + 2, 1, f'{self.worker_selection + 1}/{len(entries)} · {title} · {state}', width - 2, self.accent)
        self.put(logo_height + 3, 1, f'Session: {session or "not yet reported"}', width - 2, curses.A_DIM)
        log = [line for message in logs.get(worker_id, ())
               for line in wrap(message, width - 4)]
        page = height - logo_height - 6
        self.worker_scroll = min(max(0, len(log) - page), self.worker_scroll)
        end = len(log) - self.worker_scroll
        for y, line in enumerate(log[max(0, end - page):end], logo_height + 5):
            self.put(y, 2, line, width - 3)
        self.put(height - 1, 0, ' ↑/↓ Worker   PgUp/PgDn Transcript   Esc Back', width - 1, curses.A_REVERSE)

    def paint_catalog(self, height, width):
        # Render logo header for catalog view
        logo_lines = get_header_lines(width)
        for y, line in enumerate(logo_lines):
            self.put(y, 0, line, width, self.accent)
        logo_height = len(logo_lines)
        label, rows, _ = self.navigation[-1]
        self.put(logo_height, 1, ' / '.join(part for part, _, _ in self.navigation).upper(), width - 2, self.accent)
        page = max(1, height - logo_height - 7)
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
                title = (f'Milestone · {row["title"]}' if row.get('kind') == 'milestone'
                         else f'{row["priority"]} · {row["state"]}{blocked} · {row["title"]}')
            self.put(logo_height + 2 + index - first, 1, title, width - 2,
                     curses.A_REVERSE if index == self.nav_selection else 0)
        if not rows:
            self.put(logo_height + 2, 1, 'No records in this view.', width - 2)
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
                    detail = self.catalog.store(project).inspect(row['intent_id'])
                    records = {work['work_id']: work for work in detail['work']}
                    tasks = [dict(records.get(work['work_id'], {}), **work, intent_id=row['intent_id'])
                             for work in row.get('current_revision_work', [])]
                    for work in tasks:
                        work['priority'] = self.catalog.priority(project, work)
                    self.navigation.append(('Tasks', tasks, project))
                    self.nav_selection = 0
                elif label == 'Tasks':
                    if row.get('kind') == 'milestone' and key in {'r', 'p', 's', 'y'}:
                        self.nav_detail = 'A milestone groups planned work. Select one of its tasks to act on it.'
                        return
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
                        details = row.get('details', {})
                        milestone = names.get(details.get('milestone_id'))
                        description = details.get('description')
                        if row.get('kind') == 'milestone':
                            count = sum(work.get('details', {}).get('milestone_id') == row['work_id'] for work in rows)
                            self.nav_detail = f'{count} planned tasks in this milestone.'
                        elif milestone or description:
                            self.nav_detail = '\n'.join(filter(None, [f'Milestone: {milestone}' if milestone else '', description]))
                        else:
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

    def select_work_tab(self, tab):
        if tab == self.work_tab:
            return
        self.reviewing_workers = True
        self.worklog_scroll[self.work_tab] = self.scroll
        self.work_tab = tab
        self.scroll = self.worklog_scroll[tab]
        self.previous_body = 0

    def mouse(self):
        try:
            _, x, y, _, buttons = curses.getmouse()
        except curses.error:
            return
        if self.question or self.palette:
            return
        delta = 3 if buttons & curses.BUTTON4_PRESSED else -3 if buttons & getattr(curses, 'BUTTON5_PRESSED', 0) else 0
        clicked = buttons & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED)
        if not (delta or clicked):
            return
        self.pause()
        if self.worker_view:
            self.worker_scroll = max(0, self.worker_scroll + delta)
            return
        if self.navigation:
            if delta:
                self.catalog_key(curses.KEY_UP if delta > 0 else curses.KEY_DOWN)
            return
        for target, (left, top, right, bottom) in self.mouse_targets.items():
            if not (left <= x < right and top <= y < bottom):
                continue
            if clicked and target == 'plan':
                self.plan_open = not self.plan_open
                return
            if clicked and target == 'project-browser':
                self.open_catalog('/projects-view')
                return
            if clicked and target in self.WORK_TABS:
                self.select_work_tab(target)
                return
            if clicked and isinstance(target, tuple) and target[0] == 'agent':
                self.open_workers()
                self.worker_selection = list(self.workers).index(target[1])
                self.worker_scroll = 0
                return
            if delta and target == 'status' and self.plan_open:
                self.plan_offset = max(0, self.plan_offset - delta)
                return
            if delta and target == 'worklog':
                self.scroll = max(0, self.scroll + (-delta if self.work_tab == 'Activity' else delta))
                return

    def key(self, key):
        if key == '\x04' and self.service:
            return False  # Detach without sending cancellation to the service.
        if key in ('\x03', '\x11'):
            return False
        if key == curses.KEY_MOUSE:
            self.mouse()
            return True
        if self.navigation:
            self.catalog_key(key)
            return True
        if key == '\t' and not self.question and not self.palette and not self.worker_view:
            if self.service:
                self.submit('/sessions')
            else:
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
        if key in ('\x0f', '\x14') and not self.question and not self.palette:
            self.pause()
            if key == '\x0f':
                self.plan_open = not self.plan_open
            else:
                index = self.WORK_TABS.index(self.work_tab)
                self.select_work_tab(self.WORK_TABS[(index + 1) % len(self.WORK_TABS)])
            return True
        if key in ('\r', curses.KEY_ENTER) and not self.composer.text and self.continue_work(immediate=True):
            return True
        self.pause()
        if self.plan_open and self.current_plan and not self.question and not self.palette and key in (
                curses.KEY_UP, curses.KEY_DOWN):
            self.plan_offset = max(0, self.plan_offset + (1 if key == curses.KEY_DOWN else -1))
        elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
            toward_end = key == curses.KEY_NPAGE
            direction = 1 if toward_end == (self.work_tab == 'Activity') else -1
            self.scroll = max(0, self.scroll + direction * max(1, self.window.getmaxyx()[0] - 8))
        elif key == curses.KEY_END and self.palette is None and (self.scroll or self.work_tab == 'Activity'):
            self.scroll = self.previous_rows if self.work_tab == 'Activity' else 0
        elif (key == curses.KEY_HOME and self.palette is None and not self.question
              and not self.composer.text):
            self.scroll = 0 if self.work_tab == 'Activity' else self.previous_rows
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
                    elif command in EXIT_COMMANDS:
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
        elif self.worker:
            if key == '\x1b' and self.cancellation:
                if self.service_turn:
                    try:
                        service_request(self.service, 'cancel', session=self.session_id)
                    except (OSError, ValueError) as exc:
                        self.messages.append(('Status', f'Could not cancel: {display(exc)}'))
                    else:
                        self.cancellation.cancel()
                else:
                    self.cancellation.cancel()
            else:
                old = self.composer.text
                self.composer.edit(key)
                self.redirected |= old != self.composer.text
        elif key == '\x10' or (key == '/' and not self.composer.text):
            self.palette, self.selection = Editor(), 0
        elif key in ('\r', curses.KEY_ENTER):
            request = self.composer.text.strip()
            if request in EXIT_COMMANDS:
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
                if self.read_events() or redraw or time.monotonic() - last_paint >= (
                        0.08 if self.worker and self.animate else 1.0):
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
            if self.cancellation and not self.service_turn:
                self.cancellation.cancel()
            if self.question:
                self.question[1].put(None)
            if self.worker and self.cancellation:
                self.worker.join(timeout=1.0)
            self.read_events()
            self.save_session()
            if self.session_lock:
                self.session_lock.close()


def run_screen(workspace, exe, options, *, service=None, service_session=None):
    def terminate(*_):
        raise SystemExit(143)

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        def start(window):
            curses.raw()
            curses.nonl()
            curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED | curses.BUTTON4_PRESSED
                             | getattr(curses, 'BUTTON5_PRESSED', 0))
            curses.mouseinterval(120)
            sys.stdout.write('\x1b[?2004h')
            sys.stdout.flush()
            try:
                return Screen(window, workspace, exe, options, service=service, service_session=service_session).run()
            finally:
                curses.mousemask(0)
                sys.stdout.write('\x1b[?2004l')
                sys.stdout.flush()

        return curses.wrapper(start)
    finally:
        signal.signal(signal.SIGTERM, previous)
