from contextlib import ExitStack
from http.client import HTTPSConnection
from pathlib import Path
import signal
import ssl
import os
from shutil import copytree, which
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import pytest

from ozagia.native_delivery import _AtlasHost, recover_remote
from ozagia.native_delivery_remote import Remote
from ozagia.native_delivery_remote_http import endpoint, transfer
from ozagia.native_publication import MAIN, StalePublication, _Bare
from ozagia.native_workspace import demo_workspace


pytestmark = pytest.mark.skipif(not which('git', path=os.defpath), reason='requires Git')


def click(shell, label):
    item, = [row for row in shell.current['rows'] if row['label'] == label]
    return shell.open(item['id'])


@pytest.fixture
def published():
    with ExitStack() as stack:
        shell = demo_workspace(stack)
        shell.browse('delivery')
        delivery = shell.controllers['delivery']
        view = delivery.client('bea').view()
        check = view['checks'][delivery.change]['point']
        point = view['items'][0]['point']
        for actor in ('bea', 'cy'):
            point = delivery.client(actor).review(point, approve=True, check=check)
        delivery.client('integrator').integrate(point)
        assert 'remote' not in [r['id'] for r in delivery.view()['rows']]
        delivery.open('publication')
        delivery.open('publish')
        assert [r['id'] for r in delivery.back()['rows']][-2:] == ['releases', 'remote']
        shell.browse('delivery')
        click(shell, 'Inspect disposable remote')
        yield shell, delivery


@pytest.mark.parametrize('lost', [False, True])
def test_review_push_readback_and_reconcile(published, monkeypatch, lost):
    shell, delivery = published
    remote = delivery.remote
    receiver = remote._receiver()
    sender = _Bare(delivery.directory)
    assert receiver.path != sender.path and receiver.head() == delivery.expected
    commit = delivery.publication.result['commit']
    sender.git('update-ref', 'refs/tags/v1.0.0', commit)
    calls = []
    failures = []
    push = remote._push

    def counted(*args):
        calls.append(args[-1])
        try:
            push(*args)
        except subprocess.CalledProcessError as error:
            failures.append(error.returncode)
            raise

    monkeypatch.setattr(remote, '_push', counted)
    action = 'Push and simulate lost reply' if lost else 'Push to disposable remote'
    preview = click(shell, action)
    assert all(value in str(preview) for value in [MAIN, delivery.expected, commit])
    click(shell, 'Cancel')
    assert not calls and receiver.head() == delivery.expected
    click(shell, action)
    result = click(shell, 'Confirm · ' + action)
    assert receiver.head() == commit and receiver.git('tag') == ''
    assert receiver.git('show', MAIN + ':parser.py').endswith('text.isalnum()')
    if lost:
        assert 'reply unavailable' in result['title'] and remote.verified is None
        shell.back()
        click(shell, 'Inspect disposable remote')
        click(shell, 'Reconcile remote main')
        result = click(shell, 'Confirm · Reconcile remote main')
    assert 'Verified remote main' in result['title'] and remote.verified == commit
    click(shell, 'Verify remote again')
    click(shell, 'Confirm · Verify remote again')
    assert calls == [commit]
    assert len(failures) == int(lost)
    receiver.advance(commit, delivery.expected)
    with pytest.raises(StalePublication):
        remote.view()


def test_lease_rejects_race_after_preflight(published, monkeypatch):
    shell, delivery = published
    remote = delivery.remote
    receiver = remote._receiver()
    other = receiver.commit(receiver.git('rev-parse', MAIN + '^{tree}'), {'other': True}, delivery.expected)
    push = remote._push

    def raced(*args):
        receiver.advance(delivery.expected, other)
        push(*args)

    monkeypatch.setattr(remote, '_push', raced)
    click(shell, 'Push to disposable remote')
    assert 'unavailable' in click(shell, 'Confirm · Push to disposable remote')['title']
    assert receiver.head() == other and remote.verified is None
    with pytest.raises(StalePublication):
        remote.open('reconcile')


