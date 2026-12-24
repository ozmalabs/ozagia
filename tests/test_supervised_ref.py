import json
import shutil
import subprocess
import pytest
from ozagia.integrations.ozma import supervised_ref as ref


@pytest.mark.skipif(
    not all(shutil.which(cmd) for cmd in ("setpriv", "inotifywait")),
    reason="Linux event tools required",
)
@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "wrong_base",
        "tree",
        "pause",
        "changed",
        "busy",
        "wait",
        "wait_stop",
        "wait_pause",
        "remote",
        "follow",
        "packed",
        "packed_follow",
        "held",
        "early",
        "pause_after",
        "tests",
        "tests_held",
        "moved_during_tests",
    ],
)
def test_ref_rechecks_local_and_hosted(tmp_path, monkeypatch, fault):
    root = tmp_path / "observer"
    root.mkdir()
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return (
            subprocess.check_output(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                cwd=root,
                input=b"",
            )
            .decode()
            .strip()
        )

    git("init", "-q")
    git("remote", "add", "origin", "https://github.com/ozmalabs/ozagia.git")
    tree = git("mktree")
    base = git("commit-tree", tree, "-m", "base")
    head = git("commit-tree", tree, "-p", base, "-m", "reviewed")
    if fault == "tree":
        (root / "file").write_text("extra")
        git("add", "file")
        tree = git("write-tree")
    merge = git("commit-tree", tree, "-p", base, "-p", head, "-m", "integration")
    follow = fault in ("follow", "held", "early", "pause_after", "packed_follow")
    git("update-ref", ref.REF, base if follow else merge)
    if fault.startswith('packed'):
        git('pack-refs', '--all')
        folder = (root / '.git' / ref.REF).parent
        while folder.name != 'refs':
            if folder.exists():
                folder.rmdir()
            folder = folder.parent
        assert not (folder / 'remotes').exists()
    plan = dict(
        base_branch="dev/supervised-execution",
        base_revision=head if fault == "wrong_base" else base,
        revision=head,
    )
    path = tmp_path / "plan"
    path.write_text(json.dumps(plan))
    lock = tmp_path / "lock"
    lock.touch()

    def hosted(*a, checkpoint, **kw):
        if kw.get("save"):
            if fault == "early":
                git("update-ref", ref.REF, merge)
            checkpoint()
            return dict(
                ready_for_review=fault != "held",
                run_file="saved-run",
                jobs_file="saved-jobs",
                capture_digest="digest",
            )
        if follow:
            assert kw["merged"] == (tmp_path / "saved-run", tmp_path / "saved-jobs", "digest")
        if fault == "changed":
            git("update-ref", ref.REF, base)
        checkpoint()
        return dict(merge=base if fault == "remote" else merge, tree=tree)

    monkeypatch.setattr(ref, "hosted", hosted)
    from ozagia.integrations.ozma import merge_tests

    def verify(repo, reviewed, merged, path, pin, checkpoint):
        assert repo == root and reviewed == plan and merged["merge"] == merge
        assert (path, pin) == ("report", "pin")
        checkpoint()
        if fault == "tests_held":
            raise PermissionError()
        if fault == "moved_during_tests":
            git("update-ref", ref.REF, base)
        return dict(status="matched")

    monkeypatch.setattr(merge_tests, "verify", verify)
    if fault == "pause":
        (root / "PAUSE").touch()
    with lock.open("rb") as busy:
        if fault.startswith("wait"):
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX)
            start = subprocess.Popen

            def launch(*args, **kwargs):
                proc = start(*args, **kwargs)
                if "/usr/bin/flock" in args[0]:
                    if fault == "wait":
                        ref.fcntl.flock(busy, ref.fcntl.LOCK_UN)
                    else:
                        (tmp_path / fault.split("_")[1].upper()).touch()
                return proc

            monkeypatch.setattr(subprocess, "Popen", launch)
        if fault == "busy":
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX)

        def captured(row):
            assert row["ready_for_review"]
            ref.fcntl.flock(busy, ref.fcntl.LOCK_EX | ref.fcntl.LOCK_NB)
            ref.fcntl.flock(busy, ref.fcntl.LOCK_UN)
            if fault == "pause_after":
                (root / "PAUSE").touch()
            git("update-ref", ref.REF, merge)

        def check():
            return ref.observe(
                root,
                path,
                ref.digest(plan),
                None if follow else ("run", "jobs", "pin"),
                lock,
                tmp_path,
                on_capture=captured,
                wait_capacity=fault.startswith("wait") or fault == "follow",
                tests=("report", "pin") if "tests" in fault else None,
            )

        if fault == "held":
            assert not check()["ready_for_review"]
        elif fault in ("tests", "tests_held"):
            result = check()
            assert result["merge"] == merge and result["local_tests"]["status"] == (
                "held" if fault == "tests_held" else "matched"
            )
        elif fault in ("none", "follow", "wait", "packed", "packed_follow"):
            assert check()["merge"] == merge
        else:
            with pytest.raises((PermissionError, BlockingIOError)):
                check()


