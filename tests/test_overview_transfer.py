import subprocess
import json
from hashlib import sha256
import time

import pytest

from ozagia.integrations.ozma import overview_transfer as transfer


@pytest.mark.parametrize('fault', ['none','inventory','tree','head','base','passed','merge','ledger','absent'])
def test_transfer_readback(tmp_path,monkeypatch,fault):
    proof = dict(base='source',revision='repair',tree='tree',inventory='tests',tests=4,
                 status='matched',report_sha256='a'*64,report_file='a'*64+'-tests.json')
    key = transfer.digest(['source','repair','tree'])
    saved = dict(scope=key,revision='repair',tree='tree',ledger='original',reused=False)
    raw = json.dumps(dict(ozagia=dict(base='parent'),overview_integration=proof,overview_transfer=saved)).encode()
    report = tmp_path/'report'
    report.write_bytes(raw)
    local = dict(base='parent',head='repair',tree='tree',inventory='tests',passed=4,merge='merged',status='matched')
    merged = dict(integration='matched',passed=True,merge='merged',revision='repair',tree='tree',
                  capture_digest='capture',local_tests=local)
    if fault in local:
        local[fault]='other'
    calls=[]
    def replay(*args,replay_only):
        assert replay_only
        calls.append(True)
        return dict(saved,reused=True,ledger='changed' if fault=='ledger' else 'original')
    if fault=='absent':
        monkeypatch.setattr(transfer.overview_integration,'verify',lambda *a,**kw: proof)
    else:
        monkeypatch.setattr(transfer,'transfer',replay)
    root = tmp_path/'ozagia'
    root.mkdir()
    args = (root,tmp_path,report,sha256(raw).hexdigest(),tmp_path,lambda:None,merged)
    if fault=='none':
        assert transfer.reconcile(*args)['status']=='matched'
    else:
        with pytest.raises(PermissionError):
            transfer.reconcile(*args)
    assert bool(calls)==(fault in ('none','ledger'))
    assert not (tmp_path/('transfer-'+key)).exists()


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
    def snapshot():
        return {p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in tmp_path.glob('roles.sqlite*')}
    before=snapshot()
    assert transfer.audit(tmp_path,key,base,commit)==result and snapshot()==before
    wal=tmp_path/'roles.sqlite-wal'
    wal.write_bytes(b'pending')
    with pytest.raises(PermissionError):
        transfer.audit(tmp_path,key,base,commit)
    assert wal.read_bytes()==b'pending'


@pytest.mark.parametrize('mode',['ok','occupied','pause','wrong','changed','remote'])
def test_stage_verified_bundle_without_advancing_source(tmp_path,monkeypatch,mode):
    root,folder,controls,dest=[tmp_path/name for name in ('ozagia','bundle','controls','dest')]
    for path in (root,folder,controls,dest):
        path.mkdir(mode=0o700)
    def git(path,*args,data=b''):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                                        *args],input=data,cwd=path).decode().strip()
    git(root,'init','--template=','-q')
    base=git(root,'commit-tree',git(root,'mktree'),'-m','base')
    git(root,'checkout','-q','--detach',base)
    blob=git(root,'hash-object','-w','--stdin',data=b'repair')
    tree=git(root,'mktree',data=f'100644 blob {blob}\tREPO_SHAPE.md\n'.encode())
    head=git(root,'commit-tree',tree,'-p',base,'-m','repair')
    scope=transfer.digest([base,head,tree])
    private=folder/('transfer-'+scope)/'private.git'
    private.mkdir(parents=True)
    git(private,'init','--bare','--template=','-q')
    git(private,'fetch','-q',str(root),head+':'+transfer.REF)
    git(private,'update-ref',transfer.overview_bundle.REF,head)
    git(private,'bundle','create',str(private.parent/'repair.bundle'),transfer.overview_bundle.REF,'^'+base)
    saved=dict(scope=scope,revision=head,tree=tree,ledger='proof',effects=3,transitions=6,vacant=True)
    monkeypatch.setattr(transfer,'transfer',lambda *a,**kw:dict(saved,reused=True))
    report=folder/'first.json'
    report.write_text(json.dumps(dict(ozagia=dict(base=base),overview_transfer=saved,
                                     overview_integration=dict(base=base,inventory='suite',tests=4))))
    pin=sha256(report.read_bytes()).hexdigest()
    def run():return transfer.stage_review(root,folder,report,pin,controls,lambda:None,dest)
    if mode=='occupied':
        (dest/'keep').touch()
    if mode=='pause':
        (controls/'PAUSE').touch()
    if mode=='wrong':
        git(private,'update-ref',transfer.REF,base)
    if mode in ('occupied','pause','wrong'):
        with pytest.raises(PermissionError):
            run()
        assert not (dest/'ozagia').exists()
        return
    row=run()
    target=dest/'ozagia'
    assert row['head']==head and not row['reused'] and not row['published'] and not git(target,'remote')
    assert git(root,'rev-parse','HEAD')==base and git(target,'rev-parse','HEAD')==head
    if mode=='ok':
        assert run()==dict(row,reused=True)
        return
    if mode=='changed':
        (target/'REPO_SHAPE.md').write_text('changed')
    else:
        git(target,'remote','add','unexpected','file:///missing')
    with pytest.raises(PermissionError):
        run()
