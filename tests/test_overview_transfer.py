import subprocess
import time

import pytest

from ozagia.integrations.ozma import overview_transfer as transfer


def test_exclusive_private_ref_transfer(tmp_path):
    repo = tmp_path / 'private.git'
    controls = tmp_path / 'controls'
    controls.mkdir()
    tmp_path.chmod(0o700)
    subprocess.check_call(['git', 'init', '--bare', '--template=', '-q', repo])

    def git(*args, data=b''):
        return subprocess.check_output(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                                        *args], input=data, cwd=repo).decode().strip()

    base = git('commit-tree', git('mktree'), '-m', 'base')
    blob = git('hash-object', '-w', '--stdin', data=b'repair')
    tree = git('mktree', data=f'100644 blob {blob}\tREPO_SHAPE.md\n'.encode())
    commit = git('commit-tree', tree, '-p', base, '-m', 'repair')
    key = transfer.digest([base, commit, tree])
    epoch = time.time_ns() // 1000000

    def run(phase):
        return transfer.step(tmp_path, key, epoch, phase, base, commit, tree, controls)

    assert run('stage') == [1, commit]
    assert run('exclude') == 'excluded'
    assert run('release') == 'release'
    assert run('claim') == [2, commit]
    assert run('stale') == 'fenced'
    (controls / 'PAUSE').touch()
    with pytest.raises(PermissionError):
        run('rollback')
    assert git('rev-parse', transfer.REF) == commit
    (controls / 'PAUSE').unlink()
    assert run('rollback') == [2, base]
    assert run('restore') == [2, commit]
    assert run('finish') == 'release'
    assert run('verify') == [1, commit]
    result = transfer.audit(tmp_path, key, base, commit)
    assert result['transitions'] == 6 and result['effects'] == 3 and result['vacant']
    with pytest.raises(PermissionError):
        run('restore')
    assert transfer.audit(tmp_path, key, base, commit) == result
