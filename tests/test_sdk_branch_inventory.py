import pytest

from ozagia.integrations.ozma import sdk_branch_inventory as branch


@pytest.mark.parametrize('fault', ['none', 'merge', 'parent', 'tree', 'files'])
def test_snapshot_provider_requires_exact_merge(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_os, sdk_premerge
    rev = '1b2a03ff7bb1cbb579761e2cf21c21a42157cf26'
    base = 'c0c8636cd927a49347de0bc691f25a369d14a201'
    tree = 'a76a4ac44c07f49d8744c309706c71b333cb05b5'
    head = '4476d531bc751d4cc18937d6592dc0d2bdc76a9d'
    paths = sdk_premerge.reviewed_paths(base, head, tree, 'decoded-snapshot')
    with pytest.raises(PermissionError):
        sdk_premerge.reviewed_paths(base, head, tree, 'web-subject')
    row = [rev, base, tree]
    if fault in ('merge', 'parent', 'tree'):
        row[['merge', 'parent', 'tree'].index(fault)] = '0' * 40
    if fault == 'files':
        paths += b'other\0'
    monkeypatch.setattr(sdk_os.leases.delivery, 'original', lambda path, cmd, *args:
                        ' '.join(row).encode() if cmd == 'show' else paths)
    if fault == 'none':
        assert sdk_os.provider_archive(tmp_path, rev) == sdk_os.CURSOR_ARCHIVE
    else:
        with pytest.raises(PermissionError):
            sdk_os.provider_archive(tmp_path, rev)


def test_web_subject_profile_is_separate():
    from ozagia.integrations.ozma.sdk_premerge import reviewed_paths
    pins = ('1052cb7241d7934eb8a0612f1c85417f9ffd4aac', 'da66098f46f1144d684844269a2c2fc3c39daac1',
            'babe157d2958a1555ec1cec58bd30b0c57b5ee73')
    assert reviewed_paths(*pins, 'web-subject') == b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/ozagia.rs\0'
    for profile in (True, 'unknown'):
        with pytest.raises(PermissionError):
            reviewed_paths(*pins, profile)
    for index in range(3):
        changed = list(pins)
        changed[index] = '0' * 40
        with pytest.raises(PermissionError):
            reviewed_paths(*changed, 'web-subject')


def test_interaction_capture_requires_explicit_profile_and_exact_change():
    from ozagia.integrations.ozma import sdk_premerge as capture
    pins = ['cd8ac6cdf83321c35fdd50e0b4814a4b1fc162cb', '0405f4c70e772e468f4c56bac903be5e5575c40b',
            '5c10fa3d7f38001853c041c062e4e96e55074894']
    assert capture.reviewed_paths(*pins, False) == capture.TARGET.encode() + b'\0'
    assert capture.reviewed_paths(*pins, True) == b'rust/ozma-interaction/src/lib.rs\0rust/ozma-interaction/tests/hosts.rs\0'
    for index in range(3):
        changed = pins.copy()
        changed[index] = 'a' * 40
        with pytest.raises(PermissionError):
            capture.reviewed_paths(*changed, True)


@pytest.mark.parametrize('fault',['release','STOP','PAUSE'])
def test_capture_capacity_events(tmp_path,monkeypatch,fault):
    import shutil
    from ozagia.integrations.ozma import sdk_premerge as capture
    if not shutil.which('inotifywait') or not shutil.which('setpriv'):
        pytest.skip('Linux watcher tools')
    lock=tmp_path/'capacity'
    lock.touch()
    launch=capture.subprocess.Popen
    with lock.open('rb') as other:
        capture.fcntl.flock(other,capture.fcntl.LOCK_EX)
        def start(cmd,**kwargs):
            proc=launch(cmd,**kwargs)
            if '/usr/bin/flock' in cmd:
                if fault=='release':
                    capture.fcntl.flock(other,capture.fcntl.LOCK_UN)
                else:
                    (tmp_path/fault).touch()
            return proc
        monkeypatch.setattr(capture.subprocess,'Popen',start)
        slot=capture.capacity_slot(lock,tmp_path,tmp_path,True)
        if fault=='release':
            with slot:
                with pytest.raises(BlockingIOError):
                    capture.fcntl.flock(other,capture.fcntl.LOCK_EX|capture.fcntl.LOCK_NB)
        else:
            with pytest.raises(PermissionError),slot:
                pytest.fail('unexpected admission')


@pytest.mark.parametrize('fault',['none','busy','changed','pause','public'])
def test_retained_capture(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_premerge as capture
    lock=tmp_path/'heavy.lock'
    lock.touch()
    folder=tmp_path/'capture'
    folder.mkdir(mode=0o700)
    rows=[dict(run=1)]
    def collect(**kwargs):
        if fault=='pause':
            (tmp_path/'PAUSE').touch()
        return dict(rows=rows,capture=capture.digest(rows))
    monkeypatch.setattr(capture,'capture',collect)
    def run():
        return capture.retain(folder,lock,controls=tmp_path)
    if fault=='busy':
        with lock.open('rb') as fd:
            capture.fcntl.flock(fd,capture.fcntl.LOCK_EX)
            with pytest.raises(BlockingIOError):
                run()
    elif fault=='pause':
        with pytest.raises(PermissionError):
            run()
        assert not list(folder.iterdir())
    else:
        result=run()
        assert 'rows' not in result
        path=folder/result['run_file']
        before=path.stat()
        if fault=='none':
            assert run()==result and path.stat().st_ino==before.st_ino
            assert not before.st_mode & 0o077
        else:
            if fault=='public':
                folder.chmod(0o755)
            else:
                path.write_bytes(b'[]')
            with pytest.raises(PermissionError):
                run()


@pytest.mark.parametrize('fault',['none','fork','pending','head','duplicate','missing','changed','STOP','PAUSE','path'])
def test_live_capture_guards(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_premerge as capture
    base,head,tree = [c*40 for c in 'abc']
    views=[]
    def github(*args):
        if args[0]=='pr':
            return dict(number=65,headRefName='dev/check',baseRefName='main',baseRefOid=base,
                        headRefOid=base if fault=='head' else head,isCrossRepository=fault=='fork',
                        state='MERGED' if views and fault=='changed' else 'OPEN',
                        mergeStateStatus='UNSTABLE' if fault=='pending' else 'CLEAN')
        if args[1]=='list':
            return [dict(databaseId=1 if fault=='duplicate' else i) for i in range(1,4 if fault=='missing' else 5)]
        views.append(int(args[2]))
        if fault in ('STOP','PAUSE'):
            (tmp_path/fault).touch()
        return dict(databaseId=views[-1])

    def git(root,cmd,*args):
        if cmd=='show':
            return ' '.join([head,base,tree]).encode()
        return b'changed' if fault=='path' else capture.TARGET.encode()+b'\0'

    monkeypatch.setattr(capture,'github',github)
    monkeypatch.setattr(capture,'git',git)
    monkeypatch.setattr(capture,'inventory',lambda *args:dict(steps=122))
    args=(tmp_path,65,base,head,tree,tmp_path)
    if fault=='none':
        result=capture.capture(*args)
        assert views==[1,2,3,4] and result['capture']==capture.digest(result['rows'])
        assert result['approval'] is None and not result['dispatch_authorized']
    else:
        with pytest.raises(PermissionError):
            capture.capture(*args)


@pytest.mark.parametrize('fault',['none','pin','pending','tree','changed','overlap'])
def test_proposed_main_plan(tmp_path,monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_premerge as capture
    base,head,tree,merge = [c*40 for c in 'abcd']
    prior=[dict(databaseId=1)]
    seen=[]
    def github(*args):
        if args[0]=='pr':
            return dict(number=65,headRefName='dev/check',baseRefName='main',baseRefOid=base,
                        headRefOid=head,isCrossRepository=False,state='MERGED',mergeCommit=dict(oid=merge))
        return dict(databaseId=int(args[2]))

    def git(root,cmd,*args):
        if cmd=='show':
            return ' '.join([args[-1],base,head if fault=='tree' and args[-1]==merge else tree]).encode()
        return capture.TARGET.encode()+b'\0'

    def discover(revision,guard):
        guard()
        seen.append(revision)
        start=1 if fault=='overlap' else 100 if fault=='changed' and len(seen)>1 else 10
        return dict(status='held' if fault=='pending' else 'review_required',
                    runs={name:i for i,name in enumerate(capture.sdk_tracking_ci.ROLE_RUNS,start)})

    monkeypatch.setattr(capture,'github',github)
    monkeypatch.setattr(capture,'git',git)
    monkeypatch.setattr(capture,'inventory',lambda *args:dict(runs=[1]))
    monkeypatch.setattr(capture.sdk_tracking_ci,'discover_revision',discover)
    args=(tmp_path,65,base,head,tree,tmp_path)
    opts=dict(merged=merge,before=(prior,'bad' if fault=='pin' else capture.digest(prior)))
    if fault=='none':
        result=capture.capture(*args,**opts)
        assert result['proposed_pin']==capture.digest(result['plan']) and seen==[merge,merge]
        assert result['status']=='review_required' and not result['verified']
    else:
        with pytest.raises(PermissionError):
            capture.capture(*args,**opts)


@pytest.mark.parametrize('fault', ['none','run','job','revision','attempt','workflow','event',
                                    'branch','missing','skip','rename','url'])
def test_paired_inventory(monkeypatch, fault):
    revision, name = 'a'*40, 'dev/example'
    ok = dict(status='completed', conclusion='success')
    rows = []
    for event in ('push','pull_request'):
        for workflow in ('Protocol compatibility','Core draft conformance'):
            number = len(rows)+1
            url = f'https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}'
            wid, _, expected = branch.WORKFLOWS[workflow]
            jobs = []
            for i,(job,count) in enumerate(expected.items()):
                key = number*10+i
                steps = [dict(**ok, number=n+1, name='step') for n in range(count)]
                monkeypatch.setitem(branch.STEPS, job, branch._digest([[s['number'],s['name']] for s in steps]))
                jobs.append(dict(**ok,name=job,databaseId=key,url=f'{url}/job/{key}',steps=steps))
            rows.append(dict(**ok, name=workflow, event=event, headSha=revision, headBranch=name,
                             url=url, databaseId=number, workflowDatabaseId=wid, jobs=jobs, attempt=1))
    if fault == 'none':
        result = branch.inventory(rows,revision,name)
        assert result['steps']==122 and result['jobs']==12 and result['runs']==[1,2,3,4]
        return
    row = rows[-1]
    if fault=='job':
        row['jobs'][0].update(databaseId=10,url=row['url']+'/job/10')
    elif fault=='missing':
        row['jobs'].pop()
    elif fault in ('skip','rename'):
        row['jobs'][0]['steps'][0].update({'conclusion':'skipped'} if fault=='skip' else {'name':'changed'})
    else:
        row.update(dict(run={'databaseId':1},revision={'headSha':'b'*40},attempt={'attempt':True},
                        workflow={'workflowDatabaseId':3},event={'event':'push'},
                        branch={'headBranch':'main'},url={'url':'other'})[fault])
    with pytest.raises(PermissionError):
        branch.inventory(rows, revision, name)


@pytest.mark.parametrize('paused',[False,True])
def test_capacity_timeout_distinct_from_stop(tmp_path,monkeypatch,paused):
    import shutil
    from contextlib import contextmanager
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_premerge as capture, sdk_events
    if not shutil.which('inotifywait') or not shutil.which('setpriv'):
        pytest.skip('Linux watcher tools')
    lock=tmp_path/'capacity'
    lock.touch()
    ticks=iter([10,11,311])
    monkeypatch.setattr(capture,'time',SimpleNamespace(monotonic=lambda:next(ticks)))
    @contextmanager
    def timeout(binding,stream,*,deadline):
        assert deadline==310
        if paused:
            (tmp_path/'PAUSE').touch()
        yield False
    monkeypatch.setattr(sdk_events,'_capacity',timeout)
    with pytest.raises(PermissionError if paused else TimeoutError),capture.capacity_slot(lock,tmp_path,tmp_path,True):
        pytest.fail('admitted after deadline')
