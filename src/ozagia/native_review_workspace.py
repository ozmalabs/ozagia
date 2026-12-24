"""Disposable multi-client rehearsal, alongside the change request authoring example."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .native_changes import Package, demo_controller, forge_controller
from .native_forge import Client, initialize


def valid_instruction(text):
    return text.isprintable() and 1 <= len(text) <= 240 and text == text.strip()


def revise(client, base, point, text):
    if not valid_instruction(text):
        raise ValueError('invalid instruction')
    current = client.view()['items'][-1]
    if current['point'] != point or current['status'] != 'rejected':
        raise ValueError('expected latest author revision')
    # propose rechecks the base and replacement point under the ledger lock.
    return client.propose({'file:README.md': f'Harvest\n{text}\n'.encode()},
                          base=base, title='Revise harvest instructions',
                          issue='issue:7', session='session:3', replaces=point)


class ReviewWorkspace:
    def __init__(self, stack):
        self.stack = stack
        self.rounds = demo_controller(stack)
        self.root = None
        self.client_view = None
        self.clients = False
        self.revision = None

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
            return self._connected(self.client_view.view)
        if not self.clients:
            return self._home(self.rounds.view())
        state = self._client('ada').view()
        current = state['items'][-1]
        if self.revision is not None:
            point, text = self.revision
            if current['point'] != point or current['status'] != 'rejected':
                raise ValueError('proposal changed')
            detail = f"Replace rejected round {point} · base {state['base']} · previous votes and checks do not carry over"
            return dict(title='Ada · Revise harvest instructions', show_details=True,
                        input=dict(label='New instruction after Harvest', value=text),
                        rows=[dict(id='resubmit', label='Propose revised instructions', detail=detail + '\nHarvest\n' + text)],
                        reviews={'resubmit': detail})
        page = dict(title='Choose a rehearsal identity', show_details=True, rows=[
            dict(id=key, label=label, detail='Separate owner process · loopback mTLS · same temporary ledger')
            for key, label in [('bea', 'Bea · Reviewer'), ('cy', 'Cy · Reviewer'), ('host', 'Local integrator')]])
        if current['status'] == 'rejected':
            page['rows'].append(dict(id='revise', label='Revise as Ada',
                                     detail=f"Changes requested by {current['actor']} · edit the README instruction"))
        if current['status'] == 'open' and current['id'] not in state['checks']:
            detail = f"Synthetic check · verify Pack and record fixture pass · {current['point']}"
            check_key = 'check:' + current['point']
            page['rows'].append(dict(id=check_key, label='Run fixture check', detail=detail))
            page['reviews'] = {check_key: detail}
        return page

    def open(self, key):
        if self.client_view:
            return self._connected(self.client_view.open, key)
        if self.clients:
            if self.revision and key == 'discard':
                return self.back()
            if self.revision and key != 'resubmit':
                raise ValueError('finish or discard the draft')
            if key in ('revise', 'resubmit') or key.startswith('check:'):
                if key not in {r['id'] for r in self.view()['rows']}:
                    raise ValueError('unavailable operation')
                state = self._client('ada').view()
                item = state['items'][-1]
                if key == 'revise':
                    self.revision = item['point'], 'Collect ripe apples.'
                elif key == 'resubmit':
                    point, text = self.revision
                    revise(self._client('ada'), state['base'], point, text)
                    self.revision = None
                else:
                    self._client('ci').check(key.removeprefix('check:'), passed=True, evidence='fixture:readme-check')
                return self.view()
            if key not in ('bea', 'cy', 'host'):
                raise ValueError('unknown rehearsal identity')
            from .native_forge_process import connect_fixture
            with ExitStack() as pending:
                try:
                    remote = connect_fixture(pending, self.root, key)
                    controller = forge_controller(pending, remote)
                except OSError:
                    return dict(self.view(), title='Review owner unavailable · reopen the review')
                self.client_stack = self.stack.enter_context(pending.pop_all())
                self.client_view = controller
            return self._connected(self.client_view.view)
        if key == 'clients' and self.rounds.at_root:
            if self.root is None:
                self._initialize()
            self.clients = True
            return self.view()
        return self._home(self.rounds.open(key))

    def submit(self, value):
        if self.revision is not None:
            if not valid_instruction(value):
                return dict(title='Enter 1–240 visible characters without outer spaces',
                            input=dict(label='New instruction after Harvest', value=''), rows=[
                                dict(id='discard', label='Discard revision', detail='Return to the review')])
            self.revision = self.revision[0], value
            return self.view()
        if self.client_view:
            return self._connected(self.client_view.submit, value)
        return self.rounds.submit(value)

    def _connected(self, operation, *args):
        try:
            return operation(*args)
        except OSError:
            # A lost reply may follow a committed vote. Return to identity selection
            # without replacing the ledger, replaying the operation or retaining drafts.
            self.client_view = None
            self.client_stack.close()
            return dict(self.view(), title='Connection lost · reopen the review and check history before retrying')

    def close(self):
        if self.client_view is not None:
            self.client_view = None
            self.client_stack.close()

    def back(self):
        if self.revision is not None:
            self.revision = None
            return self.view()
        if self.client_view:
            page = self._connected(self.client_view.back)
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
