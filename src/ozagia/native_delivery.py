"""A linked, disposable delivery. All source and service inputs are fixed examples."""
from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from shutil import which
import os
from tempfile import TemporaryDirectory

from .core.outcomes import OutcomeStore
from .core.project_registry import add_project
from .native_changes import Browser, Package, forge_controller
from .native_code import _Controller as Explorer, index_texts
from .native_forge import Client, initialize
from .native_forge_publication import Publication, provision
from .native_delivery_remote import Remote
from .native_delivery_check import HEAD, TEST, run_check, verify_candidate
from .native_release import Attestations, Releases
from .native_inference import demo_view as route
from .native_projects import local_controller as planning
from .native_sessions import _Navigation
from .core.agent_bridge import local_actor
from .core.project_registry import active_registrations
from .native_sessions_fixture import start_fixture


def row(key, label, detail):
    return dict(id=key, label=label, detail=detail)


SESSION = 'a' * 32
TASK = 'atlas:parser:identifier-rule'
FILE = 'file:parser.py'
BASE = b'def identifier(text):\n    return text.isalpha()\n'


class _AtlasHost:
    def __init__(self, root):
        self.root = Path(root)
        self.directory = self.root / 'forge'
        self.expected = None
        self.publication = None

    def client(self, actor):
        grants = {'ada': ('read', 'propose'), 'check': ('read', 'check'), 'bea': ('read', 'review', 'comment'),
                  'cy': ('read', 'review', 'comment'), 'integrator': ('read', 'integrate'),
                  'publisher': ('read', 'publish', 'release')}
        return Client(self.directory, actor, authorize=lambda who, op: op in grants.get(who, ()))


def recover_remote(root):
    """Reopen only the disposable Atlas remote controller after host loss."""
    return Remote(_AtlasHost(root))


