"""Deliver signed failure events and independently replay a pinned source regression."""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from ozagia.core import code_review as git
from ._delta.delta_changes import Changes
from ._delta.delta_events import failure_notification
from ._delta.delta_ledger import Ledger
from ._delta.delta_review import IncidentReviews
from .incidents import signed_failure
from .project_delta import fingerprint


def _owned(path, private=False):
    stat = path.stat()
    if (path.is_symlink() or not path.is_file() or stat.st_uid != os.getuid()
            or stat.st_mode & (0o077 if private else 0o022) or stat.st_size > 65536):
        raise PermissionError('Expected a protected operator file')
    return path.read_bytes()


def deliver(directory, point, *, inbox, signer, private_key):
    event = signed_failure(directory, point, signer=signer, private_key=private_key)
    raw = json.dumps(event, sort_keys=True, separators=(',', ':')).encode()
    target = inbox / (point + '.json')
    with tempfile.NamedTemporaryFile(dir=inbox) as stream:
        stream.write(raw)
        stream.flush()
        os.fchmod(stream.fileno(), 0o440)
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, target)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or target.stat().st_size != len(raw) or target.read_bytes() != raw:
                raise ValueError('Conflicting delivery') from None
    fd = os.open(inbox, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return target


def _packet(root, project, base, head, rule):
    path = rule['path']
    if (not re.fullmatch(r'[A-Za-z0-9_./-]{1,300}', path)
            or set(path.split('/')) & {'', '..', '.'}):
        raise ValueError('Expected a literal repository file')

    def blob(commit):
        if not re.fullmatch('[0-9a-f]{40}', commit):
            raise ValueError('Expected a full commit ID')
        if git._resolve_commit(root, commit, 'commit') != commit:
            raise ValueError('Unexpected commit')
        entry = git._git_required(root, ['--no-replace-objects', 'ls-tree', '-z', commit, '--', path])
        if not entry.startswith((b'100644 blob ', b'100755 blob ')):
            return None
        from hashlib import sha256
        oid = entry.split(b'\t')[0].split()[-1].decode()
        if int(git._git_required(root, ['--no-replace-objects', 'cat-file', '-s', oid])) > 1_000_000:
            return None
        raw = git._git_required(root, ['--no-replace-objects', 'cat-file', 'blob', oid])
        return sha256(raw).hexdigest() if raw else None

    bad, good = blob(rule['bad']), blob(rule['good'])
    if not bad or not good or bad == good:
        raise ValueError('Missing or indistinguishable calibration files')

    def inspect(commit):
        digest = blob(commit)
        outcome = {bad: 'fail', good: 'pass'}.get(digest, 'hold')
        known = outcome != 'hold'
        return dict(outcome=outcome, score=2 if known else 0, line=1 if known else None, blob=digest)

    return dict(schema='ozma.incident-review/1', project=project, base=base, head=head,
                criterion=rule, fingerprint=fingerprint([project, rule['id'], path]),
                before=inspect(base), after=inspect(head), approval=None)


def review(event, config, public_key):
    notice = failure_notification(event, scope=config['scope'], project=config['project'],
                                  signer=config['signer'], public_key=public_key)
    actor, author = config['reviewer'], config['author']
    if (actor != f'uid:{os.getuid()}' or actor in {author, config['signer']}
            or notice['signal'] != config['signal']):
        raise PermissionError('Expected independent reviewer and pinned signal')
    root = git._repository_root(config['root'])
    state = Path(config['state']).resolve(strict=True)
    if state.is_relative_to(root) or state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        raise PermissionError('Expected private reviewer state outside the checkout')
    base, head = notice['head'], config['head']
    rule = config['criterion']
    if rule['incident'] != notice['id'] or base == head or not re.fullmatch('[0-9a-f]{40}', head):
        raise ValueError('Expected the selected incident and a distinct review commit')
    git._git_required(root, ['--no-replace-objects', 'merge-base', '--is-ancestor', base, head])

    def replay(project, before, after):
        return _packet(root, project, before, after, rule)

    packet = replay(config['project'], base, head)
    ledger = Ledger(state / 'reviews.sqlite3')
    scope = 'review:' + notice['id']

    def allow(who, action, _scope, key):
        return (who == actor and action in {'read', 'create'} and key.startswith('incident-review:')) or (
            who == actor and action == 'read' and key == 'rules') or (
            who == 'host' and key == 'rules' and action in {'read', 'create'})

    changes = Changes(ledger, scope, authorize=allow, admit=lambda a, k, t, old, v: old is None)
    policy = {'reviewers': [actor], 'quorum': 1}
    try:
        if changes.read('host', 'rules')['value'] != policy:
            raise PermissionError('Reviewer policy changed')
    except KeyError:
        changes.create('host', 'rules', 'policy', policy)
    reviews = IncidentReviews(changes, 'rules', config['project'], replay=replay)
    result = reviews.record(actor, author, packet, base=base, head=head, criterion=rule)
    return {**result, 'packet': packet}


def main(argv=None):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['deliver', 'review'])
    parser.add_argument('config', type=Path)
    args = parser.parse_args(argv)
    config = json.loads(_owned(args.config))
    if args.operation == 'deliver':
        key = Ed25519PrivateKey.from_private_bytes(_owned(Path(config['private_key']), private=True))
        print(deliver(Path(config['state']), config['point'], inbox=Path(config['inbox']),
                      signer=config['signer'], private_key=key))
    else:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(config['public_key']))
        path = Path(config['event'])
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError('Expected a bounded signed event')
        print(json.dumps(review(json.loads(path.read_bytes()), config, key), sort_keys=True))


if __name__ == '__main__':
    main()