@pytest.mark.parametrize('fault',['none','wrong_pin','changed','held','head','pause','base','late','receipt'])
def test_bind_completed_operation(tmp_path,fault):
    from hashlib import sha256
    work=tmp_path/'work'
    output=work/'results'
    ledger=tmp_path/'operations'
    stage=tmp_path/'stage/ozagia/.git'
    controls=tmp_path/'controls'
    for d in (output,ledger,stage,controls,work/'bundle',tmp_path/'native'):
        d.mkdir(parents=True)
    def save(path,value):
        raw=json.dumps(value).encode()
        path.write_bytes(raw)
        return sha256(raw).hexdigest()
    plan=dict(revision='head',base_revision='base')
    review=tmp_path/'sdk-aaaaaaaa-review.json'
    save(review,{})
    pin=ref.digest({})
    sdk='a'*40
    request=dict(state=str(controls),lock=str(tmp_path/'lock'),operation_dir=str(ledger),review=str(work),
                 output=str(output),bundle=str(work/'bundle'),stage_review=str(stage.parent.parent),prepare_next=False,
                 base='base',revision='source',native_follow=['packet',str(tmp_path/'native'),'linked'],source='source',
                 reviewed_history=['checkout',str(tmp_path/'history.json'),'pin'],on_publication='runtime',
                 os_ci=['branch','push','123','1'],controller='controller',os='os')
    key=ref.digest(dict(runtime='runtime',history='pin',revision='source',base='base',state=str(controls),os_ci=request['os_ci']))
    request_pin=save(ledger/(key+'.request.json'),request)
    proof=dict(revision='head',tree='tree',inventory='suite',tests=5)
    event=dict(overview_integration=proof,revision='parent',prepared=dict(base='parent',candidate='candidate'),
               ozagia=dict(revision='source'),tracking_comparison=dict(hosted=dict(revision=sdk,review_digest=pin)),
               os_ci=dict(run=123,attempt=1,verified=True),media=dict(controller='controller'),ozmaos=dict(revision='os'))
    first=save(output/'first.json',event)
    save(stage/'ozagia-stage.json',dict(head='other' if fault=='head' else 'head',tree='tree',base='source',
                                        inventory='suite',tests=5,ledger='roles',report=first))
    summary=dict(status='held' if fault=='held' else 'matched',overview='head',sdk=sdk,first_pin=first,
                 overview_ledger='roles',candidate='candidate')
    complete=save(output/'comparison.json',summary)
    save(ledger/(key+'.completed.json'),dict(operation=key,request=request_pin,completed='bad' if fault=='receipt' else complete,
                                             plan=str(review),review=pin))
    if fault=='pause':
        (controls/'PAUSE').touch()
    if fault=='changed':
        (output/'first.json').write_bytes(b'{}')
    if fault=='wrong_pin':
        request_pin='f'*64
    if fault=='base':
        plan['base_revision']='other'
    def read():return ref.portfolio_inputs(tmp_path,key,request_pin,complete,plan,controls,tmp_path/'lock')
    if fault in ('none','late'):
        row,guard=read()
        assert row['sdk_integration']==sdk and row['native_records'][0]==complete and row['sdk_base']=='parent'
        if fault=='late':
            review.write_text('changed')
            with pytest.raises(PermissionError):
                guard()
        else:
            guard()
    else:
        with pytest.raises(PermissionError):
            read()


@pytest.mark.parametrize('fault',['ok','wrong','files','extra','changed','pause','late','approval'])
def test_staged_tests_use_original_profile(tmp_path,monkeypatch,fault):
    from hashlib import sha256
    from ozagia.core import migration_delivery
    from ozagia.integrations.ozma import merge_tests
    folder=tmp_path/'suite'
    folder.mkdir(mode=0o700)
    bundle=tmp_path/'work/bundle'
    bundle.mkdir(parents=True)
    request=dict(stage_suite=str(folder),stage_review=str(tmp_path/'stage'),source=str(tmp_path),revision='a'*40)
    plan=dict(base_revision='b'*40,revision='c'*40)
    file='tests/test_case.py'
    report=dict(integration=dict(base=plan['base_revision'],head=plan['revision'],ozagia_source='src/ozagia/__init__.py'),
                verification='self-check',independent_review=False,ok=True,status='passed',timed_out=False,seconds=1.2,
                exit_code=0,collection_errors=[],unsupported_files=[],unreported_files=[],reported_files=[file],
                selection=dict(selected_files=[file],changed_files=[file],refused=False,
                               range=dict(base=plan['base_revision'],head=plan['revision'])),
                counts=dict(passed=1,skipped=0,failed=0,error=0),tests=[dict(nodeid=file+'::test_one',file=file,outcome='passed')])
    def save(path):
        data=json.dumps(report).encode()
        pin=sha256(data).hexdigest()
        (path/(pin+'-tests.json')).write_bytes(data)
        return pin
    before=save(bundle)
    proof=dict(report_sha256=before,report_file=before+'-tests.json')
    stage=dict(base=request['revision'],tree='d'*40,inventory=merge_tests.inventory(report,plan['base_revision'],plan['revision'])['inventory'],tests=1)
    if fault=='files':
        report['selection']['changed_files']=['other']
    report['seconds']=2.1
    after=save(folder)
    monkeypatch.setattr(migration_delivery,'original',lambda *_:b'committed profile')
    key=ref.digest([stage,before,sha256(b'committed profile').hexdigest()])
    (folder/'started').write_text(key)
    marker=folder/(key+'.stage.json')
    marker.write_text(json.dumps(dict(status='matched',revision=plan['revision'],base=plan['base_revision'],tree=stage['tree'],
               before=before,after=after,inventory=stage['inventory'],passed=1,approval=True if fault=='approval' else None,
               acceptance=None,independent_review=False,dispatch_authorized=False)))
    if fault=='extra':
        (folder/'extra').touch()
    if fault=='changed':
        (folder/'started').write_text('different')
    if fault=='pause':
        (folder/'PAUSE').touch()
    if fault=='wrong':
        after='f'*64
    def run():return ref.staged_tests(tmp_path,request,stage,proof,plan,after,lambda:None)
    if fault in ('ok','late'):
        result,check=run()
        assert result==(folder/(after+'-tests.json'),after)
        if fault=='late':
            marker.write_text('{}')
            with pytest.raises(PermissionError):
                check()
        else:
            check()
    else:
        with pytest.raises(PermissionError):
            run()
