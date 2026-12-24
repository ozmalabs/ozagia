"""One protected main update between two disposable Atlas repositories."""

import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .native_delivery_remote_http import endpoint, transfer
from .native_forge_publication import _authorize, _publication, _seed
from .native_publication import MAIN, StalePublication, _Bare


def _private_directory(path):
    info = path.lstat()
    if (path.resolve() != path or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError('invalid private workspace directory')
    return info.st_dev, info.st_ino


def _private_file(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > limit):
            raise ValueError('invalid private recovery file')
        return info, stream.read(limit + 1)


def _sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Remote:
    def __init__(self, delivery, source=None):
        self.delivery = delivery
        self.base = delivery.expected
        self.workspace = delivery.root.absolute()
        _private_directory(self.workspace)
        self.root = self.workspace / 'receiver'
        self.secret = self.workspace / 'remote-key-v1'
        self.state = self.root / 'publication-v1'
        self._drop = False
        self._binding = None
        with delivery.client('publisher')._session('publish') as store:
            if source is None or store.items or os.path.lexists(self.root) or os.path.lexists(self.secret):
                self._inspect(store)
                return
            self.root.mkdir(mode=0o700)
            with os.fdopen(os.open(self.secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as key:
                key.write(secrets.token_bytes(32))
                key.flush()
                os.fsync(key.fileno())
            _sync(self.workspace)
            receiver = _Bare(self.root, create=True)
            if _seed(receiver, source, store.base, store.package) != self.base:
                raise ValueError('remote seed mismatch')
            receiver.advance('0' * len(self.base), self.base)
            self.identities = self._identities(store)
            self._save('ready', None)

    @staticmethod
    def _identity(repo):
        return [repo.path.stat().st_dev, repo._identity()]

    def _identities(self, store):
        return [self._identity(_Bare(root)) for root in (store.root, self.root)]

    def _key_binding(self):
        directories = [_private_directory(p) for p in (self.workspace, self.workspace / 'forge', self.root)]
        info, key = _private_file(self.secret, 32)
        if len(key) != 32:
            raise ValueError('invalid recovery key')
        # A byte-for-byte copy or an in-place rewrite is not the provisioned key.
        binding = [str(self.workspace), directories, info.st_dev, info.st_ino, info.st_ctime_ns]
        return json.dumps(binding).encode(), key

    def _seal(self, info, body):
        # Bind to the atomic replacement too: overwriting a later record with
        # the bytes of an older, correctly authenticated phase must fail.
        prefix = f'{info.st_dev}:{info.st_ino}:'.encode()
        binding, key = self._key_binding()
        if self._binding is None:
            self._binding = binding
        elif self._binding != binding:
            raise ValueError('changed recovery key')
        return hmac.digest(key, binding + prefix + body, 'sha256').hex().encode()

    def _save(self, phase, result):
        record = dict(version=1, phase=phase, repositories=self.identities, base=self.base,
                      publication=result)
        body = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
        with NamedTemporaryFile(dir=self.root, delete=False) as tmp:
            seal = self._seal(os.fstat(tmp.fileno()), body)
            tmp.write(seal + b'\n' + body)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, self.state)
        _sync(self.root)
        self._status(phase, result)

    def _status(self, phase, result):
        self.attempted = phase == 'pending'
        self.verified = result['commit'] if phase == 'verified' else None

    def _load(self, store):
        if self.delivery.expected != self.base:
            raise ValueError('changed remote binding')
        _private_directory(self.root)
        info, data = _private_file(self.state, 65536)
        seal, _, body = data.partition(b'\n')
        if not hmac.compare_digest(seal, self._seal(info, body)):
            raise ValueError('invalid remote state seal')
        record = json.loads(body)
        if self.base is None:
            self.base = self.delivery.expected = record['base']
        self.identities = record['repositories']
        if (record['version'] != 1 or record['base'] != self.base
                or self.identities != self._identities(store)):
            raise ValueError('changed remote repository binding')
        return record

    def _receiver(self):
        if self.root.resolve() != self.root:
            raise ValueError('redirected receiver')
        repo = _Bare(self.root)
        if self._identity(repo) != self.identities[1] or (repo.path / '.git').exists():
            raise ValueError('replaced receiver')
        if ((repo.path / 'HEAD').read_bytes() != f'ref: {MAIN}\n'.encode()
                or repo.git('for-each-ref', '--format=%(refname)') != MAIN):
            raise ValueError('expected only receiver main')
        repo.head()  # Reject symbolic main before starting either service.
        return repo

    def _push(self, sender, receiver, commit):
        with endpoint(receiver, (self.base, commit), drop=self._drop) as connection:
            transfer(sender, connection, 'push', f'{commit}:{MAIN}',
                     options=('--no-follow-tags', f'--force-with-lease={MAIN}:{self.base}'))

    def _readback(self, receiver, result):
        with TemporaryDirectory(dir=self.root) as tmp, endpoint(receiver) as connection:
            copy = _Bare(Path(tmp), create=True)
            transfer(copy, connection, 'fetch', f'{MAIN}:{MAIN}', options=('--no-tags', '--no-recurse-submodules'))
            observed = copy.head()
            commit = result['commit']
            if observed not in (self.base, commit) or (self.verified and observed != commit):
                raise StalePublication(self.base, observed, commit)
            copy.git('fsck', '--strict', '--no-dangling', observed)
            if observed == commit and copy.git('rev-parse', commit + '^{tree}') != result['tree']:
                raise ValueError('remote tree mismatch')
            if (transfer(copy, connection, 'ls-remote', MAIN, options=('--refs',)) != f'{observed}\t{MAIN}'
                    or self._receiver().head() != observed):
                raise ValueError('remote changed during readback')
            return observed

    def _inspect(self, store):
        record = self._load(store)
        published = getattr(getattr(self.delivery, 'publication', None), 'result', None)
        pinned = record['publication']
        if pinned or published:
            point = (pinned or published)['integration']['point']
        elif record['phase'] == 'ready' and len(store.receipts) == 1:
            point = next(iter(store.receipts.values()))['point']
        else:
            raise ValueError('missing local publication')
        sender, item, result, current = _publication(store, point, self.base)
        commit = result['commit']
        if (self._identity(sender) != self.identities[0] or current != commit
                or (published is not None and result != published) or (pinned and result != pinned)):
            raise ValueError('local publication changed')
        self._status(record['phase'], result)
        receiver = self._receiver()
        observed = self._readback(receiver, result)
        receiver.git('fsck', '--strict', '--no-dangling', observed)
        _authorize(store, item, result['integration'])
        return sender, receiver, result, observed

    def view(self):
        with self.delivery.client('publisher')._session('publish') as store:
            _, _, result, observed = self._inspect(store)
        detail = (f"Atlas · temporary bare receiver · loopback HTTPS with mutual TLS · {MAIN}\n"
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
                self._save('pending', result)
                self._drop = key == 'drop'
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
                        self._save('verified', result)
            elif key == 'reconcile' and (self.attempted or observed == commit):
                self._save('verified' if observed == commit else 'ready', result)
            else:
                raise ValueError('stale remote action')
        return self.view()

    def back(self):
        return None
