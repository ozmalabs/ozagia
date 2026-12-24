"""Disposable multi-client rehearsal, alongside the change request authoring example."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .native_changes import Package, demo_controller, forge_controller
from .native_forge import Client, initialize


class ReviewWorkspace:
    def __init__(self, stack):
        self.stack = stack
        self.rounds = demo_controller(stack)
        self.root = None
        self.client_view = None
        self.clients = False

    def _initialize(self):
        tmp = Path(self.stack.enter_context(TemporaryDirectory()))
        source = tmp / 'source.ozma'
        with Package.create(source) as pack:
            with pack.workspace(expected=pack.head) as batch:
                batch.put('file:README.md', b'Harvest\n')
            base = pack.head
        self.root = tmp / 'ledger'
        initialize(self.root, source, expected=base, reviewers=['bea', 'cy'])
        point = self._client('ada').propose({'file:README.md': b'Harvest\nCollect apples.\n'},
                                             base=base, title='Add harvest instructions',
                                             issue='issue:7', session='session:3')
        self._client('ci').check(point, passed=True, evidence='fixture:readme-check')

    def _client(self, actor):
        permissions = {'ada': {'read', 'propose'}, 'ci': {'read', 'check'},
                       'bea': {'read', 'review', 'comment'}, 'cy': {'read', 'review', 'comment'},
                       'host': {'read', 'integrate'}}
        return Client(self.root, actor, authorize=lambda name, action: action in permissions.get(name, ()))

    def _home(self, page):
        if self.rounds.at_root:
            return dict(page, rows=[*page['rows'], dict(id='clients', label='Shared review rehearsal',
                        detail='Use two reviewers and an integrator on a separate temporary Pack.')])
        return page

    def view(self):
        if self.client_view:
            return self.client_view.view()
        if not self.clients:
            return self._home(self.rounds.view())
        return dict(title='Choose a rehearsal identity', show_details=True, rows=[
            dict(id=key, label=label, detail='Reopen the same temporary ledger with this identity.')
            for key, label in [('bea', 'Bea · Reviewer'), ('cy', 'Cy · Reviewer'), ('host', 'Local integrator')]])

    def open(self, key):
        if self.client_view:
            return self.client_view.open(key)
        if self.clients:
            if key not in ('bea', 'cy', 'host'):
                raise ValueError('unknown rehearsal identity')
            self.client_stack = self.stack.enter_context(ExitStack())
            self.client_view = forge_controller(self.client_stack, self._client(key))
            return self.view()
        if key == 'clients' and self.rounds.at_root:
            if self.root is None:
                self._initialize()
            self.clients = True
            return self.view()
        return self._home(self.rounds.open(key))

    def submit(self, value):
        return (self.client_view or self.rounds).submit(value)

    def back(self):
        if self.client_view:
            page = self.client_view.back()
            if page is not None:
                return page
            self.client_view = None
            self.client_stack.close()
            return self.view()
        if self.clients:
            self.clients = False
            return dict(self.view(), focus='clients')
        page = self.rounds.back()
        if page is None:
            return None
        return self._home(page)
