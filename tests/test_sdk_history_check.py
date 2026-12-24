import json
import pytest
from ozagia.integrations.ozma import sdk_history_check as history


def test_only_reviewed_catalog_repair_changes_model():
    base = '7397bc64bef9321492d5c49f4bfadf282f29450d'
    tree = '950e79acc57d979088fa4bf911345a8444faf472'
    single = history.TARGET.encode() + b'\0'
    assert history.change_paths(base, tree) == single + b'tools/storage_reference.py\0'
    assert history.change_paths('a' * 40, tree) == single
    assert history.change_paths(base, 'b' * 40) == single


@pytest.mark.parametrize(
    "fault", ["ok", "tree", "extra", "pin", "branch", "gap", "repeat", "drift", "pause", "partial",
              "paired", "paired_tree", "paired_pin", "paired_repeat"]
)
def test_history(tmp_path, monkeypatch, fault):
    rows = []
    manifest = tmp_path / "history.json"
    for n in (1, 2):
        rev = str(n) * 40
        plan = dict(runs=dict(history.ci.ROLE_RUNS))
        if fault == "partial":
            plan["runs"].pop("Controller HTTP snapshot")
        (tmp_path / f"sdk-{rev[:8]}-review.json").write_text(json.dumps(plan))
        (tmp_path / f"sdk-{rev[:8]}-ci.json").write_text(json.dumps([n]))
        rows.append(
            dict(
                number=n,
                mergeCommit=dict(oid=rev),
                baseRefOid=str(n - 1) * 40,
                headRefOid="e" * 40,
                headTree="d" * 40,
                state="MERGED",
                baseRefName="main",
                review_pin=history.digest(plan),
            )
        )
    if fault == "branch":
        rows[0]["baseRefName"] = "other"
    if fault == "gap":
        rows[1]["baseRefOid"] = "3" * 40
    if fault == "pause":
        (tmp_path / "STOP").touch()
    data = dict(schema="org.ozagia.sdk-storage-history/1", rows=rows)
    if fault.startswith('paired'):
        from ozagia.integrations.ozma import sdk_branch_inventory as branch
        data['schema'] = 'org.ozagia.sdk-storage-history/2'
        for row in rows:
            n = row['number']
            row.update(headRefName='dev/example',headRefOid=str(n+3)*40,
                       branch_pin='wrong' if fault=='paired_pin' else history.digest([n]))
            (tmp_path/f'sdk{n}-premerge.json').write_text(json.dumps([n]))
        monkeypatch.setattr(branch, 'inventory', lambda capture, *args: dict(
            runs=[1 if fault=='paired_repeat' else 100+capture[0]], jobs=12, steps=122))
    manifest.write_text(json.dumps(data))

    def git(root, command, *args):
        if command == "show":
            if args[-2] == '--format=%H %P %T':
                item = rows[int(args[-1][0])-4]
                return ' '.join([args[-1], item['baseRefOid'], 'bad' if fault=='paired_tree' else item['headTree']]).encode()
            return (
                rows[int(args[-1][0]) - 1]["baseRefOid"]
                + " "
                + ("c" if fault == "tree" else "d") * 40
            ).encode()
        if command == "diff":
            return history.TARGET.encode() + b"\0" + (b"other\0" if fault == "extra" else b"")
        assert command == "ls-tree"
        return b"100644 blob abc"

    def inspect(capture, **kwargs):
        if fault == "drift":
            manifest.write_text("{}")
        return dict(verified=True, runs=[1] if fault == "repeat" else capture, jobs=7, steps=69)

    monkeypatch.setattr(history, "git", git)
    monkeypatch.setattr(history.ci, "inspect", inspect)

    def compare():
        return history.compare(
            tmp_path, manifest, "wrong" if fault == "pin" else history.digest(data)
        )

    if fault == 'paired':
        result = compare()
        assert result['steps']==382 and result['jobs']==38 and not result['live_handover']
    elif fault == "ok":
        result = compare()
        assert result["steps"] == 138 and result["approval"] is None and not result["live_handover"]
    else:
        with pytest.raises(PermissionError):
            compare()


