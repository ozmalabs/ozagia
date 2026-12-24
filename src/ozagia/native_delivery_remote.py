"""One protected main update between two disposable Atlas repositories."""

import os
import subprocess

from .native_forge_publication import _publication, _seed
from .native_publication import MAIN, StalePublication, _Bare


class Remote:
    def __init__(self, delivery, source):
        self.delivery = delivery
        self.base = delivery.expected
        self.root = delivery.root.resolve() / 'receiver'
        self.root.mkdir(mode=0o700)
        receiver = _Bare(self.root, create=True)
        with delivery.client('publisher')._session('publish') as store:
            if _seed(receiver, source, store.base, store.package) != self.base:
                raise ValueError('remote seed mismatch')
            receiver.advance('0' * len(self.base), self.base)
            self.identities = _Bare(store.root)._identity(), receiver._identity()
        self.attempted = False
        self.verified = None

    def _receiver(self):
        if self.root.resolve() != self.root:
            raise ValueError('redirected receiver')
        repo = _Bare(self.root)
        if repo._identity() != self.identities[1] or (repo.path / '.git').exists():
            raise ValueError('replaced receiver')
        return repo

    def _push(self, sender, receiver, commit):
        # Allow file transport only for this fixed absolute path. No inherited Git
        # configuration, remote names, refspec defaults, tags or hook programs.
        subprocess.run(
            ['git', '-c', 'core.hooksPath=/dev/null', 'push', '--no-follow-tags',
             f'--force-with-lease={MAIN}:{self.base}', str(receiver.path), f'{commit}:{MAIN}'],
            cwd=sender.path, check=True, capture_output=True, timeout=15,
            env=dict(PATH=os.defpath, GIT_DIR='.', GIT_CONFIG_NOSYSTEM='1',
                     GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file',
                     GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0'))

    def _inspect(self, store):
        published = self.delivery.publication.result
        sender, _, result, current = _publication(store, published['integration']['point'], self.base)
        commit = result['commit']
        if sender._identity() != self.identities[0] or result != published or current != commit:
            raise ValueError('local publication changed')
        receiver = self._receiver()
        observed = receiver.head()
        if observed not in (self.base, commit) or (self.verified and observed != commit):
            raise StalePublication(self.base, observed, commit)
        receiver.git('fsck', '--strict', '--no-dangling', observed)
        if observed == commit and receiver.git('rev-parse', commit + '^{tree}') != result['tree']:
            raise ValueError('remote tree mismatch')
        if receiver.head() != observed:
            raise ValueError('remote changed during readback')
        return sender, receiver, result, observed

    def view(self):
        with self.delivery.client('publisher')._session('publish') as store:
            _, _, result, observed = self._inspect(store)
        detail = (f"Atlas · temporary bare receiver · file transport only · {MAIN}\n"
                  f"Expected: {self.base}\nObserved: {observed}\nPublished commit: {result['commit']}\n"
                  f"Tree: {result['tree']}\nIntegration: {result['integration']['point']}")
        title = 'Atlas · Disposable Git remote'
        if self.verified:
            title = 'Atlas · Verified remote main'
        elif self.attempted:
            title = 'Atlas · Push reply unavailable · reconcile before retrying'
        if self.attempted or observed == result['commit']:
            actions = [('reconcile', 'Verify remote again' if self.verified else 'Reconcile remote main')]
            detail += '\nReadback only · no push'
        else:
            actions = [('push', 'Push to disposable remote'), ('drop', 'Push and simulate lost reply')]
        rows = [dict(id=key, label=label, detail=detail) for key, label in actions]
        return dict(title=title, show_details=True, rows=rows, reviews={key: detail for key, _ in actions})

    def open(self, key):
        with self.delivery.client('publisher')._session('publish') as store:
            sender, receiver, result, observed = self._inspect(store)
            commit = result['commit']
            if key in ('push', 'drop') and not self.attempted and observed == self.base:
                self.attempted = True
                try:
                    self._push(sender, receiver, commit)
                except (OSError, subprocess.SubprocessError):
                    # A transport error says nothing about whether main advanced.
                    pass
                else:
                    if key == 'push':
                        _, _, _, observed = self._inspect(store)
                        if observed != commit:
                            raise ValueError('remote did not advance')
                        self.verified = commit
            elif key == 'reconcile' and (self.attempted or observed == commit):
                self.verified = commit if observed == commit else None
                self.attempted = False
            else:
                raise ValueError('stale remote action')
        return self.view()

    def back(self):
        return None
