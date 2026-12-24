"""N7: exercise the publisher only against disposable file:// Git repositories."""
import pytest

from ozagia.integrations.ozma._delta.ozmapack_git import Package, capture, git, publish, snapshot
from ozagia.integrations.ozma.pack import _diff


def test_compare_with_git_and_reconcile_publication(tmp_path, monkeypatch):
    for key, value in {
        'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_ALLOW_PROTOCOL': 'file',
        'GIT_AUTHOR_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
        'GIT_COMMITTER_NAME': 'Fixture', 'GIT_COMMITTER_EMAIL': 'test@example.invalid',
    }.items():
        monkeypatch.setenv(key, value)
    repo = tmp_path / 'repo'
    bare = tmp_path / 'remote.git'
    repo.mkdir()
    git(repo, 'init', '-qb', 'main')
    git(repo, 'init', '--bare', '-qb', 'main', bare)
    git(repo, 'remote', 'add', 'origin', bare)
    for name in ['update', 'remove']:
        (repo / name).write_text('base')
    git(repo, 'add', '.')
    git(repo, 'commit', '-qm', 'base')
    git(repo, 'push', '-q', 'origin', 'main')

    for attempt in ('conflict', 'fresh'):
        image = tmp_path / f'{attempt}.ozma'
        snapshot(repo, image)
        expected = git(repo, 'rev-parse', 'HEAD').decode().strip()
        work = tmp_path / 'candidate'
        work.mkdir(exist_ok=True)
        for name in ['update', 'add']:
            (work / name).write_text('candidate')
        with Package.open(image, writable=True) as package:
            base = package.head
            changes = (package, base, ['update', 'add'], ['remove'], lambda name: (work / name).open('rb'))
            capture(*changes, review=capture(*changes)['review'])
            point = package.head
            args = (package, point, repo, 'origin', 'main', expected, 'reviewed')
            preview = publish(*args)
            assert not preview['applied']
            if attempt == 'conflict':
                (repo / 'concurrent').write_text('external')
                git(repo, 'add', '.')
                git(repo, 'commit', '-qm', 'external')
                git(repo, 'push', '-q', 'origin', 'main')
                with pytest.raises(ValueError, match='stale remote'):
                    publish(*args, review=preview['review'])
                assert git(bare, 'rev-parse', 'main') == git(repo, 'rev-parse', 'HEAD')
                assert package.head == point
                continue
            publish(*args, review=preview['review'])  # discard the response
            assert git(bare, 'rev-parse', 'main^{tree}').decode().strip() == preview['tree']
            assert git(bare, 'rev-parse', 'main^').decode().strip() == expected
            assert point in git(bare, 'log', '-1', '--format=%B').decode()
            assert git(bare, 'rev-list', '--count', expected + '..main') == b'1\n'
            assert git(repo, 'status', '--porcelain') == b''
            labels = {'A': 'added', 'D': 'removed', 'M': 'modified'}
            git_diff = git(bare, 'diff', '--no-renames', '--name-status', expected, 'main').decode()
            expected_rows = {f'file:{name}': labels[action] for action, name in
                             (line.split('\t') for line in git_diff.splitlines())}
            assert {r['resource_id']: r['change'] for r in _diff(package, base, point)} == expected_rows
