from hashlib import sha256
from time import time

import pytest

from ozagia.core.access import Grants, NOBODY
from ozagia.core.agent_bridge import PROTOCOL, RunBridge, local_actor
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.native_sessions import demo_view, session_view


SID = '1' * 32
OTHER = '2' * 32
PAYLOAD = dict(request='Check parser', idempotency_key='original-attempt')


@pytest.fixture
def service(tmp_path, monkeypatch):
    bridge = RunBridge(tmp_path, tmp_path / 'unused')
    projects = (ProjectRegistration('p', 'Atlas', tmp_path),)
    actor = local_actor(Grants({'p': 'contributor'}))
    identity = dict(issuer=actor.issuer, subject=actor.subject)
    turn = dict(**identity, key=sha256(b'original-attempt').hexdigest(), requested=None,
                sha256=sha256(b'Check parser').hexdigest(), at=int(time() * 1000), turn_id='t1')
    sessions = {SID: dict(**identity, project_id='p', turns=[turn]),
                OTHER: dict(issuer='another', subject='bob', project_id='p', turns=[])}
    monkeypatch.setattr(bridge.map, 'read', lambda: {'sessions': sessions})
    calls = []
    status = dict(ok=True, root=str(tmp_path), protocol=PROTOCOL, features=['turn_id', 'list'], active_session=SID)
    record = dict(ok=True, state='running', turns=[dict(turn_id='t1')],
                  messages=[['user', 'Check parser'], ['assistant', 'Tool denied · /home/alice/file']],
                  activity={'a': ['worker', ['child', 'Check grammar', 'Held', 'private']]})

    def rpc(op, **kwargs):
        calls.append(op)
        if op == 'status':
            return status
        if op == 'list':
            return dict(ok=True, sessions=[dict(session=SID, state='running', title='Check parser'),
                                           dict(session=OTHER, state='finished', title='Private')])
        assert op == 'session' and kwargs == {'session': SID}
        return record

    monkeypatch.setattr(bridge, '_rpc', rpc)

    def read(who=actor, project='p', **kwargs):
        return session_view(bridge, who, projects, project=project, **kwargs)

    return read, calls, status, record


def test_inbox_revoke_and_workers(service):
    read, calls, status, record = service
    assert len({r['id'] for r in demo_view()['rows']}) == 20
    assert [r['id'] for r in read(query='PARSER')['rows']] == [SID]
    assert not read(query='Private')['rows']
    history = read(session=SID)
    assert 'Tool denied' in str(history) and 'Held' in str(history) and '/home' not in str(history)
    calls.clear()
    assert not read(session=OTHER)['rows']
    assert not read(local_actor(NOBODY), session=SID)['rows']
    assert not read(local_actor(Grants({'p': 'viewer'})), session=SID)['rows']
    assert not read(local_actor(), project='other')['rows']
    assert not calls


def test_disconnect_and_recovery(service):
    read, calls, status, record = service
    # The default start policy requires owner access even for lookup.
    assert not read(original=PAYLOAD)['rows']
    owner = local_actor()
    status['ok'] = False
    assert not read(owner, original=PAYLOAD)['rows']
    status.update(ok=True, active_session=None)
    for _ in range(2):
        history = read(owner, original=PAYLOAD)
        assert 'accepted' in history['title'] and history['rows'][0]['label'] == 'interrupted'
        assert 'original-attempt' not in str(history)
    assert not read(owner, original=dict(PAYLOAD, request='Different'))['rows']
    record['turns'] = [dict(turn_id='t2')]
    assert 'unknown' in read(owner, original=PAYLOAD)['title']
    assert set(calls) == {'status', 'session'}


def test_worker_lifecycle_is_observed_only(service):
    read, calls, status, record = service
    assert 'Held' in str(read(session=SID))
    record['activity']['a'][1][2] = 'Cancelled'
    record['messages'].append(['assistant', 'Handed off to maintainer'])
    record['state'] = 'finished'
    status['active_session'] = None
    history = read(session=SID)
    assert 'Cancelled' in str(history) and 'Handed off' in str(history)
    assert history['rows'][0]['label'] == 'finished'
    assert calls == ['status', 'session'] * 2