def test_no_success_from_push_reply_alone(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    monkeypatch.setattr(remote, '_push', lambda *_: None)
    with pytest.raises(ValueError, match='did not advance'):
        remote.open('push')
    assert remote.verified is None
    remote.open('reconcile')
    _Bare(delivery.directory).advance(delivery.publication.result['commit'], delivery.expected)
    with pytest.raises(ValueError, match='local publication changed'):
        remote.open('push')


def test_changed_receiver_config_blocks_transport(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    receiver = remote._receiver()
    receiver.git('config', 'receive.denyDeletes', 'true')
    monkeypatch.setattr(remote, '_push', lambda *_: pytest.fail('unexpected transport'))
    with pytest.raises(ValueError, match='invalid rehearsal repository'):
        remote.open('push')
    assert receiver.head() == delivery.expected


def test_loopback_auth_path_scope_and_shutdown(published):
    _, delivery = published
    receiver = delivery.remote._receiver()
    with endpoint(receiver) as (url, token, directory):
        address = urlsplit(url)
        assert address.scheme == 'https' and address.hostname == '127.0.0.1' and token not in url
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=directory / 'serverAuth.crt')

        def get(path, secret=None):
            client = HTTPSConnection(address.hostname, address.port, timeout=5, context=context)
            try:
                headers = {'Authorization': 'Bearer ' + secret} if secret else {}
                client.request('GET', path, headers=headers)
                return client.getresponse().status
            finally:
                client.close()

        route = '/atlas.git/info/refs?service=git-upload-pack'
        with pytest.raises(OSError):
            get(route, token)
        context.load_cert_chain(directory / 'clientAuth.crt', directory / 'clientAuth.key')
        assert get(route) == get(route, 'wrong') == 403
        assert get(route, token) == 200
        assert get(route.replace('atlas', 'other'), token) == 404
        assert get(route.replace('upload', 'receive'), token) == 404
        assert get('/atlas.git/config', token) == 404
    with pytest.raises(OSError):
        socket.create_connection((address.hostname, address.port), timeout=1)
    assert not directory.exists()
    with endpoint(receiver) as (_, fresh, _):
        assert fresh != token


def test_receiver_rejects_unapproved_commands(published):
    _, delivery = published
    receiver = delivery.remote._receiver()
    sender = _Bare(delivery.directory)
    commit = delivery.publication.result['commit']
    other = sender.commit(delivery.publication.result['tree'], {'unapproved': True}, delivery.expected)
    with endpoint(receiver, (delivery.expected, commit)) as connection:
        for ref in [f'{commit}:refs/heads/other', f'{commit}:refs/tags/v1', f':{MAIN}', f'{other}:{MAIN}']:
            with pytest.raises(subprocess.CalledProcessError):
                transfer(sender, connection, 'push', ref)
        with pytest.raises(subprocess.CalledProcessError):
            transfer(sender, connection, 'push', f'{commit}:{MAIN}', f'{commit}:refs/heads/other')
    assert receiver.git('show-ref') == f'{delivery.expected} {MAIN}'


def test_diverged_after_lost_reply_blocks_reconciliation(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    remote.open('drop')
    receiver = remote._receiver()
    result = delivery.publication.result
    other = receiver.commit(result['tree'], {'other': True}, result['commit'])
    receiver.advance(result['commit'], other)
    monkeypatch.setattr(remote, '_push', lambda *_: pytest.fail('unexpected retry'))
    with pytest.raises(StalePublication):
        remote.open('reconcile')
    assert remote.verified is None and remote.attempted and receiver.head() == other


def test_unexpected_receiver_ref_blocks_service(published):
    _, delivery = published
    receiver = delivery.remote._receiver()
    receiver.git('update-ref', 'refs/heads/other', delivery.expected)
    with pytest.raises(ValueError, match='only receiver main'):
        delivery.remote.open('push')
    assert not delivery.remote.attempted


@pytest.mark.parametrize('stage', ['before', 'after'])
def test_kill_workspace_host_then_restart_from_path_only(stage):
    host = '''
import os, signal, subprocess, sys
from contextlib import ExitStack
from ozagia.native_delivery import Delivery

stack = ExitStack()
delivery = Delivery(stack)
view = delivery.client('bea').view()
point = view['items'][0]['point']
for actor in ('bea', 'cy'):
    point = delivery.client(actor).review(point, approve=True, check=view['checks'][delivery.change]['point'])
delivery.client('integrator').integrate(point)
delivery.open('publication')
delivery.open('publish')
push = delivery.remote._push
def crash(*args):
    if sys.argv[1] == 'after':
        try:
            push(*args)
        except subprocess.CalledProcessError:
            pass
        else:
            raise AssertionError('expected lost reply')
    os.kill(os.getpid(), signal.SIGKILL)
delivery.remote._push = crash
delivery.remote.open('drop')
'''
    restart = '''
import sys
from ozagia.native_delivery import recover_remote
from ozagia.native_delivery_remote import Remote
def forbidden(*args):
    raise AssertionError('second push')
Remote._push = forbidden
remote = recover_remote(sys.argv[1])
assert remote.attempted and remote.verified is None
assert [r['id'] for r in remote.view()['rows']] == ['reconcile']
print([r['id'] for r in remote.open('reconcile')['rows']])
'''
    with TemporaryDirectory() as tmp:
        child = subprocess.run([sys.executable, '-c', host, stage], env=dict(os.environ, TMPDIR=tmp),
                               timeout=45, check=False)
        assert child.returncode == -signal.SIGKILL
        root, = Path(tmp).glob('atlas-delivery-*')
        output = subprocess.check_output([sys.executable, '-c', restart, root], text=True, timeout=45)
        assert output.strip() == ("['reconcile']" if stage == 'after' else "['push', 'drop']")
        reopened = recover_remote(root)
        assert not reopened.attempted
        assert reopened._receiver().head() == (reopened.verified if stage == 'after' else reopened.base)


def test_existing_client_reloads_recovered_receipt(published, monkeypatch):
    _, delivery = published
    result = delivery.publication.result
    recover_remote(delivery.root).open('push')
    monkeypatch.setattr(Remote, '_push', lambda *_: pytest.fail('second push'))
    with pytest.raises(ValueError, match='stale remote action'):
        delivery.remote.open('push')
    assert delivery.remote.verified == result['commit']
    delivery.remote._receiver().advance(result['commit'], delivery.expected)
    with pytest.raises(StalePublication):
        Remote(delivery)


def test_recovery_secret_and_private_directories(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    remote.open('drop')
    pending = remote.state.read_bytes()
    key = remote.secret
    original = key.read_bytes()
    assert len(original) == 32 and key.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(Remote, '_readback', lambda *_: pytest.fail('unexpected transport'))
    for directory in (delivery.root, remote.root):
        directory.chmod(0o755)
        with pytest.raises(ValueError, match='private'):
            recover_remote(delivery.root)
        directory.chmod(0o700)
    key.chmod(0o644)
    with pytest.raises(ValueError, match='private'):
        recover_remote(delivery.root)
    key.chmod(0o600)
    other = key.rename(key.with_suffix('.old'))
    with pytest.raises(FileNotFoundError):
        recover_remote(delivery.root)
    key.symlink_to(other)
    with pytest.raises(OSError):
        recover_remote(delivery.root)
    key.unlink()
    key.hardlink_to(other)
    with pytest.raises(ValueError, match='private'):
        recover_remote(delivery.root)
    key.unlink()
    key.touch(mode=0o600)
    for data in (b'', original, os.urandom(32), original * 2):
        key.write_bytes(data)
        with pytest.raises(ValueError):
            recover_remote(delivery.root)
        with pytest.raises(ValueError):
            remote.open('reconcile')
    assert remote.state.read_bytes() == pending


def test_pending_before_send_requires_explicit_readback(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    ready = remote.state.read_bytes()

    def interrupt(*args):
        raise InterruptedError

    monkeypatch.setattr(remote, '_push', interrupt)
    remote.open('push')
    replacement = Remote(delivery)
    monkeypatch.setattr(Remote, '_push', lambda *_: pytest.fail('unexpected retry'))
    with pytest.raises(ValueError, match='stale remote action'):
        replacement.open('push')
    pending = remote.state.read_bytes()
    for invalid in (ready, pending.replace(b'pending', b'verified'), b''):
        remote.state.write_bytes(invalid)
        with pytest.raises(ValueError, match='seal'):
            Remote(delivery)
    remote.state.write_bytes(pending)
    assert [r['id'] for r in replacement.open('reconcile')['rows']] == ['push', 'drop']
    remote.state.unlink()
    with pytest.raises(FileNotFoundError):
        Remote(delivery, delivery.root / 'base.ozma')


def test_recovery_rechecks_live_grants_and_both_repository_identities(published, monkeypatch):
    _, delivery = published
    remote = delivery.remote
    remote.open('drop')
    pending = remote.state.read_bytes()
    monkeypatch.setattr(Remote, '_push', lambda *_: pytest.fail('second push'))
    client = delivery.client('publisher')
    authorize = client._authorize
    monkeypatch.setattr(_AtlasHost, 'client', lambda self, actor: client)
    for denied in [('publisher', 'publish'), ('bea', 'review'), ('integrator', 'integrate'), ('check', 'check')]:
        client._authorize = lambda actor, action, denied=denied: (actor, action) != denied and authorize(actor, action)
        with pytest.raises(PermissionError):
            recover_remote(delivery.root)
    client._authorize = authorize
    for repo in [remote._receiver(), _Bare(delivery.directory)]:
        original = repo.path.rename(repo.path.with_suffix('.original'))
        copytree(original, repo.path)
        (repo.path / 'orchard-v1').write_text(repo._identity())
        with pytest.raises(ValueError, match='repository binding'):
            recover_remote(delivery.root)
        repo.path.rename(repo.path.with_suffix('.copy'))
        original.rename(repo.path)
    assert remote.state.read_bytes() == pending
