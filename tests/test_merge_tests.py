from hashlib import sha256
import json
import pytest
from ozagia.integrations.ozma import merge_tests as m


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "pin",
        "missing",
        "replaced",
        "wrong_head",
        "wrong_test",
        "skip",
        "changed_files",
        "public",
        "paused",
        "existing",
    ],
)
def test_merge_report_retention(tmp_path, monkeypatch, fault):
    base, head, merge = ("a" * 40, "b" * 40, "c" * 40)
    file = "tests/test_example.py"

    def report(rev):
        return dict(
            integration=dict(base=base, head=rev, ozagia_source="src/ozagia/__init__.py"),
            verification="self-check",
            independent_review=False,
            ok=True,
            status="passed",
            timed_out=False,
            exit_code=0,
            collection_errors=[],
            unsupported_files=[],
            unreported_files=[],
            reported_files=[file],
            selection=dict(
                selected_files=[file],
                changed_files=[file],
                refused=False,
                range=dict(base=base, head=rev),
            ),
            counts=dict(passed=1, skipped=0, failed=0, error=0),
            tests=[dict(nodeid=file + "::test_one", file=file, outcome="passed")],
        )

    branch = tmp_path / "branch.json"
    branch.write_text(json.dumps(report(head)))
    args = (
        tmp_path,
        dict(base_revision=base, revision=head),
        dict(merge=merge, tree="d" * 40),
        branch,
        sha256(branch.read_bytes()).hexdigest(),
        lambda: None,
    )
    raw = json.dumps(report(merge)).encode()
    pin = sha256(raw).hexdigest()
    monkeypatch.setattr(m, "execute", lambda *args: raw)
    dest = tmp_path / (pin + "-tests.json")
    if fault == "public":
        tmp_path.chmod(0o755)
    if fault == "paused":
        (tmp_path / "PAUSE").touch()
    if fault == "existing":
        dest.write_bytes(b"other")
    if fault in ("public", "paused", "existing"):
        with pytest.raises(PermissionError):
            m.verify(*args, save=tmp_path)
        assert not dest.exists() or dest.read_bytes() == b"other"
        return
    first = m.verify(*args, save=tmp_path)
    assert first["report_file"] == dest.name and first["after"] == pin and not first["reused"]
    assert dest.stat().st_mode & 0o777 == 0o600 and dest.read_bytes() == raw
    assert m.verify(*args, save=tmp_path) == first
    monkeypatch.setattr(m, "execute", lambda *args: pytest.fail("executed during replay"))
    if fault == "pin":
        pin = "0" * 64
    if fault == "missing":
        dest.unlink()
    if fault == "replaced":
        dest.write_bytes(b"other")
    if fault in ("wrong_head", "wrong_test", "skip", "changed_files"):
        bad = report(head if fault == "wrong_head" else merge)
        if fault == "wrong_test":
            bad["tests"][0]["nodeid"] += "[other]"
        if fault == "skip":
            bad["tests"][0]["outcome"] = "skipped"
        if fault == "changed_files":
            bad["selection"]["changed_files"] = []
        dest.write_text(json.dumps(bad))
        pin = sha256(dest.read_bytes()).hexdigest()
    if fault == "none":
        first.pop("report_file")
        assert m.verify(*args, replay=(dest, pin)) == dict(first, reused=True)
    else:
        with pytest.raises(OSError):
            m.verify(*args, replay=(dest, pin))


