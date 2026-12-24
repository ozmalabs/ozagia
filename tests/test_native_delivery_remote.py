from contextlib import ExitStack
import os
from shutil import which

import pytest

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
    push = remote._push

    def counted(*args):
        calls.append(args[-1])
        push(*args)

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