class Delivery(_AtlasHost):
    """Host supplies scoped IDs. Never infer links from filenames or service messages."""

    def __init__(self, stack):
        self.stack = stack
        super().__init__(stack.enter_context(TemporaryDirectory(prefix='atlas-delivery-')))
        self.bridge = start_fixture(stack, [(SESSION, 'Investigate identifier rules for issue 42')])
        self.bridge.server.closed = False
        add_project(self.root, 'atlas', 'Atlas', self.bridge.owner_root)
        self.store = OutcomeStore(self.bridge.owner_root)
        self.store.submit_intent('Support digits after the first letter', intent_id='parser')
        self.store.link_project('parser', 'atlas')
        state = self.store.materialize()
        self.revision = state.intent('parser').revision_hash
        self.store.add_work('parser', '42 · Accept identifiers like a1', work_id='identifier-rule',
                            project_ref='atlas', project_link_id=next(iter(state.project_links)))
        source = self.root / 'base.ozma'
        with Package.create(source) as pack:
            with pack.workspace(expected=pack.head) as batch:
                batch.put(FILE, BASE, metadata=dict(path='parser.py', git_mode='100644'))
                batch.put('file:test_parser.py', TEST, metadata=dict(path='test_parser.py', git_mode='100644'))
            self.base = pack.head
        initialize(self.directory, source, expected=self.base, reviewers=['bea', 'cy'])
        self.expected = provision(self.client('publisher')) if which('git', path=os.defpath) else None
        if self.expected:
            self.remote = Remote(self, source)
        author = self.client('ada')
        point = author.propose({FILE: HEAD}, base=self.base, title='Allow digits after the first letter',
                               issue=TASK, session=SESSION, description='Manual candidate, independent of the session.')
        self.change = author.view()['items'][0]['id']
        self.head = author.view()['items'][0]['value']['desired']['generation']
        self.candidate = self.directory / (self.change + '.ozma')
        evidence = run_check(self.candidate, self.head)
        self.check = self.client('check').check(point, passed=True, evidence=evidence)
        self.link = dict(work_id='identifier-rule', revision=self.revision, session=SESSION, issue=TASK,
                         change=self.change, base=self.base, generation=self.head)
        self.store.append_event('parser', 'delivery.linked', self.link, expected_revision_hash=self.revision)
        self.child = self.focus = self.child_stack = self.diff_parent = None
        self.page = 'overview'

    def _read(self):
        state = self.store.read_snapshot()
        work = state.work['identifier-rule']
        links = [r.payload['data'] for r in state.records if r.event == 'event.appended' and
                 r.intent_id == 'parser' and r.payload['kind'] == 'delivery.linked']
        registrations = active_registrations(self.root)
        if (len(registrations) != 1 or registrations[0].project_id != 'atlas'
                or registrations[0].root != self.bridge.owner_root or state.intent('parser').revision_hash != self.revision or work.revision_hash != self.revision
                or work.project_ref != 'atlas' or work.intent_id != 'parser' or links != [self.link]):
            raise ValueError('delivery changed')
        forge = self.client('ada').view()
        item, = forge['items']
        desired = item['value']['desired']
        if (item['id'] != self.change or desired['issue'] != TASK or desired['session'] != SESSION
                or desired['base'] != self.base or desired['generation'] != self.head):
            raise ValueError('unbound review')
        verify_candidate(self.candidate, self.head)
        receipt = forge['receipts'].get(self.change)
        if (forge['checks'].get(self.change) != self.check or self.check['generation'] != self.head
                or (receipt and receipt['check'] != self.check['point'])):
            raise ValueError('stale Atlas CI check')
        return work, item, receipt

    def view(self):
        work, item, receipt = self._read()
        if self.child:
            return self._decorate(self.child.view())
        if self.page == 'route':
            return route(task='question')
        if self.page in ('receipt', 'record'):
            if not receipt:
                raise ValueError('missing receipt')
            with Package.open(self.directory / receipt['output']) as pack:
                pack.verify(expected=self.head)
            state = self.store.read_snapshot()
            observed = self._observed(state, receipt)
            rows = [row('return', 'Return to issue 42', f"{receipt['generation']}\nReceipt: {receipt['point']}\n"
                    'Only the candidate was integrated. Task acceptance and publication are separate.')]
            if observed:
                rows.append(row('return-recorded', 'Recorded on issue 42', observed))
            elif self.page == 'record':
                rows.append(row('confirm', 'Confirm recording', 'Append one integration reference to the Atlas journal. Leave the task queued.'))
            else:
                rows.append(row('record', 'Record on issue 42', 'Preview a journal reference to this receipt'))
            return dict(title='Atlas · Verified integrated Pack', show_details=True, rows=rows)
        rows = [row('task', work.title, f'Atlas · {work.state} · revision {self.revision[:12]}'),
                row('session', 'Inspect linked session', 'Recorded investigation · no new dispatch'),
                row('route', 'Simulate a question', 'Shadow routing only. No historical inference attributed.'),
                row('code', 'Explore parser impact', 'Candidate parser.py → test_parser.py · syntactic references'),
                 row('diff', 'Review source diff', f'{self.base[:12]} → {self.head[:12]} · Local CI: PASS test_parser.py::test_name\n'
                     f"Check: {self.check['point']}\n{self.check['evidence']}")]
        for actor, title in [('bea', 'Review as Bea'), ('cy', 'Review as Cy'), ('integrator', 'Inspect integration')]:
            rows.append(row(actor, title, f"{item['status']} · {len(item['votes'])}/2 votes · temporary identity"))
        rows.append(row('trace', 'Trace behavior and evidence', 'Story ↔ journey ↔ implementation ↔ observed test execution'))
        rows.append(row('why', 'Why is my computer slow?', 'Synthetic document example · compare critical paths and changes'))
        if receipt:
            rows.append(row('receipt', 'Verify integration receipt', receipt['point']))
            if self.expected:
                rows.append(row('publication', 'Inspect Git publication', 'Disposable local main · no network'))
                if self.publication and self.publication.result:
                    rows.append(row('releases', 'Local releases', 'Create or verify a version tag on the published commit'))
                    rows.append(row('remote', 'Inspect disposable remote', 'Separate bare Git repository · authenticated loopback HTTP'))
        return dict(title='Atlas · Issue 42 · Linked delivery', rows=rows, show_details=True, focus=self.focus)

    def _decorate(self, page):
        if self.focus == 'publication' and page:
            def detail(text):
                return text.replace('Synthetic check:', 'Local CI · PASS test_parser.py::test_name:')

            return dict(page, rows=[dict(r, detail=detail(r['detail'])) for r in page['rows']],
                        reviews={k: detail(v) for k, v in page['reviews'].items()})
        if self.focus == 'diff' and page.get('layout') == 'diff' and not self.diff_parent:
            return dict(page, rows=[*page['rows'], row('behavior', 'Inspect affected behavior', 'Story, journey and test evidence'),
                                     row('impact', 'Trace identifier to its test', 'Open candidate graph · Back returns to this diff')])
        return page

    def _observed(self, state, receipt):
        records = [r for r in state.records if r.intent_id == 'parser' and r.event == 'event.appended'
                   and r.payload['kind'] == 'delivery.integrated']
        if not records:
            return None
        record, = records
        if record.payload['data'] != dict(self.link, receipt=receipt['point']):
            raise ValueError('unexpected integration reference')
        return record.record_id

    def open(self, key):
        _, _, receipt = self._read()
        if self.child and self.focus == 'diff' and key in ('impact', 'behavior') and not self.diff_parent:
            self.diff_parent = self.child
            self.diff_focus = key
            if key == 'behavior':
                from .native_trace import TraceView
                self.child = TraceView.for_delivery(self)
            else:
                self.child = self._explorer()
            return self.view()
        if self.child:
            if self.focus == 'releases' and key == 'return' and not self.child.version:
                return self.back()
            return self._decorate(self.child.open(key))
        if self.page == 'receipt' and key == 'record':
            self.preview = receipt['point'], self.store.read_snapshot().cursor
            self.page = 'record'
            return self.view()
        if self.page == 'record' and key == 'confirm':
            def guard(state):
                if self.preview != (receipt['point'], state.cursor) or self._observed(state, receipt):
                    raise ValueError('changed since review')

            self.store.append_event('parser', 'delivery.integrated', dict(self.link, receipt=receipt['point']),
                                    actor='demo-integrator', expected_revision_hash=self.revision,
                                    idempotency_key='integration-' + self.change, precondition=guard)
            self.page = 'receipt'
            return self.view()
        if self.page != 'overview':
            return self.back()
        if key not in {r['id'] for r in self.view()['rows']}:
            raise ValueError('unknown destination')
        self.focus = key
        self.child_stack = self.stack.enter_context(ExitStack())
        if key == 'trace':
            from .native_trace import TraceView
            self.child = TraceView.for_delivery(self)
        elif key == 'why':
            from .native_why import InquiryView, demo, inquire
            request = demo()
            self.child = InquiryView(dict(inquire(request), origin='synthetic example'), request)
        elif key == 'task':
            self.child = planning(self.root, 'atlas')
            self.child.open('identifier-rule')
        elif key == 'session':
            self.child = _Navigation(self.bridge, local_actor(), lambda: active_registrations(self.root),
                                     'atlas', session=SESSION)
        elif key == 'code':
            self.child = self._explorer()
        elif key == 'diff':
            from .native_changes import local_controller
            self.child = local_controller(self.child_stack, self.directory / (self.change + '.ozma'),
                                          at=self.head, base=self.base)
        elif key == 'releases':
            if not hasattr(self, 'attestations'):
                self.attestations = Attestations()
            self.child = Releases(self.client('publisher'), self.publication.result, attestations=self.attestations)
        elif key == 'remote':
            self.child = self.remote
        elif key == 'publication':
            if self.publication is None:
                self.publication = Publication(self.client('publisher'), self.expected, receipt,
                                               summary='parser.py · Allow digits after the first letter', project='Atlas')
            self.child = self.publication
        elif key in ('bea', 'cy', 'integrator'):
            self.child = forge_controller(self.child_stack, self.client(key))
            return self.child.open(self.change)
        else:
            self.page = key
        return self.view()

    def _explorer(self):
        snapshots = {}
        with Package.open(self.directory / (self.change + '.ozma')) as pack:
            for name, point in [('base', self.base), ('head', self.head)]:
                repo = Browser.pin(pack, point)
                snapshots[name] = index_texts({p: repo.view('file:' + p)['text']
                                               for p in ('parser.py', 'test_parser.py')})
        return Explorer(snapshots, 'head', 'parser.py::identifier', 'impact')

    def submit(self, value):
        self._read()
        return self.child.submit(value)

    def back(self):
        self._read()
        if self.page == 'record':
            self.page = 'receipt'
            return self.view()
        if self.child:
            page = self.child.back()
            at_entry = ((self.focus == 'task' and page and page.get('layout') == 'board') or
                        (self.focus == 'session' and self.child.session is None) or
                        (self.focus in ('bea', 'cy', 'integrator') and self.child.at_root))
            if page is not None and not at_entry:
                return self._decorate(page)
            if self.diff_parent:
                self.child, self.diff_parent = self.diff_parent, None
                return dict(self.view(), focus=self.diff_focus)
            self.child = None
        elif self.page == 'overview':
            return None
        if self.child_stack:
            self.child_stack.close()
        self.page = 'overview'
        return self.view()


def demo_controller(stack):
    return Delivery(stack)
