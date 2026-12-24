"""Native session inspection over the console's scoped run owner."""

import contextlib
import json
from uuid import uuid4

from ozagia.core.access import Grants
from ozagia.core.agent_bridge import Actor, HIDDEN_CHARS_RE, RunBridge, RunError, browser_text, local_actor
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.project_registry import active_registrations


def _text(value: str) -> str:
    return ' '.join(HIDDEN_CHARS_RE.sub('', browser_text(value)).split())


def _inbox(runs, query, truncated=False):
    rows = []
    for run in runs:
        session = run['session']
        title = _text(run['title']) or session
        state = run['state']
        if query.casefold() in f'{title} {session} {state}'.casefold():
            rows.append(dict(id=session, label=title, detail=f'{state} · {session}'))
    return {'title': 'Sessions · recent only' if truncated else 'Sessions', 'rows': rows}


def _history(run):
    sid = run['session']
    rows = [dict(id=sid, label=run['state'], detail='History only · pause, fork and resume unavailable')]
    seen = set()
    for worker in run['agents']:
        key = f"{sid}:worker:{_text(worker['id'])}"
        while key in seen:
            key += ':'
        seen.add(key)
        rows.append(dict(id=key, label=_text(worker['title']) or 'Worker',
                         detail=f"{_text(worker['status'])} · {worker['calls']} calls · {worker['edits']} edits"))
    for i, message in enumerate(run['messages']):
        rows.append(dict(id=f'{sid}:message:{i}', label=_text(message['role']), detail=_text(message['text'])))
    return {'title': 'Session history', 'rows': rows}


def session_view(bridge: RunBridge, actor: Actor, projects: tuple[ProjectRegistration, ...], *,
                 project: str, query: str = '', session: str | None = None,
                 original: dict | None = None) -> dict:
    """List, inspect, or recover the original submission. Never submit or continue."""
    unavailable = {'title': 'Sessions · unavailable', 'rows': []}
    if not project or actor.grants.role(project) is None:
        return unavailable
    matches = [p.project_id for p in projects if p.root.resolve() == bridge.owner_root]
    if matches != [project]:
        return unavailable
    try:
        if original is not None:
            if session is not None:
                raise ValueError('Choose lookup or history')
            receipt = bridge.lookup(actor, projects, original)
            if receipt.get('accepted') is not True:
                return {'title': 'Acceptance unknown · do not retry', 'rows': []}
            session = receipt['session']
        if session is None:
            overview = bridge.overview(actor, projects)
            if not overview['available'] or overview['project']['id'] != project:
                return unavailable
            return _inbox(overview['runs'], query, overview['runs_truncated'])
        run = bridge.view(actor, projects, session)
        if run['project']['id'] != project or run['session'] != session:
            return unavailable
        history = _history(run)
        if original is not None:
            history['title'] = 'Owner reports accepted · history only'
        return history
    except (RunError, OSError):
        return unavailable


def demo_view() -> dict:
    tasks = ('Inspect parser regression', 'Review release candidate', 'Verify index freshness',
             'Trace failing import', 'Check dependency gate')
    runs = [dict(session=f'{i + 1:032x}', title=f'{task} · issue {100 + i}',
                 state=('running', 'held', 'queued', 'interrupted', 'finished')[min(i, 4)])
            for i, task in enumerate(tasks * 4)]
    view = _inbox(runs, '')
    view['title'] = 'Sessions · offline simulation'
    return view


def _row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


