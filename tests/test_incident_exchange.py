import json
import os
import subprocess

import pytest

from ozagia.integrations.ozma import incident_exchange as exchange
from ozagia.integrations.ozma._delta.delta_events import record_failure
from ozagia.integrations.ozma._delta.delta_ledger import Ledger


def test_delivery_and_independent_replay(tmp_path, capsys):
    ed = pytest.importorskip('cryptography.hazmat.primitives.asymmetric.ed25519')
    repo = tmp_path / 'source'
    inbox = tmp_path / 'inbox'
    state = tmp_path / 'reviewer'
    for path in (repo, inbox, state):
        path.mkdir(mode=0o700)

    def git(*args):
        return subprocess.check_output(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.org',
                                        *args], cwd=repo, text=True).strip()

    git('init', '-q')

    def commit(text):
        (repo / 'check.py').write_text(text)
        git('add', 'check.py')
        git('commit', '-qm', 'fixture')
        return git('rev-parse', 'HEAD')

    base = commit('broken')
    good = commit('fixed')
    other = commit('unknown')
    key = ed.Ed25519PrivateKey.generate()
    secret = tmp_path / 'signing-key'
    secret.write_bytes(key.private_bytes_raw())
    secret.chmod(0o600)
    ledger = Ledger(tmp_path / 'incidents.sqlite3')
    point = record_failure(ledger, 'scope', project='project', head=base, signal='work', exit_code=20)
    cfg = tmp_path / 'config'
    cfg.write_text(json.dumps(dict(state=str(tmp_path), point=point, inbox=str(inbox), signer='runner',
                                   private_key=str(secret))))
    cfg.chmod(0o600)
    for _ in range(2):
        exchange.main(['deliver', str(cfg)])
    capsys.readouterr()
    path, = inbox.iterdir()
    event = json.loads(path.read_bytes())
    rule = dict(id='file', version=1, dimension='content', incident=point, path='check.py',
                question='Known file?', condition='Matches pinned good file', bad=base, good=good)
    config = dict(state=str(state), root=str(repo), reviewer=f'uid:{os.getuid()}', author='uid:other',
                  project='project', scope='scope', signal='work', signer='runner', head=good, criterion=rule,
                  event=str(path), public_key=key.public_key().public_bytes_raw().hex())
    cfg.write_text(json.dumps(config))
    for _ in range(2):
        exchange.main(['review', str(cfg)])
    a, b = map(json.loads, capsys.readouterr().out.splitlines())
    assert a == b and a['packet']['approval'] is None
    assert a['packet']['before']['outcome'] == 'fail' and a['packet']['after']['outcome'] == 'pass'
    assert exchange.review(event, dict(config, head=other), key.public_key())['packet']['after']['outcome'] == 'hold'
    for change in ({'author': config['reviewer']}, {'reviewer': 'fake'}, {'scope': 'wrong'}):
        with pytest.raises(PermissionError):
            exchange.review(event, dict(config, **change), key.public_key())
    path.unlink()
    path.write_text('{}')
    with pytest.raises(ValueError, match='Conflicting'):
        exchange.deliver(tmp_path, point, inbox=inbox, signer='runner', private_key=key)
