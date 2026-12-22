import io
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from ozagia import incident_review_cli as cli
from ozagia.core import failure_events as events


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.delenv('OZAGIA_STATE_DIR', raising=False)
    project = 'ozma-sdk'
    rule = events.audit.RULES[project].copy()
    path = tmp_path / rule['path']
    path.parent.mkdir(parents=True)

    def git(*args):
        return subprocess.check_output(['git', '-C', tmp_path, '-c', 'user.name=test', '-c',
                                        'user.email=test@example.invalid', *args]).decode().strip()

    git('init', '-q', '--template=')
    bad = ('import importlib.util\nclass Evolution:\n    def test_delegation(self):\n'
           '        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey\n')
    good = bad.replace('    def ', "    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'optional')\n    def ")
    for key, text in [('bad', bad), ('good', good)]:
        path.write_text(text)
        git('add', '.')
        git('commit', '-qm', key)
        rule[key] = git('rev-parse', 'HEAD')
    git('checkout', '-q', '--detach', rule['bad'])
    monkeypatch.setitem(events.audit.RULES, project, rule)
    monkeypatch.setitem(events.PINS, project, tuple(events.txn.sha256_bytes(t.encode()) for t in (bad, good)))
    return tmp_path, path, dict(id='build:1', project=project, head=rule['bad'], exit=1,
                                signal=events.SIGNALS[project]), bad, good


@pytest.mark.parametrize('fault', ['ok', 'expired', 'scope', 'point', 'root', 'indirect', 'revoked', 'project'])
def test_subscription(case, monkeypatch, fault):
    from ozagia.core import inventory_attestation
    root, path, event, bad, good = case
    event['id'] = '1' * 64
    policy = dict(root=str(root), project='ozma-sdk', scope='local', signer='test', key='b' * 64,
                  valid_from=0, expires_at=4000000000, points=[event['id']])
    subscription = root.parent / (root.name + '.policy')
    if fault == 'expired':
        policy['expires_at'] = 1
    elif fault == 'point':
        policy['points'] = ['2' * 64]
    elif fault in ('project', 'scope', 'root'):
        policy[fault] = 'other'
    subscription.write_text(json.dumps(policy))
    if fault == 'indirect':
        link = subscription.with_suffix('.link')
        link.symlink_to(subscription)
        subscription = link

    def verify(repo, data, *, failure):
        assert failure and data[0] == {'fixture': True}
        if data[1:] != ['local', 'ozma-sdk', 'test', 'b' * 64]:
            raise ValueError('unexpected subscription')
        return event

    monkeypatch.setattr(inventory_attestation, 'verify', verify)
    if fault == 'revoked':
        calibrate = events.audit.calibrate

        def revoke(*args):
            subscription.unlink()
            return calibrate(*args)

        monkeypatch.setattr(events.audit, 'calibrate', revoke)

    def consume():
        return events.signed(root, 'ozma-sdk', {'fixture': True}, subscription, root, repair=True)

    if fault == 'ok':
        assert consume() == consume() and path.read_text() == good
    else:
        with pytest.raises(ValueError):
            consume()
        assert path.read_text() == bad
        assert not (root / '.ozagia/edits/backups').exists()


def test_cli_preview(case, monkeypatch, capsys):
    root, path, event, bad, _ = case
    monkeypatch.setattr('sys.stdin', io.StringIO(json.dumps(event) + '\n'))
    assert cli.main(['--root', str(root), '--project', 'ozma-sdk', '--events']) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'preview'
    assert path.read_text() == bad
    with pytest.raises(ValueError, match='changed event'):
        events.handle(root, 'ozma-sdk', event, repair=True)
    path.write_text('later work')
    with pytest.raises(ValueError, match='changed preview'):
        events.handle(root, 'ozma-sdk', event)


def test_concurrent_and_restart(case):
    root, path, event, bad, good = case
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda e: events.handle(root, 'ozma-sdk', e, repair=True), [event, event]))
    final = events.handle(root, 'ozma-sdk', event, repair=True)
    assert final in results and final['status'] == 'restored_pending_tests'
    assert path.read_text() == good and (root / '.ozagia' / final['backup']).read_text() == bad
    path.write_text('later work')
    with pytest.raises(ValueError, match='changed restoration'):
        events.handle(root, 'ozma-sdk', event, repair=True)
    assert path.read_text() == 'later work'
    assert len(list((root / '.ozagia/edits/backups').iterdir())) == 1


