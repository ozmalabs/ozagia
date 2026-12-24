"""Explore Ozagia through the experimental local native intent workspace."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from functools import partial
from importlib import import_module
import json
import os
import sys
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from .core.outcomes import OutcomeStore
from .core.outcomes.gates import _snapshot_gate_status, decide_gate, gate_status
from .core.project_registry import active_registrations, add_project
from .native_navigation import Inspection, VIEWS, Workspace


def _registration(root, project):
    matches = [p for p in active_registrations(root) if p.project_id == project]
    if len(matches) != 1:
        raise ValueError('inactive or ambiguous project')
    return matches[0]


def decision_queue(root: Path, project: str) -> dict:
    """Local operator only. Omit targets, paths, prompts and evidence contents."""
    reg = _registration(root, project)
    store = OutcomeStore(reg.root, state_dir=reg.state_dir)
    state = store.read_snapshot()
    rows = []
    for gate_id, gate in state.gates.items():
        intent = gate.intent_id
        if not any(link.payload.get('project_id') == project for link in state.project_links_for(intent)):
            continue
        if gate.payload.get('revision_hash') != state.intent(intent).revision_hash:
            continue
        status = _snapshot_gate_status(store, state, intent, gate_id)
        if status.status != 'pending':
            continue
        revision = state.intent(intent).revision
        rows.append(dict(id=gate_id, label=f'{intent} · {gate_id}', detail=(
            f'Project: {project} · Revision {revision} · Pending · '
            f'{"Required" if status.required else "Optional"}\n'
            f'Evidence references: {len(status.evidence_refs)}. '
            'Inspect the current action and consequences in the authorized console before deciding.'
        )))
    if store.read_snapshot().cursor != state.cursor or _registration(root, project) != reg:
        raise ValueError('scope changed during snapshot')
    return dict(title=f'Needs you · {project} · Journal {state.cursor}', rows=rows)


class Rehearsal:
    """Only the two temporary gates can receive a decision. No external root or actor."""

    def __init__(self, stack):
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        project = self.root / 'workspace'
        project.mkdir()
        add_project(self.root, 'atlas', 'Atlas', project)
        self.store = OutcomeStore(project)
        self.gates = {'review-source': 'index', 'check-tests': 'release'}
        for gate, intent in self.gates.items():
            self.store.submit_intent('Example task', intent_id=intent)
            self.store.link_project(intent, 'atlas')
            self.store.record_gate(intent, gate, required=False, policy_version='v1',
                                   revision_hash=self.store.materialize().intent(intent).revision_hash)
        self.selected = self.review = self.receipt = None

    def queue(self):
        return decision_queue(self.root, 'atlas')

    def view(self):
        if self.selected is None:
            return self.queue()
        if self.receipt:
            return dict(title='Rejected · temporary journal', show_details=True,
                        rows=[dict(id='return', label='Return to queue', detail=self.receipt)])
        gate = self.selected
        row = next(r for r in self.queue()['rows'] if r['id'] == gate)
        if self.review:
            return dict(title='Review rejection', show_details=True, rows=[
                dict(id='cancel', label='Cancel', detail='Return without recording'),
                dict(id='confirm', label='Confirm rejection', detail=(
                    f'Atlas · {row["label"]} · Revision 1 · No validation references. '
                    'Record a rejection in the temporary journal. No work will run.'))])
        return dict(title='Inspect decision', show_details=True, rows=[
            dict(row, id='return'), dict(id='review', label='Review rejection', detail='Temporary data only')])

    def open(self, key):
        if self.selected is None:
            if key not in self.gates:
                raise ValueError('unknown gate')
            self.selected = key
        elif key in ('return', 'cancel'):
            return self.back()
        elif key == 'review' and not self.review and not self.receipt:
            state = self.store.materialize()
            self.review = state.cursor, state.gates[self.selected].record_id
        elif key == 'confirm' and self.review:
            gate = self.selected
            intent = self.gates[gate]
            binding, self.review = self.review, None

            def validate(state):
                if (state.cursor, state.gates[gate].record_id) != binding or state.intent(intent).revision != 1:
                    raise ValueError('review expired')

            validate(self.store.materialize())
            status = gate_status(self.store, intent, gate)
            if status.status != 'pending':
                raise ValueError('review expired')
            receipt = decide_gate(self.store, intent, gate, 'rejected', revision_hash=status.revision_hash,
                                  policy_version='v1', evidence_refs=[], idempotency_key='demo-' + gate,
                                  precondition=validate)
            current = gate_status(self.store, intent, gate)
            if current.status != 'rejected' or current.decision_ref != receipt['decision_ref']:
                raise ValueError('unknown outcome')
            self.receipt = current.decision_ref
        else:
            raise ValueError('unexpected action')
        return self.view()

    def back(self):
        if self.selected is None:
            return None
        previous = self.selected
        self.selected = self.review = self.receipt = None
        return dict(self.queue(), focus=previous)


def _controller(section, mode, *args, notification_preferences=None, **kwargs):
    module = import_module(f'.native_{section}', __package__)
    controller = getattr(module, mode + '_controller')(*args, **kwargs)
    if section == 'sessions' and mode == 'local':
        return SessionMonitor(controller)
    return ProjectWorkspace(controller, preferences=notification_preferences) if section == 'projects' else controller


class SessionMonitor:
    """Refresh a selected local history without following another active session."""

    def __init__(self, controller):
        self.controller = controller
        self.watched = self.previous = None

    def _page(self, page):
        if not page or not self.controller.session or not page['rows']:
            self.watched = None
            return page
        if self.controller.child is not None:
            return page
        watching = self.watched == self.controller.session
        toggle = dict(id='watch-session', label='Stop watching' if watching else 'Watch session',
                      detail='Check this session every two seconds while its history is open in Qt')
        rows = list(page['rows'])
        rows.insert(1, toggle)
        self.previous = dict(page, rows=rows, watching=watching)
        return self.previous

    def view(self):
        return self._page(self.controller.view())

    def open(self, key):
        if key == 'watch-session':
            self.watched = None if self.watched else self.controller.session
            return dict(self.view(), focus=key)
        return self._page(self.controller.open(key))

    def back(self):
        return self._page(self.controller.back())

    def tick(self):
        if not self.watched or self.watched != self.controller.session or self.controller.child is not None:
            return None
        previous = self.previous
        page = self.view()
        return None if previous == page else page


class ProjectWorkspace:
    """Keep one session inbox per active board; never carry read state across projects."""

    def __init__(self, board, *, preferences=None):
        self.board = board
        self.preferences = preferences
        self.watching = False
        self.last_inbox = None
        self.last_stamp = None
        self.inbox = None
        self.capacity = None
        self.reading = False
        self.from_notice = False

    def _inbox_page(self, page):
        if self.preferences is not None:
            page = dict(page, title=page['title'] + ' · Private preferences enabled')
        if not self.board._demo and any(r['id'] == 'filter' for r in page['rows']):
            toggle = dict(id='watch-inbox', label='Stop watching' if self.watching else 'Watch notifications',
                          detail='Check the project journal every two seconds while this list is open in Qt')
            rows = list(page['rows'])
            rows.insert(2, toggle)
            page = dict(page, rows=rows, watching=self.watching, show_details=True)
            self.last_inbox = page
        if self.inbox.task and any(r['id'] == self.inbox.task for r in self.board.view()['rows']):
            return dict(page, show_details=True, rows=[*page['rows'], dict(
                id='open-notified-task', label='Open task', detail='Inspect the current card on this board')])
        return dict(page, show_details=True)

    def _stamp(self):
        registration = self.inbox.registration
        path = OutcomeStore(registration.root, state_dir=registration.state_dir).journal
        try:
            info = path.lstat()
        except FileNotFoundError:
            return ('absent',)
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    def tick(self):
        if not self.reading or not self.watching or self.board._demo:
            return None
        stamp = self._stamp()
        if stamp == self.last_stamp:
            return None
        previous = self.last_inbox
        page = self._inbox_page(self.inbox.view())
        self.last_stamp = stamp
        if page == previous:
            return None
        return page

    def _decorate(self, page):
        if page is not None and page.get('layout') == 'board':
            self.from_notice = False
            entry = dict(id='/notifications', label='Project notifications', group='View',
                         detail='Read marks and categories saved privately' if self.preferences else
                                'Inspect recent project events · read marks last for this session')
            capacity = dict(id='/capacity', label='Iteration capacity', group='View',
                            detail='Compare estimated work with planned limits by iteration')
            return dict(page, rows=[*page['rows'], entry, capacity])
        return page

    def view(self):
        if self.capacity:
            return self.capacity.view()
        return self._inbox_page(self.inbox.view()) if self.reading else self._decorate(self.board.view())

    def open(self, key):
        if self.capacity:
            return self.capacity.open(key) or self.back()
        if self.reading:
            if key == 'watch-inbox' and not self.board._demo:
                self.watching = not self.watching
                self.last_stamp = None
                return dict(self.view(), focus=key)
            if key == 'open-notified-task':
                task = self.inbox.task
                self.inbox.view()
                if not task or self.inbox.task != task:
                    return self.view()
                page = self.board.open(task)
                self.from_notice, self.reading = True, False
                return page
            return self._inbox_page(self.inbox.open(key))
        if key == '/capacity' and self.board.view().get('layout') == 'board':
            from .native_capacity import Capacity
            self.capacity = Capacity(self.board)
            return self.view()
        if key == '/notifications' and self.board.view().get('layout') == 'board':
            from .native_notifications import controller
            if self.inbox is None:
                self.inbox = controller(self.board._root, self.board._project, preferences=self.preferences)
            self.reading = True
            return self.view()
        return self._decorate(self.board.open(key))

    def submit(self, value):
        if self.capacity:
            return self.capacity.submit(value)
        if self.reading:
            raise ValueError('read-only inbox')
        from .native_projects_taxonomy import InvalidEntry
        try:
            return self._decorate(self.board.submit(value))
        except InvalidEntry as exc:
            return dict(self.board.view(), title=str(exc))

    def back(self):
        if self.capacity:
            page = self.capacity.back()
            if page is not None:
                return page
            self.capacity = None
            return dict(self.view(), focus='/capacity')
        if self.reading:
            page = self.inbox.back()
            if page is not None:
                return self._inbox_page(page)
            self.reading = False
            self.watching = False
            return dict(self.view(), focus='/notifications')
        page = self.board.back()
        if self.from_notice and page and page.get('layout') == 'board':
            self.from_notice, self.reading = False, True
            return dict(self.view(), focus='open-notified-task')
        return self._decorate(page)


def demo_workspace(stack, *, preferences=None, process_worker=False):
    from .native_review_workspace import ReviewWorkspace
    if os.environ.get('OZAGIA_STATE_DIR'):
        raise ValueError('demo requires isolated state directories')
    factories = {name: partial(_controller, name, 'demo', stack) for name in VIEWS if name != 'registry'}
    factories['decisions'] = partial(Rehearsal, stack)
    factories['changes'] = partial(ReviewWorkspace, stack)
    if process_worker:
        from .native_session_process import ProcessSessions
        factories['sessions'] = partial(ProcessSessions, stack)
    if preferences is not None:
        if not preferences.is_absolute():
            raise ValueError('preferences require an absolute private directory')
        board = _controller('projects', 'demo', stack, preferences=preferences)
        factories['projects'] = lambda: board
    scope = 'Demo · Board views persist' if preferences is not None else 'Demo'
    return Workspace({}, scope, factories=factories, demo=True)


class Registry:
    """Pin the active registration. Never retarget a session, socket or selection."""

    def __init__(self, root, project):
        self.root = root
        self.active = _registration(root, project) if project else None
        self.offered = {}

    def guard(self):
        if not self.active or self.active != _registration(self.root, self.active.project_id):
            raise ValueError('registration changed')

    def choose(self, key):
        registration = _registration(self.root, key)
        if self.offered.get(key) != registration:
            raise ValueError('registration changed')
        self.active = registration
        return self.scope()

    def scope(self):
        return 'Local · ' + (self.active.project_id if self.active else 'Choose project')

    def choices(self):
        projects = active_registrations(self.root)
        self.offered = {p.project_id: p for p in projects}
        return dict(title='Active projects', rows=[dict(id=p.project_id, label=f'{p.name} · {p.project_id}',
                     detail='Open project') for p in projects])


class SelectedCode:
    """Refresh an explicit selection as a unit. Never merge old and new graph handles."""

    def __init__(self, factory, *, worker=None):
        from .native_timeline_worker import TimelineWorker
        self.factory = factory
        self.controller = factory()
        self.cwd = Path.cwd()
        self.directory = os.stat('.')
        self.worker = worker or TimelineWorker()
        if self.worker.feed:
            self.worker.feed.prepare(self.controller)
        self.worker.attach(self)
        self.manual = False
        # Standalone callers historically receive small manual reads inline.
        self.manual_wait = 0.05 if worker is None else 0
        self.notice = ''

    def _page(self, page):
        if self.worker.feed:
            rows = []
            for row in page['rows']:
                target = self.controller.actions[row['id']][0]
                if target and target.page in ('refresh-activity', 'toggle-watch'):
                    row = dict(row, detail='Receive local Studio snapshots while open · source stays pinned. '
                               'In the terminal, press r.')
                rows.append(row)
            page = dict(page, rows=rows)
        if self.manual:
            return dict(page, watching=True, title='Refreshing · ' + page['title'])
        if not self.controller.history and 'input' not in page:
            detail = ('Reopen selected paths and reset timeline, navigation and saved views.' if self.worker.feed else
                      'Reopen selected paths, baseline and recording. Reset navigation and saved views.')
            return dict(page, rows=[*page['rows'], dict(id='reload-selection', label='Reload selected files',
                        detail=self.notice + detail)])
        return page

    def view(self):
        return self._page(self.controller.view())

    def open(self, key):
        if key != 'reload-selection' and key not in self.controller.actions:
            raise ValueError('expired selection')
        self.worker.invalidate()
        self.manual = False
        if key != 'reload-selection':
            target, _, index = self.controller.actions[key]
            if target and target.page == 'refresh-activity':
                from dataclasses import replace
                self.controller.history.append((self.controller.request, index))
                self.controller._show(replace(target, page='activity'))
                self.manual = True
                return self._refresh(self.manual_wait) or self.view()
            return self._page(self.controller.open(key))
        if Path.cwd() != self.cwd or key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('selection scope changed')
        old = self.controller.snapshots['selected'].files
        fresh = self.factory()
        if self.worker.feed:
            self.worker.feed.prepare(fresh)
        new = fresh.snapshots['selected'].files
        changed = sum(old.get(name) != new.get(name) for name in old.keys() | new.keys())
        self.notice = f'Reloaded · Selected files changed: {changed}. '
        self.controller = fresh
        return dict(self.view(), focus=key)

    def submit(self, value):
        return self._page(self.controller.submit(value))

    def tick(self):
        if self.controller.request.page != 'activity' or not (self.manual or self.controller.watching):
            return None
        return self._refresh()

    def _refresh(self, wait=0):
        if not os.path.samestat(self.directory, os.stat('.')):
            self.worker.invalidate()
            self.manual = False
            self.controller.activity_refused = True
            source = 'local feed' if self.worker.feed else 'recording'
            self.controller.activity_notice = f'Refresh refused: invalid or unavailable {source} · cached'
            return self._page(self.controller._show(self.controller.request))
        page = self.worker.poll(self.controller, manual=self.manual, timeout=wait)
        if page is not None:
            self.manual = False
            return self._page(page)

    def back(self):
        self.worker.invalidate()
        self.manual = False
        page = self.controller.back()
        return self._page(page) if page is not None else None


def local_workspace(stack, args):
    factories = {}
    registry = None
    if getattr(args, 'ollama', False):
        from .native_ollama import Inventory
        factories['inference'] = Inventory
    if args.root:
        registry = Registry(args.root, args.project)
        preferences = getattr(args, 'notification_preferences', None)
        if preferences is not None:
            from .native_notifications_preferences import Preferences
            Preferences(preferences, args.root.resolve(), registry.active).load()
        factories['decisions'] = lambda: Inspection(partial(decision_queue, args.root, registry.active.project_id))
        factories['settings'] = lambda: _controller('settings', 'local', registry.active.root,
                                                    registry.root, registry.active.project_id)
        factories['projects'] = lambda: _controller(
            'projects', 'local', args.root, registry.active.project_id, group_by=args.group_by or 'state',
            query=args.query or '', blocked=True if args.blocked else None,
            notification_preferences=preferences)
        if args.agent_service:
            factories['sessions'] = partial(_controller, 'sessions', 'local', args.root, args.project,
                                           args.agent_service, query=args.query or '', session=args.session)
            factories['inference'] = partial(_controller, 'inference', 'local', args.root, args.project,
                                            args.agent_service)
        elif not args.pack and not args.source:
            factories['registry'] = lambda: Inspection(registry.choices)
    if args.pack:
        factories['changes'] = partial(_controller, 'changes', 'local', stack, args.pack,
                                       at=args.at, base=args.base, offset=args.offset)
    if args.source:
        from .native_timeline_worker import TimelineWorker
        feed = None
        if getattr(args, 'worker_feed', None):
            from .native_feed import Feed
            feed = Feed(args.worker_feed, args.feed_project)
            if args.recording or (registry and registry.active.project_id != feed.project):
                raise ValueError('conflicting timeline selection')
        worker = TimelineWorker(args.recording, feed=feed)
        stack.callback(worker.close)
        factories['code'] = partial(SelectedCode, partial(_controller, 'code', 'local', tuple(args.source), symbol=args.symbol,
                                    direction=args.direction or 'impact', baseline=args.baseline,
                                    recording=args.recording), worker=worker)
    return Workspace({}, registry.scope() if registry else 'Local snapshot', factories=factories,
                     guard=registry.guard if registry else None, switch=registry.choose if registry else None)


def run_native(ws, *, keys=None):
    """Check each application frame before exposing it to the SDK widget adapter."""
    from .native_host import _Host, _run
    directory = _Host().directory

    def admitted(callback):
        def transition(*args):
            view = callback(*args)
            return ws.frame.admit(directory, view)
        return transition

    def refresh():
        view = ws.tick()
        return ws.frame.admit(directory, view) if view is not None else None

    return _run(ws.frame.admit(directory, ws.current), on_open=admitted(ws.open), on_tick=refresh,
                fast_timeline=lambda: ws.section == 'code',
                on_back=admitted(ws.back), on_search=admitted(ws.search), on_submit=admitted(ws.submit), keys=keys)


def run_terminal(ws, *, read=input, write=print):
    """Accessible linear inspection using the same local transitions; no terminal escape sequences."""
    def text(value):
        return ''.join(ch if ch == '\n' or not unicodedata.category(ch).startswith('C') else '�'
                       for ch in value)

    while True:
        view = ws.current
        frame = ws.frame
        write('\n' + text(view['title']).replace('\n', ' '))
        if 'search' in view:
            write('Filter: ' + text(view['search']))
        for i, row in enumerate(view['rows'], start=1):
            active = '>' if view.get('focus') == row['id'] else ' '
            group = f"[{text(row['group'])}] " if row.get('group') else ''
            label = text(row['label']).replace('\n', ' ')
            write(f"{active}{i}. {group}{label}")
            if row['detail']:
                write('    ' + text(row['detail']).replace('\n', '\n    '))
        try:
            if 'input' in view:
                write(text(view['input']['label']) + ' · prefix your entry with >')
            if view.get('watching'):
                write('Terminal monitoring is manual · r checks for updates')
            raw = read('Number, /filter, b back, q quit: ')
            command = raw.strip()
        except (EOFError, KeyboardInterrupt):
            return
        if command == 'q':
            return
        if view.get('watching') and command == 'r':
            ws.tick()
            continue
        if 'input' in view and raw.startswith('>') and len(raw) <= 1025:
            event = frame.interaction('draft', raw[1:])
        elif command == 'b':
            event = frame.interaction('back', True)
        elif command.startswith('/') and 'search' in view and len(command) <= 1025:
            event = frame.interaction('filter', command[1:])
        elif command.isascii() and command.isdecimal() and len(command) <= 6 and 1 <= int(command) <= len(view['rows']):
            event = frame.interaction('selection', view['rows'][int(command)-1]['id'])
        else:
            write('Choose a displayed item or go back.')
            continue
        ws.interact(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='independent disposable examples')
    parser.add_argument('--process-worker', action='store_true', help='use a restartable child worker in demo Sessions')
    parser.add_argument('--runtime-manifest', type=Path, help='verify installed Qt runtime before startup')
    parser.add_argument('--runtime-sha256', help='independently trusted runtime manifest SHA-256')
    parser.add_argument('--runtime-public-key', type=Path, help='trusted Ed25519 runtime public key')
    parser.add_argument('--runtime-signature', type=Path, help='detached signed runtime manifest signature')
    parser.add_argument('--runtime-state', type=Path, help='private runtime version state updated on successful verification')
    parser.add_argument('--view-preferences', type=Path, metavar='DIR',
                        help='persist demo Projects view names, filters and grouping in an existing absolute private directory (0700)')
    parser.add_argument('--root', type=Path, help='trusted local operator registry')
    parser.add_argument('--notification-preferences', type=Path, metavar='DIR',
                        help='save local notification settings and read marks in a private absolute directory (0700)')
    parser.add_argument('--pack', type=Path, help='trusted local .ozma file with full read access')
    parser.add_argument('--source', type=Path, nargs='+', help='selected relative UTF-8 source files')
    parser.add_argument('--symbol', help='exact path::symbol to focus')
    parser.add_argument('--baseline', type=Path, help='relative comparison directory for selected source paths')
    timeline = parser.add_mutually_exclusive_group()
    timeline.add_argument('--recording', type=Path, help='trusted scoped Studio recording for selected files')
    timeline.add_argument('--worker-feed', type=Path, help='trusted absolute private Linux Studio Unix socket')
    parser.add_argument('--feed-project', help='expected project ID for --worker-feed')
    parser.add_argument('--direction', choices=['impact', 'dependencies', 'callers', 'callees'])
    parser.add_argument('--at', help='pin Pack generation, default current head')
    parser.add_argument('--base', help='compare against this Pack generation')
    parser.add_argument('--offset', type=int, default=0, help='first Pack resource or change')
    parser.add_argument('--project', help='active project in the registry')
    parser.add_argument('--group-by', choices=['state', 'assignee', 'priority', 'kind', 'blocked',
                                              'milestone', 'due_date', 'timeline', 'iteration'])
    parser.add_argument('--query', help='filter the project backlog and session list')
    parser.add_argument('--agent-service', type=Path, help='trusted local operator service socket')
    parser.add_argument('--ollama', action='store_true', help='inspect installed and loaded models at 127.0.0.1:11434')
    parser.add_argument('--session', help='inspect a particular session on the trusted service')
    parser.add_argument('--blocked', action='store_true', help='show only blocked work')
    parser.add_argument('--section', choices=VIEWS)
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--json', action='store_true', help='print the initial inspection snapshot and exit')
    output.add_argument('--intent', action='store_true', help='print authored SDK records only and exit')
    output.add_argument('--terminal', action='store_true', help='interactive linear text presentation')
    args = parser.parse_args(argv)
    if args.process_worker and not args.demo:
        parser.error('--process-worker requires --demo')
    if args.worker_feed is not None or args.feed_project is not None:
        if not args.source or not args.worker_feed or not args.feed_project:
            parser.error('--worker-feed requires --source and --feed-project together')
    if args.notification_preferences is not None:
        directory = args.notification_preferences
        if not args.root or not args.project or not directory.is_absolute() or '..' in directory.parts:
            parser.error('--notification-preferences requires --root, --project and an absolute directory')
    if args.view_preferences is not None and not args.demo:
        parser.error('--view-preferences requires --demo')
    if args.ollama and (args.root or args.source or args.pack or args.agent_service):
        parser.error('--ollama is a standalone operator inspection')
    if args.demo == bool(args.root or args.source or args.pack or args.ollama):
        parser.error('choose --demo or one or more local data sources')
    if args.demo and os.environ.get('OZAGIA_STATE_DIR'):
        parser.error('unset OZAGIA_STATE_DIR for the disposable demo')
    if args.offset < 0 or not args.pack and (args.at or args.base or args.offset):
        parser.error('Pack options require --pack and a nonnegative offset')
    if args.session and not args.agent_service:
        parser.error('--session requires --agent-service')
    if (args.project or args.group_by or args.query or args.blocked or args.agent_service) and not args.root:
        parser.error('project options require --root')
    if args.root and not args.project and (args.agent_service or args.source or args.pack):
        parser.error('combined sources require an explicit --project')
    if args.symbol and not args.source or args.direction and not args.symbol:
        parser.error('direction requires a symbol, and symbol requires --source')
    if (args.baseline or args.recording) and not args.source:
        parser.error('baseline and recording require --source')
    with ExitStack() as stack:
        report = None
        trust = dict(public_key=args.runtime_public_key, signature=args.runtime_signature, state=args.runtime_state)
        if args.runtime_manifest is not None or args.runtime_sha256 is not None or any(trust.values()):
            if not args.runtime_manifest or not (args.runtime_sha256 or all(trust.values())):
                parser.error('supply --runtime-manifest with a digest or public key, signature and state')
            from .native_runtime_status import preflight
            import subprocess
            try:
                report = preflight(args.runtime_manifest, args.runtime_sha256, **trust)
            except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
                parser.error('native runtime verification failed; check the installation and trusted manifest digest')
        try:
            ws = (demo_workspace(stack, preferences=args.view_preferences, process_worker=args.process_worker)
                  if args.demo else local_workspace(stack, args))
        except (ValueError, OSError):
            if args.notification_preferences is not None:
                parser.error('check registration and use a private notification directory outside project roots and state')
            if args.view_preferences is not None:
                parser.error('cannot load demo board views; check the absolute private directory and saved data')
            parser.error('cannot open local workspace')
        if report and 'settings' in ws.factories:
            factory = ws.factories['settings']

            def verified_settings():
                controller = factory()
                controller.runtime_report = report
                return controller

            ws.factories['settings'] = verified_settings
        section = args.section
        if args.root and not args.project:
            section = 'registry'
        elif not section and args.session:
            section = 'sessions'
        elif not section and len(ws.sources) == 1:
            section = ws.sources[0]
        if section:
            if section not in ws.sources:
                parser.error('section unavailable for this source')
            ws.browse(section)
        if args.intent:
            print(json.dumps(dict(application=ws.frame.application, intent=ws.frame.intent)))
            return
        if args.json:
            print(json.dumps(ws.current, ensure_ascii=False))
            return
        if args.terminal:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                parser.error('terminal input and output must be interactive')
            return run_terminal(ws)
        try:
            run_native(ws)
        except (ImportError, ValueError, RuntimeError, OSError) as error:
            parser.error(str(error))


if __name__ == '__main__':
    main()
