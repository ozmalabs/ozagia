import pytest
import json
import subprocess
from contextlib import nullcontext
from ozagia.integrations.ozma import delivery_submission as submission
from ozagia.integrations.ozma.delivery_submission import changes


@pytest.mark.parametrize('fault', ['none', 'remote', 'dirty', 'mode', 'deleted', 'pause', 'branch', 'pin'])
def test_prepare_reads_detached_staged_tree(tmp_path, monkeypatch, fault):
    scope = tmp_path / 'delivery'
    scope.mkdir(mode=0o700)
    controls = tmp_path / 'controls'
    controls.mkdir()
    stage = scope / 'operation/maintenance/stage/ozagia'
    stage.mkdir(parents=True)
    def git(*cmd):
        return subprocess.check_output(['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost.invalid',
                                        '-c', 'commit.gpgsign=false', *cmd], cwd=stage).decode().strip()
    def commit():
        git('add', '.')
        git('commit', '-q', '-m', 'test')
        return git('rev-parse', 'HEAD')
    git('init', '--template=', '-q')
    doc = stage / 'REPO_SHAPE.md'
    doc.write_text('before\n')
    test = stage / 'tests/test_case.py'
    test.parent.mkdir()
    test.write_text('before\n')
    base = commit()
    test.write_text('after\n')
    if fault == 'mode':
        test.chmod(0o755)
    if fault == 'deleted':
        test.unlink()
    source = commit()
    doc.write_text('after\n')
    head = commit()
    git('switch', '-q', '--detach', head)
    if fault == 'remote':
        git('remote', 'add', 'origin', str(tmp_path))
    if fault == 'dirty':
        doc.write_text('changed\n')
    if fault == 'pause':
        (controls / 'PAUSE').touch()
    packet = dict(base=base, source=source, head=head, tree=git('rev-parse', 'HEAD^{tree}'), tests=1, records='r')
    summary = dict(base=base, source=source, sdk='sdk', binding='binding', review_pin=submission.digest(packet))
    (scope / 'cycle.json').write_text(json.dumps(summary))
    monkeypatch.setattr(submission.delivery_review, 'proposal', lambda *args: packet)
    monkeypatch.setattr(submission.delivery_cycle, 'completed', lambda *args: summary)
    monkeypatch.setattr(submission, 'capacity_slot', lambda *args: nullcontext())
    pin = 'wrong' if fault == 'pin' else submission.digest(summary)
    args = scope, controls, tmp_path / 'lock', pin, 'dev/supervised-execution' if fault == 'branch' else 'dev/test'
    if fault == 'none':
        row = submission.prepare(*args)
        assert row['head'] == head and row['publication_authorized'] is False and row['approval'] is None
    else:
        with pytest.raises(PermissionError):
            submission.prepare(*args)


@pytest.mark.parametrize('extra', ['.github/workflows/ci.yml', 'REPO_SHAPE.md', '../tests/test_x.py',
                                   'tests/test_x.py\n', 'src/ozagia/core/memory.py', 'docs/other.md'])
def test_proposal_rejects_unrelated_changes(extra):
    paths = ['REPO_SHAPE.md', 'tests/test_delivery_submission.py', 'docs/ozma_delivery.md',
             'src/ozagia/integrations/ozma/delivery_submission.py']
    assert changes(paths) == sorted(paths)
    with pytest.raises(PermissionError):
        changes(paths + [extra])
    with pytest.raises(PermissionError):
        changes(paths[1:])
