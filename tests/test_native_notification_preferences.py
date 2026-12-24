import json
import os
import stat

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project, update_project
from ozagia.native_notifications import controller


@pytest.fixture
def local(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir(mode=0o700)
    state = tmp_path / 'external'
    add_project(tmp_path, 'launch', 'Private name', repo, state_dir=state)
    store = OutcomeStore(repo, state_dir=state)
    store.submit_intent('Private goal', intent_id='goal')
    store.link_project('goal', 'launch', link_id='link')
    store.record_gate('goal', 'private-gate')
    store.add_work('goal', 'Private title', work_id='task', project_ref='launch', project_link_id='link')
    work = store.read_snapshot().work['task']
    store.append_event('goal', 'project_work.blocker_recorded', {
        'work_id': 'task', 'revision_hash': work.revision_hash, 'reason': 'Private reason'})
    directory = tmp_path / 'preferences'
    directory.mkdir(mode=0o700)
    return directory


def notices(view):
    return [row for row in view['rows'] if row['id'].startswith('notice:')]


def test_subscriptions_are_session_only_by_default(tmp_path, local):
    inbox = controller(tmp_path, 'launch')
    view = inbox.view()
    assert [r['id'] for r in view['rows'][:2]] == ['refresh', 'filter']
    blocker, gate = notices(view)
    assert inbox.open('category:gates') == view
    menu = inbox.open('subscriptions')
    assert inbox.open('category:unknown') == menu
    assert 'Subscribe · Gates' in str(inbox.open('category:gates'))
    assert notices(inbox.back()) == [blocker]
    assert notices(inbox.open(gate['id'])) == [blocker]
    assert inbox.back() is None
    assert controller(tmp_path, 'launch').view() == view
    assert not list(local.iterdir())


def test_restart_redaction_and_no_project_writes(tmp_path, local):
    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file() and local not in p.parents}

    before = snapshot()
    inbox = controller(tmp_path, 'launch', preferences=local)
    blocker, gate = notices(inbox.view())
    detail = inbox.open(blocker['id'])
    assert not list(local.iterdir())
    inbox.open(detail['rows'][0]['id'])
    inbox.open('subscriptions')
    inbox.open('category:blockers')
    assert notices(inbox.open('back')) == [gate]
    path, = local.iterdir()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for text in ('private', 'launch', str(tmp_path)):
        assert text not in (path.name + path.read_text()).lower()
    reopened = controller(tmp_path, 'launch', preferences=local)
    assert notices(reopened.view()) == [gate]
    reopened.open('subscriptions')
    reopened.open('category:blockers')
    assert notices(reopened.back())[0]['label'] == 'Read · Blocker recorded'
    assert notices(reopened.open('filter')) == [gate]
    assert snapshot() == before


def test_muted_categories_do_not_fill_window(tmp_path, local):
    store = OutcomeStore(tmp_path / 'repo', state_dir=tmp_path / 'external')
    inbox = controller(tmp_path, 'launch', preferences=local)
    blocker, _ = notices(inbox.view())
    inbox.open(inbox.open(blocker['id'])['rows'][0]['id'])
    for i in range(50):
        store.record_gate('goal', f'gate-{i}')
    assert '50 unread in latest 50' in inbox.view()['title']
    inbox.open('subscriptions')
    inbox.open('category:gates')
    view = inbox.back()
    assert '0 unread' in view['title']
    assert [row['label'] for row in notices(view)] == ['Read · Blocker recorded']


def test_scoped_by_registration_and_project(tmp_path, local):
    inbox = controller(tmp_path, 'launch', preferences=local)
    inbox.open('subscriptions')
    inbox.open('category:gates')
    add_project(tmp_path, 'other', 'Other', tmp_path / 'repo', state_dir=tmp_path / 'external')
    other = controller(tmp_path, 'other', preferences=local)
    assert 'Mute · Gates' in str(other.open('subscriptions'))
    other.open('category:comments')
    assert len(list(local.iterdir())) == 2
    update_project(tmp_path, 'launch', state_dir=tmp_path / 'replacement')
    assert 'unavailable' in inbox.open('category:comments')['title']
    replacement = controller(tmp_path, 'launch', preferences=local)
    assert 'Mute · Gates' in str(replacement.open('subscriptions'))


def test_stale_writers_and_directory_replacement(tmp_path, local):
    first, stale = [controller(tmp_path, 'launch', preferences=local) for _ in range(2)]
    blocker, _ = notices(stale.view())
    mark = stale.open(blocker['id'])['rows'][0]['id']
    first.open('subscriptions')
    first.open('category:gates')
    path, = local.iterdir()
    saved = path.read_bytes()
    with pytest.raises(ValueError, match='changed'):
        stale.open(mark)
    assert stale.view()['rows'][0]['id'] == mark
    stale.back()
    menu = stale.open('subscriptions')
    with pytest.raises(ValueError, match='changed'):
        stale.open('category:comments')
    assert stale.view() == menu
    assert path.read_bytes() == saved
    local.rename(tmp_path / 'old')
    local.mkdir(mode=0o700)
    path.write_bytes(saved)
    path.chmod(0o600)
    with pytest.raises(ValueError, match='changed'):
        first.open('category:comments')
    assert path.read_bytes() == saved


def test_private_directory_outside_projects(tmp_path, local):
    link = tmp_path / 'link'
    link.symlink_to(tmp_path)
    local.chmod(0o750)
    for path in (local, tmp_path / 'repo', tmp_path / 'external', tmp_path / 'missing', local.relative_to(tmp_path)):
        with pytest.raises(ValueError):
            controller(tmp_path, 'launch', preferences=path)
    local.chmod(0o700)
    with pytest.raises(ValueError):
        controller(tmp_path, 'launch', preferences=link / local.name)
    assert not list(local.iterdir())


@pytest.mark.parametrize('damage', ['public', 'symlink', 'hardlink', 'fifo', 'large', 'scope', 'muted', 'read'])
def test_unsafe_file_refused_on_load_and_save(tmp_path, local, damage):
    inbox = controller(tmp_path, 'launch', preferences=local)
    inbox.open('subscriptions')
    menu = inbox.open('category:gates')
    path, = local.iterdir()
    other = tmp_path / 'other'
    if damage == 'public':
        path.chmod(0o640)
    elif damage == 'symlink':
        path.rename(other)
        path.symlink_to(other)
    elif damage == 'hardlink':
        other.hardlink_to(path)
    elif damage == 'fifo':
        path.unlink()
        os.mkfifo(path, 0o600)
    elif damage == 'large':
        path.write_bytes(b'x' * 40000)
    else:
        doc = json.loads(path.read_bytes())
        doc[damage] = ['invalid']
        path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        controller(tmp_path, 'launch', preferences=local)
    with pytest.raises(ValueError):
        inbox.open('category:comments')
    assert inbox.view() == menu
