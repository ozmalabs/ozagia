import json
from contextlib import ExitStack

import pytest

from ozagia.native_forge import Client
from ozagia.native_forge_publication import _grants, rehearsal
from ozagia.native_publication import _Bare
from ozagia.native_release import Attestations, Releases, release


def test_attestation_is_bound_to_exact_evidence(lab):
    client, publication, repo, revoked = lab
    keys = Attestations()
    ui = Releases(client, publication, attestations=keys)
    ui.submit('v1.2.3')
    assert 'sign' in ui.open('publish-tag')['reviews']
    before = repo.git('show-ref')
    revoked.add('bea')
    with pytest.raises(PermissionError):
        ui.open('sign')
    assert keys.signatures == {}
    revoked.clear()
    assert 'Verified release attestation' in str(ui.open('sign'))
    info = release(client, publication, 'v1.2.3')
    assert keys.verify(info)
    for field in ('tag', 'check', 'pack_sha256', 'commit', 'reviewers'):
        with pytest.raises(ValueError, match='mismatch'):
            keys.verify(dict(info, **{field: 'changed'}))
    keys.signatures['v1.2.3'] = bytes(64)
    with pytest.raises(ValueError, match='mismatch'):
        ui.view()
    assert repo.git('show-ref') == before


@pytest.fixture
def lab():
    with ExitStack() as stack:
        controller = rehearsal(stack)
        controller.open('publish')
        root = controller.client.root
        revoked = set()

        def allowed(who, op):
            return who not in revoked and (_grants(who, op) or (who, op) == ('host', 'release'))

        yield Client(root, 'host', authorize=allowed), controller.result, _Bare(root), revoked


def test_exact_release_reopen_and_conflict(lab):
    client, published, repo, _ = lab
    preview = release(client, published, 'v1.0.0')
    assert not preview['released'] and not repo.git('tag')
    with pytest.raises(ValueError, match='changed since preview'):
        release(client, published, 'v1.0.1', confirm=preview['tag'])
    assert not repo.git('tag')
    result = release(client, published, 'v1.0.0', confirm=preview['tag'])
    assert result['released'] and repo.head() == published['commit']
    other = Client(client.root, client.actor, authorize=client._authorize)
    assert release(other, published, 'v1.0.0', confirm=preview['tag']) == result
    assert json.loads(repo.git('cat-file', 'tag', result['tag']).split('\n\n')[1])['integration'] == published['integration']['point']
    repo.git('update-ref', 'refs/tags/v2.0.0', repo.head())
    with pytest.raises(ValueError, match='in use'):
        release(client, published, 'v2.0.0')
    assert repo.git('rev-parse', 'refs/tags/v2.0.0') == published['commit']


def test_revoked_reviewer_blocks_release(lab):
    client, published, repo, revoked = lab
    preview = release(client, published, 'v1.0.0')
    revoked.add('bea')
    with pytest.raises(PermissionError):
        release(client, published, 'v1.0.0', confirm=preview['tag'])
    assert not repo.git('tag')


def test_tag_commit_lost_reply(monkeypatch, lab):
    client, published, repo, _ = lab
    tag = release(client, published, 'v1.0.0')['tag']
    original = _Bare.git

    def lost(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if args == ('update-ref', '--no-deref', '--stdin'):
            raise TimeoutError('reply lost')
        return result

    monkeypatch.setattr(_Bare, 'git', lost)
    with pytest.raises(TimeoutError):
        release(client, published, 'v1.0.0', confirm=tag)
    assert release(client, published, 'v1.0.0')['released']
    assert release(client, published, 'v1.0.0', confirm=tag)['released']
    assert repo.git('tag') == 'v1.0.0'


def test_ref_transaction_rejects_main_race(lab, monkeypatch):
    client, published, repo, _ = lab
    tag = release(client, published, 'v1.0.0')['tag']
    original = _Bare.git

    def race(self, *args, **kwargs):
        if args == ('update-ref', '--no-deref', '--stdin'):
            repo.advance(published['commit'], published['base'])
        return original(self, *args, **kwargs)

    monkeypatch.setattr(_Bare, 'git', race)
    with pytest.raises(ValueError, match='conflict'):
        release(client, published, 'v1.0.0', confirm=tag)
    assert not repo.git('tag')