@pytest.mark.parametrize('mode',['ok','pause','scope','dirty','inventory','started','changed','approval','remote'])
def test_stage_suite_replays_exact_inventory(tmp_path,monkeypatch,mode):
    import subprocess
    from ozagia.integrations.ozma import overview_bundle
    folder=tmp_path/'suite'
    folder.mkdir(mode=0o700)
    repo=tmp_path/'stage/ozagia'
    repo.mkdir(parents=True)
    def git(*args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
                                        *args],cwd=repo).decode().strip()
    git('init','-q','--template=')
    git('commit','-qm','base','--allow-empty')
    base=git('rev-parse','HEAD')
    target=repo/overview_bundle.TARGET
    target.write_text('fixed')
    git('add','.')
    git('commit','-qm','repair')
    head=git('rev-parse','HEAD')
    git('checkout','-q','--detach',head)
    file='tests/test_example.py'
    def report(rev):
        return dict(
            integration=dict(base=base, head=rev, ozagia_source="src/ozagia/__init__.py"),
            verification="self-check",
            independent_review=False,
            ok=True,
            status="passed",
            timed_out=False,
            exit_code=0,
            collection_errors=[],
            unsupported_files=[],
            unreported_files=[],
            reported_files=[file],
            selection=dict(
                selected_files=[file],
                changed_files=[file],
                refused=False,
                range=dict(base=base, head=rev),
            ),
            counts=dict(passed=1, skipped=0, failed=0, error=0),
            tests=[dict(nodeid=file + "::test_one", file=file, outcome="passed")],
        )

    before=tmp_path/'before.json'
    before.write_text(json.dumps(report(head)))
    pin=sha256(before.read_bytes()).hexdigest()
    stage=dict(head=head,base=base,tree=git('rev-parse','HEAD^{tree}'),tests=1,
               inventory=m.inventory(report(head),base,head)['inventory'],approval=None,
               acceptance=None,dispatch_authorized=False,published=False)
    (repo/'.git/ozagia-stage.json').write_text(json.dumps(stage))
    calls=[]
    def execute(root,merged,parent,revision,check,**kw):
        check()
        assert root==repo and revision==head and kw['stage_parent']==base
        calls.append(True)
        result=report(head)
        if mode=='inventory':
            result['selection']['changed_files']=['other']
        return json.dumps(result).encode()
    monkeypatch.setattr(m,'execute',execute)
    def run():return m.staged_suite(repo,stage,before,pin,folder,lambda:None)
    if mode=='pause':
        (repo/'STOP').touch()
    if mode=='dirty':
        target.write_text('other')
    if mode=='remote':
        git('remote','add','other','file:///missing')
    if mode=='scope':
        stage['base']='a'*40
    if mode=='approval':
        stage['approval']=True
    if mode=='started':
        (folder/'started').touch()
    if mode in ('ok','changed'):
        result=run()
        if mode=='ok':
            assert run()==dict(result,reused=True) and calls==[True]
            return
        (folder/(result['after']+'-tests.json')).write_text('{}')
    with pytest.raises(PermissionError):
        run()
    assert len(calls)==int(mode in ('inventory','changed'))


@pytest.mark.parametrize('fault',['ok','interrupted','changed','capture','request','pause','extra','public'])
def test_merged_suite_restarts_without_reexecution(tmp_path,monkeypatch,fault):
    base,head,merge=[k*40 for k in 'abc']
    file='tests/test_example.py'
    def report(rev):
        return dict(
            integration=dict(base=base, head=rev, ozagia_source="src/ozagia/__init__.py"),
            verification="self-check",
            independent_review=False,
            ok=True,
            status="passed",
            timed_out=False,
            exit_code=0,
            collection_errors=[],
            unsupported_files=[],
            unreported_files=[],
            reported_files=[file],
            selection=dict(
                selected_files=[file],
                changed_files=[file],
                refused=False,
                range=dict(base=base, head=rev),
            ),
            counts=dict(passed=1, skipped=0, failed=0, error=0),
            tests=[dict(nodeid=file + "::test_one", file=file, outcome="passed")],
        )

    folder=tmp_path/'suite'
    folder.mkdir(mode=0o700)
    branch=tmp_path/'before.json'
    branch.write_text(json.dumps(report(head)))
    pin=sha256(branch.read_bytes()).hexdigest()
    plan=dict(base_revision=base,revision=head)
    merged=dict(merge=merge,tree='d'*40,capture_digest='e'*64)
    calls=[]
    def execute(*args,**kw):
        calls.append(True)
        if fault=='interrupted':
            raise TimeoutError('interrupted')
        return json.dumps(report(merge)).encode()
    monkeypatch.setattr(m,'execute',execute)
    def run():return m.retained_suite(tmp_path,plan,merged,branch,pin,lambda:None,folder)
    if fault=='interrupted':
        with pytest.raises(TimeoutError):
            run()
    else:
        first=run()
        if fault=='ok':
            assert run()==dict(first,reused=True) and calls==[True]
            return
        if fault=='changed':
            (folder/first['report_file']).write_text('{}')
        if fault=='capture':
            merged['capture_digest']='f'*64
        if fault=='request':
            (folder/'request.json').write_text('{}')
        if fault=='pause':
            (folder/'PAUSE').touch()
        if fault=='extra':
            (folder/'extra').touch()
        if fault=='public':
            folder.chmod(0o755)
    with pytest.raises(PermissionError):
        run()
    assert calls==[True]