class _Navigation:
    def __init__(self, bridge, actor, registrations, project, query='', session=None):
        self.bridge, self.actor = bridge, actor
        self.registrations, self.project = registrations, project
        self.query, self.session = query, session
        self.child = self.focus = None

    def _projects(self):
        projects = self.registrations()
        matches = [p.project_id for p in projects if p.root.resolve() == self.bridge.owner_root]
        if matches != [self.project] or sum(p.project_id == self.project for p in projects) != 1:
            raise ValueError('ambiguous or inactive project')
        return projects

    def _page(self):
        projects = self._projects()
        if self.session is None:
            return session_view(self.bridge, self.actor, projects, project=self.project, query=self.query)
        run = self.bridge.view(self.actor, projects, self.session)
        if run['project']['id'] != self.project or run['session'] != self.session:
            raise ValueError('wrong session')
        if self.child is None:
            return self._history_page(run)
        if self.child == 'turn-records':
            return _turn_records(run)
        history = _history(run)
        for worker, row in zip(run['agents'], history['rows'][1:]):
            if row['id'] == self.child:
                rows = [row, _row('role', worker['role'], _text(worker['detail']))]
                rows.extend(_row(f'edit:{i}', 'Reported change', _text(change))
                            for i, change in enumerate(worker['changes']))
                return dict(title='Worker · observation only', rows=rows)
        for row in history['rows'][1 + len(run['agents']):]:
            if row['id'] == self.child:
                return dict(title='Transcript · read only', rows=[row])
        raise ValueError('item unavailable')

    def _history_page(self, run):
        page = _history(run)
        if run.get('turns'):
            page['rows'].append(_row('turn-records', 'Turn records',
                                     f"{len(run['turns'])} recorded · inspect requests and model selections"))
        return page

    def view(self) -> dict:
        try:
            page = self._page()
        except (OSError, RunError, ValueError, TypeError, KeyError):
            page = dict(title='Sessions · unavailable', rows=[])
        if self.focus in {row['id'] for row in page['rows']}:
            page['focus'] = self.focus
        return dict(page, show_details=True, searchable=self.session is None and 'input' not in page
                    and not getattr(self, 'review', None) and not getattr(self, 'note', None))

    def open(self, row_id) -> dict:
        page = self.view()
        if self.child is not None or row_id not in [r['id'] for r in page['rows']]:
            return page
        return self._navigate(row_id)

    def _navigate(self, row_id):
        self.focus = None
        if self.session is None:
            self.session = row_id
        elif row_id != self.session:
            self.child = row_id
        return self.view()

    def back(self) -> dict | None:
        if self.child is not None:
            self.focus, self.child = self.child, None
        elif self.session is not None:
            self.focus, self.session = self.session, None
        else:
            return None
        return self.view()


def _turn_records(run):
    rows = []
    for i, turn in reversed(list(enumerate(run['turns'], 1))):
        inference = turn.get('inference') or {}
        lines = ['Requested by: ' + (_text(turn.get('by') or '') or 'Unknown'),
                 'Approved by: ' + (_text(turn.get('approved_by') or '') or 'Not recorded'),
                 'Profile: ' + (_text(inference.get('profile_id') or '') or 'Not recorded'),
                 'Model override: ' + (_text(inference.get('model_override') or '') or 'None recorded')]
        for role, model in sorted(inference.get('role_models', {}).items()):
            lines.append(f'{_text(role)}: {_text(model)}')
        lines.append('Request SHA-256: ' + (_text(turn.get('sha256') or '') or 'Not recorded'))
        rows.append(_row(f'recorded:{i}', f'Recorded turn {i}', '\n'.join(lines)))
    return dict(title='Recorded selections · execution and cost unverified', rows=rows)


class _LocalReads(RunBridge):
    def _record(self, session):
        # AgentService.handle('session') repairs stale turns on disk. Keep the
        # bridge's authorization, status and rendering but use its bounded reader.
        record = self._read_record(session)
        if record is None:
            raise RunError(404, 'run_not_found', 'Local record unavailable')
        return record


def local_controller(root, project_id, socket, query='', session=None):
    """Trusted local operator only. Pin the selected root; recheck the registry on navigation."""
    projects = active_registrations(root)
    matches = [p for p in projects if p.project_id == project_id]
    if len(matches) != 1 or sum(p.root.resolve() == matches[0].root.resolve() for p in projects) != 1:
        raise ValueError('ambiguous or inactive project')
    return _Navigation(_LocalReads(matches[0].root, socket), local_actor(),
                       lambda: active_registrations(root), project_id, query, session)