def test_lost_ack(case, monkeypatch):
    root, path, event, _, good = case
    write = events.txn.write_source

    def crash(*args, **kwargs):
        write(*args, **kwargs)
        raise RuntimeError('lost ack')

    monkeypatch.setattr(events.txn, 'write_source', crash)
    with pytest.raises(RuntimeError):
        events.handle(root, 'ozma-sdk', event, repair=True)
    assert path.read_text() == good
    assert events.handle(root, 'ozma-sdk', event, repair=True)['status'] == 'reconcile_required'
    assert events.handle(root, 'ozma-sdk', event, repair=True, verify=True)['status'] == 'reconcile_required'


@pytest.mark.parametrize('fault', ['retry', 'pause', 'source', 'backup', 'staged', 'replay'])
def test_verified_restore(case, monkeypatch, fault):
    root, path, event, bad, good = case
    calls = []

    def verify(repo, source, guard):
        calls.append(source.sha256)
        if fault == 'retry' and len(calls) == 1:
            raise ValueError('failed tests')
        if fault == 'pause':
            (root / 'PAUSE').symlink_to('missing')
        if fault == 'source':
            path.write_text('new work')
        if fault == 'backup':
            next((repo / '.ozagia/edits/backups').iterdir()).write_text('changed')
        if fault == 'staged':
            subprocess.check_call(['git', '-C', repo, 'add', '--', path])
        return {'fixture': True}

    monkeypatch.setattr(events, 'verify_sdk', verify)

    def run():
        return events.handle(root, 'ozma-sdk', event, repair=True, verify=True)

    if fault != 'replay':
        with pytest.raises(ValueError):
            run()
    if fault in ('replay', 'retry'):
        result = run()
        assert result == run() and result['status'] == 'verified_restoration'
        assert result['acceptance'] is None and not result['dispatch_authorized']
        assert len(calls) == (2 if fault == 'retry' else 1)
        assert path.read_text() == good and (root / '.ozagia' / result['backup']).read_text() == bad
        path.write_text('later work')
        with pytest.raises(ValueError, match='changed restoration'):
            events.handle(root, 'ozma-sdk', event, repair=True, verify=False)
        with pytest.raises(ValueError):
            run()
    assert len(list((root / '.ozagia/edits/backups').iterdir())) == 1


@pytest.mark.parametrize('fault', ['STOP', 'PAUSE', 'stale', 'command', 'success', 'indirect'])
def test_refusal(case, fault):
    root, path, event, bad, _ = case
    if fault in ('STOP', 'PAUSE'):
        (root / fault).symlink_to('missing')
    elif fault == 'command':
        event['command'] = 'never'
    elif fault == 'success':
        event['exit'] = 0
    elif fault == 'indirect':
        (root / '.ozagia').symlink_to('other')
    else:
        event['head'] = '1' * 40
    with pytest.raises(ValueError):
        events.handle(root, 'ozma-sdk', event, repair=True)
    assert path.read_text() == bad


def test_preserve_edit(case):
    root, path, event, bad, _ = case
    unrelated = dict(event, signal='something-else', id='build:2')
    assert events.handle(root, 'ozma-sdk', unrelated, repair=True)['status'] == 'hold'
    assert path.read_text() == bad
    path.write_text(bad + '# user edit')
    assert events.handle(root, 'ozma-sdk', event, repair=True)['status'] == 'hold'
    assert path.read_text().endswith('# user edit')


def test_result_listener(case, monkeypatch, capsys):
    root, path, event, _, good = case
    prefix = 'test_delta_evolution.Evolution.test_'
    passed = dict(count=1, passed=[prefix + 'history_and_replanning'], skips=[], failures=0, errors=[])
    failed = dict(passed, count=2, errors=[[prefix + 'delegation', "ModuleNotFoundError: No module named 'cryptography'"]])
    unrelated = dict(failed, errors=[[prefix + 'delegation', 'private message']])
    lines = [json.dumps(dict(head=event['head'], id=str(i), result=result)) + '\n'
             for i, result in enumerate((passed, unrelated, failed))]
    monkeypatch.setattr('sys.stdin', io.StringIO(''.join(lines)))
    assert cli.main(['--root', str(root), '--project', 'ozma-sdk', '--results', '--repair']) == 0
    output = capsys.readouterr().out
    assert 'private message' not in output
    assert [json.loads(line)['status'] for line in output.splitlines()] == [
        'no_failure', 'hold', 'restored_pending_tests']
    assert path.read_text() == good
