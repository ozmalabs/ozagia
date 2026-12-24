import difflib
import fcntl
import json
from hashlib import sha256
import os
import subprocess

import pytest

from ozagia.integrations.ozma import overview_bundle as bundle
from ozagia.integrations.ozma import overview_integration as integration


@pytest.mark.parametrize('fault', ['none', 'conflict', 'link', 'public', 'busy', 'pause', 'stop',
                                   'rollback', 'tree', 'product', 'dirty', 'inside', 'current'])
def test_private_repair_export(tmp_path, monkeypatch, fault):
    root = tmp_path/'ozagia'
    root.mkdir()
    dest = tmp_path/'export'
    dest.mkdir(mode=0o700)

    def git(*args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                                        '-c','core.hooksPath=/dev/null',*args], cwd=root).decode().strip()

    git('init','-q','--template=')
    git('commit', '--allow-empty', '-qm', 'ancestor')
    ancestor = git('rev-parse', 'HEAD')
    path = root/bundle.TARGET
    path.write_bytes(b'old\n')
    git('add', bundle.TARGET)
    git('commit','-qm','initial')
    base = git('rev-parse','HEAD')
    path.write_bytes(b'new\n')
    git('add', bundle.TARGET)
    tree = git('write-tree')
    git('restore','--source=HEAD','--staged','--worktree',bundle.TARGET)
    product = sha256(b'new\n').hexdigest()
    patch = ''.join(difflib.unified_diff(['old\n'],['new\n'],'a/'+bundle.TARGET,'b/'+bundle.TARGET))
    preview = dict(status='current' if fault=='current' else 'review_required', attempts=1,
                   revision=base,file=bundle.TARGET,base=sha256(b'old\n').hexdigest(),product=product,diff=patch)
    monkeypatch.setattr(bundle.overview_repair, 'proposal', lambda *a,**kw: preview)
    check = dict(status='verified',rollback='failed' if fault=='rollback' else 'restored',
                 candidate_tree='0'*40 if fault=='tree' else tree,product='wrong' if fault=='product' else product,
                 cases=list(bundle.overview_verifier.CASES),baseline_failures=2,candidate_passes=2)
    file = dest/f'{base}-{product}.bundle'
    if fault=='inside':
        dest = root
    if fault=='conflict':
        file.write_bytes(b'occupied')
    if fault=='link':
        file.symlink_to(path)
    if fault=='public':
        dest.chmod(0o755)
    if fault=='stop':
        (root/'STOP').touch()
    if fault=='pause':
        (dest/'PAUSE').touch()
    if fault=='dirty':
        (root/'extra').touch()

    def run():
        return bundle.export(root, base, dest, lambda: None, rehearsal=check)

    fd = os.open(dest, os.O_DIRECTORY)
    try:
        if fault=='busy':
            fcntl.flock(fd, fcntl.LOCK_EX)
        if fault=='none':
            row = run()
            assert row['tree']==tree and not row['published'] and not row['reused']
            stamp = file.stat()
            assert run()==dict(row,reused=True)
            assert file.stat().st_ino==stamp.st_ino and file.stat().st_mtime_ns==stamp.st_mtime_ns
            assert git('bundle','list-heads',str(file)).split()==[row['revision'],bundle.REF]
            verify_integration(root, dest, ancestor, preview, row, monkeypatch)
        elif fault=='current':
            assert run()==preview and not file.exists()
        else:
            with pytest.raises((PermissionError,BlockingIOError)):
                run()
            if fault=='conflict':
                assert file.read_bytes()==b'occupied'
            elif fault!='link':
                assert not file.exists()
        assert git('rev-parse','HEAD')==base and path.read_bytes()==b'old\n'
    finally:
        os.close(fd)


def verify_integration(root, dest, ancestor, preview, repair, monkeypatch):
    report = dest.parent / 'self-check.json'
    summary = dict(inventory='inventory', total=1, selected=['test.py'], reported=['test.py'])
    result = dict(summary, base=ancestor, revision=preview['revision'], overview=preview,
                  overview_bundle=repair, overview_verification=repair['rehearsal'],
                  counts=dict(passed=1, failed=0, skipped=0, error=0), unreported=[], skipped=[])
    report.write_text(json.dumps(dict(ozagia=result)))
    pin = sha256(report.read_bytes()).hexdigest()
    args = (root, report, pin, dest, lambda: None)
    original = subprocess.check_output
    calls = []

    def check(cmd, **kwargs):
        if 'ozagia.check' in cmd:
            calls.append(cmd)
            return b'{"test":true}'
        return original(cmd, **kwargs)

    def inventory(data, base, head):
        assert data == {'test': True} and base == ancestor and head == repair['revision']
        return summary

    monkeypatch.setattr(subprocess, 'check_output', check)
    monkeypatch.setattr(integration.merge_tests, 'inventory', inventory)
    first = integration.verify(*args)
    assert not first['reused'] and not first['published'] and first['tests'] == 1
    replay = (dest / first['report_file'], first['report_sha256'])
    assert integration.verify(*args, replay=replay) == dict(first, reused=True)
    with pytest.raises(PermissionError):
        integration.verify(*args, replay=(replay[0], '0' * 64))
    with pytest.raises(PermissionError):
        integration.verify(root, report, '0' * 64, dest, lambda: None)
    (dest / 'PAUSE').touch()
    with pytest.raises(PermissionError):
        integration.verify(*args)
    assert len(calls) == 1


@pytest.mark.parametrize('fault', ['none', 'interrupted', 'changed', 'paused', 'route', 'skip'])
def test_watched_overview_reservation(tmp_path, monkeypatch, fault):
    folder = tmp_path / 'bundle'
    folder.mkdir(mode=0o700)
    event = dict(ozagia=dict(base='a'*40, revision='b'*40, inventory='c'*64, skipped=[],
                            overview_bundle=dict(status='review_required', sha256='d'*64)))
    calls = []
    pin = 'e' * 64

    def verify(root, report, checksum, dest, checkpoint, *, replay):
        checkpoint()
        assert sha256(report.read_bytes()).hexdigest() == checksum
        calls.append(replay)
        if fault == 'interrupted':
            raise TimeoutError()
        return dict(report_sha256=pin, reused=replay is not None)

    monkeypatch.setattr(integration, 'verify', verify)
    args = (tmp_path / 'ozagia', event, folder, lambda: None)
    if fault in ('route', 'skip'):
        event['ozagia']['skipped'] = [integration.ROUTE if fault == 'route' else 'other']
        with pytest.raises(PermissionError):
            integration.follow(*args)
        assert not calls and not list(folder.iterdir())
        return
    if fault == 'interrupted':
        with pytest.raises(TimeoutError):
            integration.follow(*args)
    else:
        assert not integration.follow(*args)['reused']
    if fault == 'changed':
        marker, = folder.glob('*.integration.json')
        marker.write_text('invalid')
    if fault == 'paused':
        (folder / 'PAUSE').touch()
    if fault == 'none':
        assert integration.follow(*args, route_manifest=tmp_path/'unused.toml')['reused']
        assert calls == [None, (folder / (pin + '-tests.json'), pin)]
    else:
        with pytest.raises(PermissionError):
            integration.follow(*args)
        assert calls == [None]