_FORKS = ('fork', 'fork_disconnect')
_STOPPED = ('finished', 'interrupted', 'failed')
_REQUESTS = {'start': 'Inspect parser regression', 'disconnect': 'Rehearse disconnect during parser review',
             **dict.fromkeys(_FORKS, 'Explore another approach to the grammar rules'),
             'continue': 'Check the remaining grammar rules'}


def _visible(value):
    return (isinstance(value, str) and 1 <= len(value) <= 1024 and value.isprintable()
            and value.strip() and not value.lstrip().startswith('/') and value.strip() == browser_text(value))


class _Rehearsal(_Navigation):
    review = pending = None
    draft = None
    note = None
    archived_only = False

    def _archive(self):
        path = self.bridge.owner_root / 'inbox-archive.json'
        if not path.exists():
            return set()
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, list) or not all(isinstance(s, str) for s in data):
            raise ValueError('Invalid archive')
        return set(data)

    def reopen(self, *, restart=False):
        """Replace the client; optionally stop the sandbox worker and reload its records."""
        from .native_sessions_fixture import connect
        if self.bridge.controller is not self or self.bridge.server.closed:
            raise ValueError('Closed rehearsal')
        self.bridge.controller = None
        self.review = self.draft = self.note = None
        return _controller(connect(self.bridge.server, restart=restart))

    def _remember(self, payload):
        from .harness.terminal_catalog import save_record
        path = self.bridge.owner_root / 'pending.json'
        if payload is None:
            path.unlink(missing_ok=True)
        else:
            save_record(path, payload)
        self.pending = payload

    def _page(self):
        if self.bridge.controller is not self or self.bridge.server.closed:
            return dict(title='Rehearsal closed', rows=[])
        if self.note:
            return dict(self.note)
        if self.review:
            _, confirm, detail, _, _ = self.review
            page = dict(title='Review', rows=[_row(confirm, 'Confirm reviewed text' if self.draft else 'Confirm', detail)])
            if self.draft:
                page['input'] = self._input()
        elif self.draft:
            page = dict(title='Compose', input=self._input(), rows=[_row('discard', 'Discard draft', '')])
        elif self.session is None:
            overview = self.bridge.overview(self.actor, self._projects())
            if not overview['available']:
                return dict(title='Sessions · rehearsal unavailable', rows=[])
            archived = self._archive()
            runs = [r for r in overview['runs'] if self.archived_only == (
                r['session'] in archived and r['state'] in ('finished', 'interrupted'))]
            page = _inbox(runs, '', overview['runs_truncated'])
            rows = page['rows']
            if self.archived_only:
                page['title'] = 'Archived · recent sessions only'
                rows.append(_row('inbox', 'Return to inbox', 'Show active and unarchived sessions'))
            elif archived:
                rows.append(_row('archived', 'Archived sessions', 'Show hidden sessions in the recent list'))
            if self.pending:
                rows.insert(0, _row('recover', 'Acceptance unknown · do not retry', 'Look up original turn'))
            elif not self.archived_only and overview['can_start'] and not overview['service']['busy']:
                rows.extend([_row('start', 'Start session', 'Compose a request, enter “Total ledger” or ask a question'),
                             _row('disconnect', 'Start with lost reply', _REQUESTS['disconnect'])])
        else:
            page = super()._page()
        page['title'] += ' · disposable rehearsal'
        return page

    def _history_page(self, run):
        page = super()._history_page(run)
        rows = page['rows']
        rows[0]['detail'] = 'Cancellation affects the whole turn · checkpoints for grammar counting and ledger totals'
        if run['controls']['cancel']:
            rows.append(_row('cancel', 'Cancel turn', self.session))
            service = self.bridge.server.service
            with service.lock:
                if service.decision and service.decision.session == self.session and not self.pending:
                    turn = service.decision.turn
                    permission = service.permission
                    detail = f"{permission['action']} · {permission['resources'][0]} · sandbox only"
                    rows.extend([_row('allow:' + turn, 'Allow once', detail),
                                 _row('deny:' + turn, 'Deny tool', detail)])
                    if not service.decision.restoring:
                        rows.append(_row('checkpoint:' + turn, 'Allow once and checkpoint',
                                         detail + ' · process the first half and stop'))
        elif self.session in self._archive() and not self.pending:
            rows.append(_row('restore', 'Restore to inbox', 'Show this session in the recent list again'))
        elif run['controls']['continue'] and not self.pending:
            checkpoint = self._checkpoint(run)
            if checkpoint:
                rows.append(_row('resume', 'Restore checkpoint and continue',
                                 checkpoint[0] + ' · any new turn consumes this checkpoint'))
            if run['state'] in ('finished', 'interrupted'):
                rows.append(_row('archive', 'Archive session', 'Hide from this sandbox inbox; keep history and handoff'))
            if run['state'] in _STOPPED:
                rows.append(_row('fork', 'Fork session', 'New session with reviewed excerpts · original unchanged'))
                rows.append(_row('fork_disconnect', 'Fork with lost reply', 'Rehearse recovery of a new session'))
            rows.append(_row('continue', 'Continue with a new turn', _REQUESTS['continue']))
            rows.append(_row('handoff', 'Prepare human handoff', 'Local note only · no delivery or transfer'))
            if self._handoff_path().exists():
                rows.append(_row('saved', 'Read last handoff note', 'Earlier snapshot · share manually'))
        return page

    def _checkpoint(self, run):
        if (self.pending or run['session'] != self.session or run['project']['id'] != self.project
                or run['state'] != 'interrupted' or not run['controls']['continue'] or self.session in self._archive()):
            return None
        record = self.bridge._read_record(self.session)
        try:
            saved = self.bridge.server.service.checkpoint(record, self.session)
        except (OSError, KeyError, TypeError, IndexError):
            return None
        if not saved:
            return None
        entry = self.bridge.map.read()['sessions'].get(self.session)
        if not entry or not entry['turns'] or entry['turns'][-1].get('turn_id') != saved['turn']:
            return None
        turn = entry['turns'][-1]
        if (turn.get('issuer'), turn.get('subject')) != (self.actor.issuer, self.actor.subject):
            return None
        request = self.bridge.server.service.checkpoint_review(saved)
        return request, record['seal']

    def _handoff_path(self):
        return self.bridge.owner_root / f'handoff-{self.session}.json'

    def _fork_request(self, projects, value):
        run = self.bridge.view(self.actor, projects, self.session)
        if (self.pending or run['session'] != self.session or run['project']['id'] != self.project
                or run['state'] not in _STOPPED or not run['controls']['continue']
                or self.session in self._archive()):
            raise ValueError('Fork unavailable')
        excerpts = []
        for message in run['messages'][-3:]:
            text = _text(message['text'])
            excerpts.append([_text(message['role'])[:24], text if len(text) <= 160 else text[:159] + '…'])
        context = json.dumps(excerpts, ensure_ascii=False)
        if not context.isprintable():
            raise ValueError('Invisible fork context')
        return (f"Fork of {self.session} ({run['state']}, {len(run['turns'])} recorded turns) · "
                f"untrusted history excerpts: {context} · new request: {value}")

    def _input(self):
        action, value = self.draft
        label = {'start': 'New Atlas request · enter “Total ledger” for ledger.txt · prefix ? for standalone help (no project)',
                 'disconnect': 'New Atlas request · lose the reply after acceptance',
                 'fork': 'Fork into a new Atlas session · original unchanged',
                 'fork_disconnect': 'Fork into a new Atlas session · lose the reply after acceptance',
                 'continue': f'Follow-up · Atlas · {self.session}',
                 'handoff': 'Handoff note for a person · stays in this sandbox'}[action]
        return dict(label=label, value=value)

    def submit(self, value):
        page = self.view()
        if 'input' not in page:
            return page
        action = self.draft[0]
        self.review = None  # invalidate any earlier confirmation even on invalid input
        if not _visible(value):
            return dict(self.view(), title='Use 1–1024 visible characters · no commands or private paths')
        value = value.strip()
        self.draft = action, value
        if action == 'start' and value.startswith('?'):
            question = value[1:].strip()
            if not question:
                return dict(self.view(), title='Enter a question after ?')
            self.note = _answer(question)
            return self.view()
        try:
            return self._review(action, value)
        except (RunError, OSError, ValueError):
            return dict(self.view(), title='Review unavailable')

    def _review(self, action, value=None):
        payload = {'session': self.session} if self.session else {}
        digest = None
        if action == 'cancel':
            detail = f'Cancel the entire active turn · {self.session}'
        elif action == 'handoff':
            run = self.bridge.view(self.actor, self._projects(), self.session)
            if run['state'] == 'running':
                raise ValueError('Turn active')
            detail = f"Atlas · {self.session} · {run['state']} · save locally only: {value}"
            payload.update(note=value, state=run['state'], turns=run['turns'])
        else:
            projects = self._projects()
            if action == 'resume':
                checkpoint = self._checkpoint(self.bridge.view(self.actor, projects, self.session))
                if not checkpoint:
                    raise ValueError('Checkpoint unavailable')
                request, seal = checkpoint
            else:
                request = value or _REQUESTS[action]
            if action in _FORKS:
                # Omit session entirely: the owner allocates a fresh ID and turn.
                payload = {}
                request = self._fork_request(projects, request)
            payload.update(request=request, idempotency_key=uuid4().hex)
            preview = self.bridge.preview(self.actor, projects, payload)
            if not preview['available'] or preview['level'] != 'confirm' or preview['requires'] != 'starter':
                return dict(title='Run unavailable · review policy', rows=[])
            digest = preview['binding_digest']
            if action == 'resume':
                digest = digest, seal
            detail = (f"Atlas · {preview['session']} · {preview['timeout_seconds']} s · "
                      f"{preview['policy_version']} · simulated worker · request: {payload['request']}")
        self.review = action, 'confirm:' + uuid4().hex, detail, payload, digest
        return self.view()

    def _confirm(self):
        action, _, detail, payload, digest = self.review
        draft = self.draft
        self.review = self.draft = None
        projects = self._projects()
        if action in _FORKS and self._fork_request(projects, draft[1]) != payload['request']:
            raise ValueError('Fork context changed')
        if action == 'cancel':
            self.bridge.cancel(self.actor, projects, payload, {})
        elif action == 'handoff':
            from .harness.terminal_catalog import save_record
            run = self.bridge.view(self.actor, projects, payload['session'])
            if run['state'] != payload['state'] or run['turns'] != payload['turns']:
                raise ValueError('Session changed')
            save_record(self._handoff_path(), payload)
            self.note = dict(title='Handoff saved locally · share manually', rows=[_row('note', 'Note', detail)])
        else:
            facts = {}
            if action == 'resume':
                digest, seal = digest
                if self._checkpoint(self.bridge.view(self.actor, projects, self.session)) != (payload['request'], seal):
                    raise ValueError('Checkpoint changed')
            self._remember(payload)
            self.bridge.server.drop_reply = action in ('disconnect', 'fork_disconnect')
            try:
                if action == 'resume':
                    self.bridge.restore_digest = seal
                result = self.bridge.submit(self.actor, projects, payload, facts, assured_digest=digest)
            except RunError:
                if facts.get('outcome') != 'unconfirmed':
                    self._remember(None)
                    raise
                self.session = None
            else:
                self.session = result['session']
                self._remember(None)
            finally:
                self.bridge.restore_digest = None
                self.bridge.server.drop_reply = False
        return self.view()

    def open(self, row_id) -> dict:
        page = self.view()
        if row_id not in [row['id'] for row in page['rows']]:
            return page
        self.focus = None
        try:
            if self.note:
                return page
            if self.review:
                return self._confirm()
            if row_id in ('archived', 'inbox'):
                self.archived_only = row_id == 'archived'
                return self.view()
            if row_id in ('archive', 'restore'):
                from .harness.terminal_catalog import save_record
                archived = self._archive()
                if row_id == 'archive':
                    archived.add(self.session)
                else:
                    archived.remove(self.session)
                save_record(self.bridge.owner_root / 'inbox-archive.json', sorted(archived))
                self.archived_only = False
                return super().back()
            if row_id == 'discard':
                self.draft = None
                return self.view()
            if row_id.startswith(('allow:', 'deny:', 'checkpoint:')):
                choice, turn = row_id.split(':')
                self.bridge.server.service.decide(self.session, turn, choice != 'deny', checkpoint=choice == 'checkpoint')
                return self.view()
            if row_id == 'recover':
                receipt = self.bridge.lookup(self.actor, self._projects(), self.pending)
                if receipt['accepted']:
                    self._remember(None)
                    self.session = receipt['session']
                    page = self.view()
                    page['title'] = 'Owner reports accepted · ' + page['title']
                return page
            if row_id == 'saved':
                saved = json.loads(self._handoff_path().read_text(encoding='utf-8'))
                if saved['session'] != self.session:
                    raise ValueError('Wrong session')
                self.note = dict(title='Saved handoff · earlier snapshot', rows=[
                    _row('note', f"Atlas · {self.session} · {saved['state']}", _text(saved['note']))])
                return self.view()
            if row_id == 'handoff':
                self.draft = row_id, ''
                return self.view()
            if row_id in _REQUESTS:
                self.draft = row_id, _REQUESTS[row_id]
            if row_id in _REQUESTS or row_id in ('cancel', 'resume'):
                return self._review(row_id)
        except (RunError, OSError, ValueError, KeyError, TypeError):
            page = self.view()
            page['title'] = 'Action unavailable · ' + page['title']
            return page
        return page if self.child is not None else self._navigate(row_id)

    def back(self):
        if self.note:
            self.note = None
            return self.view()
        if self.review or self.draft:
            self.focus = (self.review or self.draft)[0]
            self.review = self.draft = None
            return self.view()
        if self.archived_only and self.session is None:
            self.archived_only = False
            return self.view()
        return super().back()