@pytest.mark.parametrize('fault',['ok','pause','occupied','pin','drift','cross','gap','overwrite','invalid','prior'])
def test_create_only_paired_extension(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_branch_inventory as branch
    source=tmp_path/'source'
    source.mkdir()
    dest=tmp_path/'result'
    tmp_path.chmod(0o700)
    def save(name,data):
        path=source/name
        path.write_text(json.dumps(data))
        return path
    first='a'*40
    rev='b'*40
    prior=dict(number=1,ci=dict(revision=first))
    data=dict(schema='org.ozagia.sdk-storage-history/2',rows=[prior])
    manifest=save('history.json',data)
    for name in ('sdk1-premerge.json','sdk-aaaaaaaa-ci.json','sdk-aaaaaaaa-review.json'):
        save(name,[])
    plan=dict(schema='org.ozagia.sdk-ci-review/1',revision=rev,capture='c'*64,
              runs={name:i for i,name in enumerate(history.ci.ROLE_RUNS,1)})
    pr=dict(number=2,headRefOid='d'*40,headRefName='dev/work',baseRefName='main',
            baseRefOid='other' if fault=='gap' else first,state='MERGED',mergeCommit=dict(oid=rev),
            isCrossRepository=fault=='cross')
    capture=dict(plan=plan,status='review_required',approval=None,acceptance=None,dispatch_authorized=False,
                 proposed_pin=history.digest(plan),verified=False,pr=pr,branch_checks={},
                 capture=plan['capture'],run_file=plan['capture']+'-runs.json')
    proposed=save('proposed.json',capture)
    rows=save(capture['run_file'],[])
    before=save('before.json',[])
    if fault=='occupied':
        dest.mkdir()
    if fault=='pause':
        save('PAUSE',{})
    def compare(root,path,pin):
        if path==manifest:
            return dict(deliveries=[prior])
        if fault=='drift':
            rows.write_text('[1]')
        if fault=='overwrite':
            dest.mkdir(exist_ok=True)
            (dest/'saved').write_text('keep')
        return dict(deliveries=[{} if fault=='prior' else prior,pr],manifest=pin)
    monkeypatch.setattr(history,'compare',compare)
    monkeypatch.setattr(history,'git',lambda *args:b'tree')
    monkeypatch.setattr(history.ci,'inspect',lambda *args,**kw:dict(verified=fault!='invalid'))
    monkeypatch.setattr(branch,'inventory',lambda *args:{})
    def run():
        return history.extend(tmp_path,manifest,history.digest(data),proposed,
                              'bad' if fault=='pin' else history.digest(plan),before,dest,lambda:None)
    if fault=='ok':
        assert run()['manifest']==history.digest(json.loads((dest/'history.json').read_bytes()))
        assert json.loads(manifest.read_bytes())==data
    elif fault=='overwrite':
        from ozagia.core.project_backup import ProjectBackupError
        with pytest.raises(ProjectBackupError):
            run()
        assert (dest/'saved').read_text()=='keep'
    else:
        with pytest.raises((ValueError,PermissionError)):
            run()
        assert not (dest/'history.json').exists()


@pytest.mark.parametrize('fault',['ok','partial','wrong_plan','wrong_notice','pause','base','tree','head','pin','tracking','held'])
def test_relay_only_matching_review(tmp_path,monkeypatch,fault):
    from hashlib import sha256
    folder=tmp_path/'reservation'
    inbox=folder/'inbox'
    state=tmp_path/'controls'
    results=folder/'work/results'
    for d in (folder,inbox,state,folder/'operations',folder/'work',folder/'work/sdk',results):
        d.mkdir(mode=0o700)
    head='a'*40
    revision='b'*40
    plan=tmp_path/'sdk-bbbbbbbb-review.json'
    plan.write_bytes(b'{}')
    review=history.digest({})
    data=dict(schema='org.ozagia.sdk-storage-history/2',rows=[dict(review_pin=review)])
    manifest=tmp_path/'history.json'
    manifest.write_text(json.dumps(data))
    ci=dict(verified=True,revision=revision)
    last=dict(head=head,tree='tree',base='base',ci=ci,branch_checks=dict(revision=head))
    monkeypatch.setattr(history,'compare',lambda *args:dict(deliveries=[last]))
    monkeypatch.setattr(history.ci,'reconcile',lambda *a,**kw:dict(ci,review_digest=review,
        verified=fault!='held',revision='other' if fault=='tracking' else revision))
    first=results/'first.json'
    first.write_text(json.dumps(dict(padding=' '*(1024*1024),prepared=dict(candidate=head,base='x' if fault=='base' else 'base',
                                                   tree='x' if fault=='tree' else 'tree'))))
    summary=results/'comparison.json'
    summary.write_text(json.dumps(dict(status='review_required',candidate='x' if fault=='head' else head,
                     sdk=None,sdk_capture=None,first_pin=sha256(first.read_bytes()).hexdigest())))
    target=inbox/(head+'.plan.json')
    notice=inbox/(head+'.review.json')
    if fault in ('partial','wrong_plan','wrong_notice'):
        target.write_bytes(b'[]' if fault=='wrong_plan' else b'{}')
    if fault=='wrong_notice':
        notice.write_bytes(b'{}')
    if fault=='pause':
        (state/'PAUSE').touch()
    def run():
        return history.deliver(tmp_path,manifest,history.digest(data),state,folder,
                               'bad' if fault=='pin' else sha256(summary.read_bytes()).hexdigest())
    if fault in ('ok','partial'):
        assert run()['reused'] is False and target.read_bytes()==plan.read_bytes()
        stamp=notice.stat().st_mtime_ns
        assert json.loads(notice.read_bytes())==dict(candidate=head,pin=review)
        assert run()['reused'] is True and notice.stat().st_mtime_ns==stamp
    else:
        with pytest.raises(PermissionError):
            run()
        assert not notice.exists() or notice.read_bytes()==b'{}'


@pytest.mark.parametrize('fault',['present','publish','timeout','pause','replace','lock'])
def test_wait_for_atomic_paired_history(tmp_path,monkeypatch,fault):
    import shutil
    import subprocess
    import fcntl
    if not shutil.which('setpriv') or not shutil.which('inotifywait'):
        pytest.skip('Linux watcher tools')
    tmp_path.chmod(0o700)
    folder=tmp_path/'private'
    controls=tmp_path/'controls'
    lock=tmp_path/'lock'
    lock.touch()
    manifest=tmp_path/'paired/history.json'
    for d in (folder,folder/'inbox',folder/'operations',folder/'work',folder/'work/results',folder/'work/sdk',controls):
        d.mkdir()
    staged=tmp_path/'staging'
    staged.mkdir()
    (staged/'history.json').write_text('{}')
    if fault=='present':
        staged.rename(manifest.parent)
    native=subprocess.Popen
    def launch(cmd,**kw):
        proc=native(cmd,**kw)
        if 'inotifywait' in cmd and tmp_path in cmd:
            with lock.open('rb') as stream:
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if fault=='pause':
                (controls/'PAUSE').touch()
            elif fault=='replace':
                controls.rename(tmp_path/'old')
                controls.mkdir()
            elif fault=='lock':
                lock.rename(tmp_path/'old')
                lock.touch()
            elif fault=='publish':
                staged.rename(manifest.parent)
        return proc
    def deliver(*args):
        with lock.open('rb') as stream,pytest.raises(BlockingIOError):
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return args[1].read_text()
    monkeypatch.setattr(subprocess,'Popen',launch)
    monkeypatch.setattr(history,'deliver',deliver)
    def run():
        return history.await_history(tmp_path,manifest,'a'*64,controls,folder,'b'*64,lock,
                                     timeout=.2 if fault=='timeout' else 5)
    if fault in ('publish','present'):
        assert run()=='{}'
    else:
        with pytest.raises(TimeoutError if fault=='timeout' else PermissionError):
            run()