def demo_controller(stack: contextlib.ExitStack):
    from .native_sessions_fixture import start_fixture
    bridge = start_fixture(stack, [(r['id'], r['label']) for r in demo_view()['rows']])
    bridge.server.closed = False
    stack.callback(setattr, bridge.server, 'closed', True)
    return _controller(bridge)


def _controller(bridge):
    projects = (ProjectRegistration('atlas', 'Atlas', bridge.owner_root),)
    actor = Actor('fixture', 'maintainer', 'Maintainer', Grants({'atlas': 'owner'}))
    controller = _Rehearsal(bridge, actor, lambda: projects, 'atlas')
    bridge.controller = controller
    path = bridge.owner_root / 'pending.json'
    if path.exists():
        controller.pending = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(controller.pending, dict) or not controller.pending.get('idempotency_key'):
            raise ValueError('Invalid recovery record')
    return controller


def _answer(question):
    """Standalone offline help. No project, history or model input."""
    topics = [('cancel', 'Open a running session, choose Cancel turn and confirm. This stops the entire turn.'),
              ('recover', 'Choose Acceptance unknown to look up the original turn. Never resubmit it.'),
              ('tool', 'Allow once permits one sandbox read. Deny tool finishes the turn without reading.'),
              ('handoff', 'After the turn ends, prepare a handoff note and share it manually.')]
    answer = next((text for key, text in topics if key in question.casefold()),
                  'Offline help covers cancel, recover, tool consent and handoff. No model is connected.')
    return dict(title='Standalone question · offline help · no project', rows=[
        _row('question', 'You', question), _row('answer', 'Session help', answer)])


class _Questions:
    question = ''

    def view(self):
        page = _answer(self.question) if self.question else dict(
            title='Standalone question · no project', rows=[_row('help', 'Offline help',
                'Ask about cancellation, recovery, tool consent or handoff.')])
        return dict(page, show_details=True, input=dict(label='Ask offline session help', value=self.question))

    def submit(self, value):
        if not _visible(value):
            return dict(self.view(), title='Use 1–1024 visible characters · no commands or private paths')
        self.question = value.strip()
        return self.view()

    def open(self, row_id):
        return self.view()

    def back(self):
        if self.question:
            self.question = ''
            return self.view()
        return None


def question_controller():
    """Standalone offline questions, without creating or selecting a project."""
    return _Questions()
