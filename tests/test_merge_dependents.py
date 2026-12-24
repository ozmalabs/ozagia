import shutil
import pytest
from ozagia.integrations.ozma import merge_dependents as m


@pytest.mark.skipif(
    not all(shutil.which(c) for c in ("inotifywait", "setpriv")),
    reason="Linux event tools required",
)
@pytest.mark.parametrize(
    "fault", ["none", "present", "paused", "changed", "os_hold", "unavailable", "timeout"]
)
def test_publication_return(tmp_path, monkeypatch, fault):
    from contextlib import contextmanager
    from ozagia.core.bootstrap_review import PAIR
    import threading

    state = tmp_path / "state"
    root = tmp_path / "sdk"
    state.mkdir()
    root.mkdir()
    (root / ".ozagia").mkdir()
    plan = tmp_path / "plan"
    plan.touch()
    base = "a" * 40
    monkeypatch.setattr(m, "original", lambda *args: base.encode())
    calls = []
    ready = threading.Event()
    checks = []

    def checkpoint():
        checks.append(1)
        if len(checks) == 2:
            ready.set()

    def publish():
        if ready.wait(5) and fault != "timeout":
            (state / ("PAUSE" if fault == "paused" else PAIR)).touch()

    if fault == "present":
        (state / PAIR).touch()
    if fault == "timeout":
        import select

        original = select.select
        monkeypatch.setattr(
            select, "select", lambda r, w, x, t: ([], [], []) if t > 10 else original(r, w, x, t)
        )
    worker = threading.Thread(target=publish)
    worker.start()

    @contextmanager
    def capacity():
        assert (state / PAIR).exists()
        calls.append("lock")
        yield

    match = dict(revision="b" * 40)
    monkeypatch.setattr(m, "compare_integration", lambda *args: {} if fault == "changed" else match)

    def hosted(*args):
        calls.append("read")
        if fault == "unavailable":
            raise m.PublicationUnavailable()
        return dict(verified=True)

    monkeypatch.setattr(m, "hosted_comparison", hosted)
    holds = {"sdk_hosted": dict(reason="PublicationUnavailable")}
    if fault == "os_hold":
        holds["os_pull_request"] = {"status": "held"}
    previous = dict(status="held", holds=holds, checks=dict(sdk_integration=match, prepared={}))
    row = m.resume_hosted(
        previous, ((root, base), None, None), (state, plan, "pin"), checkpoint, capacity, set()
    )
    worker.join(6)
    assert "sdk_hosted" in previous["holds"] and "sdk_hosted" not in previous["checks"]
    assert row["status"] == ("passed" if fault in ("none", "present") else "held")
    assert calls == (
        []
        if fault in ("paused", "timeout")
        else ["lock"]
        if fault == "changed"
        else ["lock", "read"]
    )
    if fault == "timeout":
        assert row["holds"]["sdk_hosted"]["reason"] == "TimeoutError"
    if fault == "os_hold":
        assert list(row["holds"]) == ["os_pull_request"]


@pytest.mark.parametrize(
    "fault",
    ["none", "cancelled", "wrong_event", "missing", "paused", "duplicate", "wrong_revision"],
)
def test_os_workflows_remain_distinct(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import os_ci

    sdk = tmp_path / "sdk"
    osroot = tmp_path / "os"
    sdk.mkdir()
    osroot.mkdir()
    if fault == "paused":
        (osroot / "STOP").touch()
    heads = {sdk: "a" * 40, osroot: "b" * 40}
    calls = []
    monkeypatch.setattr(m, "original", lambda root, *args: heads[root].encode())

    def wake(*args, **kwargs):
        return dict(
            status="passed",
            revision=heads[sdk],
            task="verify",
            consumer={"provider": "local-mock"},
            storage=dict(status="passed"),
            ozmaos=dict(status="passed", revision=heads[osroot]),
        )

    monkeypatch.setattr(m.sdk_events, "wake", wake)

    def hosted(rev, coordinates, guard):
        guard()
        kind = coordinates[1]
        calls.append(kind)
        if kind == "pull_request":
            if fault == "missing":
                raise ValueError()
            if fault == "wrong_event":
                kind = "push"
            if fault == "wrong_revision":
                rev = heads[sdk]
        return dict(event=kind, revision=rev, verified=kind == "push" or fault != "cancelled")

    monkeypatch.setattr(os_ci, "hosted", hosted)
    events = ["pull_request", "pull_request" if fault == "duplicate" else "push"]

    def run():
        return m.run(
            dict(merge="c" * 40, local_tests=dict(status="matched", inventory="digest")),
            (sdk, heads[sdk]),
            None,
            (osroot, heads[osroot]),
            lambda: None,
            os_runs=[("branch", kind, "1", "1") for kind in events],
        )

    if fault == "duplicate":
        with pytest.raises(PermissionError):
            run()
        return
    result = run()
    assert result["status"] == ("passed" if fault == "none" else "held")
    if fault == "paused":
        assert not calls
    else:
        assert calls == events
        assert result["checks"]["os_runs"]["push"]["status"] == "passed"
        assert ("os_pull_request" in result["holds"]) == (fault != "none")


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "wrong_tip",
        "wrong_plan",
        "changed",
        "paused",
        "unverified",
        "failure",
        "unmatched",
        "authority",
        "missing_pair",
        "missing_wrong_pin",
        "replaced_pair",
    ],
)
def test_sdk_hosted_comparison(tmp_path, monkeypatch, fault):
    from ozagia.core import sdk_tracking_ci
    from ozagia.core.bootstrap_review import PAIR

    state = tmp_path / "state"
    state.mkdir()
    if fault not in ("missing_pair", "missing_wrong_pin"):
        (state / PAIR).touch()
    plan = tmp_path / "plan"
    plan.write_text("data")
    match = dict(
        status="held" if fault == "unmatched" else "matched",
        revision="a" * 40,
        tree="b" * 40,
        private_candidate=dict(commit="c" * 40),
    )
    if fault == "paused":
        (state / "PAUSE").touch()
    calls = []

    def hosted(folder, *, plan_path, pin, check_local):
        assert (folder, plan_path, pin) == (state, plan, "pin")
        calls.append(1)
        check_local(match["revision"])
        if fault == "changed":
            plan.write_text("new")
        if fault == "replaced_pair":
            temp = state / "next"
            temp.touch()
            temp.replace(state / PAIR)
        return dict(
            revision="d" * 40 if fault == "wrong_tip" else match["revision"],
            verified=fault != "unverified",
            review_digest="wrong" if fault == "wrong_plan" else pin,
            failures=["failure"] if fault == "failure" else [],
            dispatch_authorized=fault == "authority",
            acceptance=None,
        )

    monkeypatch.setattr(sdk_tracking_ci, "hosted", hosted)
    if fault in ("missing_pair", "replaced_pair"):
        plan.write_text("{}")
        monkeypatch.setattr(sdk_tracking_ci, "reviewed_input", lambda *args: None)

    def run():
        return m.hosted_comparison(match, (state, plan, "pin"), lambda: None)

    if fault == "none":
        row = run()
        assert (
            row["status"] == "passed"
            and row["tree"] == match["tree"]
            and row["private_commit"] == "c" * 40
        )
    elif fault == "missing_wrong_pin":
        with pytest.raises(ValueError) as error:
            run()
        assert not isinstance(error.value, m.PublicationUnavailable)
    elif fault in ("missing_pair", "replaced_pair"):
        with pytest.raises(m.PublicationUnavailable):
            run()
    else:
        with pytest.raises(PermissionError):
            run()
    assert len(calls) == int(
        fault not in ("paused", "unmatched", "missing_pair", "missing_wrong_pin")
    )


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "short",
        "base",
        "private",
        "parents",
        "tree",
        "extra",
        "product",
        "assessment",
        "missing",
        "rollback",
        "moved",
    ],
)
def test_direct_sdk_integration(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_integration as integration
    from ozagia.core.work_generation import digest

    base, private, tip, tree = [c * 40 for c in "abcd"]
    path = m.sdk_events.SUPPLEMENT
    assessment = {"detected": "test"}
    match = dict(
        base=base,
        revision=private,
        integrated_tree=tree,
        path=path,
        product=integration.case.checksum(b"candidate"),
    )
    candidate = dict(
        base=base,
        candidate=private,
        tree=tree,
        assessment=assessment,
        local=dict(
            rollback_revision=tip if fault == "rollback" else base,
            readback=match,
            storage=dict(tests=["test"]),
        ),
    )

    def git(root, cmd, *args):
        return {
            "rev-list": (tip + " " + base + (" " + private if fault == "parents" else "")).encode(),
            "rev-parse": (private if fault == "tree" else tree).encode(),
            "diff": path.encode() + b"\0" + (b"other\0" if fault == "extra" else b""),
            "show": b"wrong" if fault == "product" else b"candidate",
        }[cmd]

    monkeypatch.setattr(m, "original", git)
    stored = dict(
        commit=private, assessment_digest="changed" if fault == "assessment" else digest(assessment)
    )
    monkeypatch.setattr(
        integration, "candidate_readback", lambda *args: None if fault == "missing" else stored
    )
    calls = []

    def guard():
        calls.append(1)
        if fault == "moved" and len(calls) > 1:
            raise PermissionError()

    revision = {"short": tip[:8], "base": base, "private": private}.get(fault, tip)
    if fault == "none":
        row = m.compare_integration(tmp_path, candidate, revision, guard)
        assert (
            row["revision"] == tip
            and row["private_candidate"] == stored
            and row["status"] == "matched"
        )
        assert not row["published"] and not row["dispatch_authorized"] and row["acceptance"] is None
    else:
        with pytest.raises(PermissionError):
            m.compare_integration(tmp_path, candidate, revision, guard)


@pytest.mark.parametrize(
    "fault",
    ["none", "disabled", "blocked", "wrong_base", "wrong_tree", "unverified", "published", "pause", "advanced", "stale"],
)
def test_storage_after_merge(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_integration, sdk_storage_verifier

    base = "a" * 40
    tree = "b" * 40
    merged = dict(merge="d" * 40, local_tests=dict(status="matched", inventory="checked"))
    event = dict(
        status="passed",
        revision=base,
        task="verify",
        consumer=dict(provider="local-mock"),
        storage=dict(status="passed"),
    )
    monkeypatch.setattr(m, "original", lambda *_: base.encode())
    monkeypatch.setattr(m.sdk_events, "wake", lambda *a, **kw: event)
    monkeypatch.setattr(m.sdk_events, "git_inputs", lambda root: {root / "PAUSE"})
    calls = []

    def prepare(root, *, review, stopped, event):
        assert review is sdk_storage_verifier.review and event["revision"] == base and not stopped()
        with pytest.raises(ValueError), m.sdk_events.owner(root):
            pytest.fail("second owner")
        calls.append(root)
        if fault == "blocked":
            raise PermissionError()
        if fault == "pause":
            (root / "PAUSE").touch()
        return dict(
            base=base,
            tree=tree,
            assessment=dict(verified=fault != "unverified"),
            local=dict(
                rollback_revision="c" * 40 if fault == "wrong_base" else base,
                readback=dict(integrated_tree="e" * 40 if fault == "wrong_tree" else tree),
                published=fault == "published",
            ),
        )

    monkeypatch.setattr(sdk_integration, "_prepare_owned", prepare)

    if fault in ('advanced','stale'):
        event.update(prepared='old',sdk_integration='old',sdk_history='old',sdk_hosted='old')
        def compare(root,candidate,revision,guard):
            assert candidate['base']==base
            if fault=='stale':
                raise PermissionError()
            return 'new'
        def history(match,*args):
            assert match=='new'
            return 'paired'
        def hosted(match,*args):
            assert match=='new'
            raise PermissionError()
        monkeypatch.setattr(m,'compare_integration',compare)
        monkeypatch.setattr(m,'historical_comparison',history)
        monkeypatch.setattr(m,'hosted_comparison',hosted)
        result=m.run(merged,(tmp_path,base),None,None,lambda:None,prepare=True,
                     integrated='rev',history=('repo','path','pin'),hosted=('state','plan','pin'))
        assert result['status']=='held' and 'old' not in result['checks'].values()
        if fault=='advanced':
            assert set(result['holds'])=={'sdk_hosted'} and result['checks']['sdk_history']=='paired'
        else:
            assert set(result['holds'])=={'sdk_integration','sdk_history','sdk_hosted'}
        return

    def run():
        return m.run(
            merged, (tmp_path, base), None, None, lambda: None, prepare=fault != "disabled"
        )

    if fault == "pause":
        with pytest.raises(PermissionError):
            run()
        return
    result = run()
    assert result["status"] == ("passed" if fault in ("none", "disabled") else "held")
    assert ("prepared" in result["checks"]) == (fault == "none") and bool(calls) == (
        fault != "disabled"
    )
    assert result["checks"]["storage"]["status"] == "passed" and not result["dispatch_authorized"]


@pytest.mark.parametrize(
    "mode",
    [
        "none",
        "tests",
        "wrong_sdk",
        "busy",
        "paused",
        "wrong_media",
        "wrong_os",
        "moved",
        "hls",
        "edition",
        "stop",
    ],
)
def test_merge_check_scope(tmp_path, monkeypatch, mode):
    merged = dict(
        merge="d" * 40,
        local_tests=dict(status="held" if mode == "tests" else "matched", inventory="digest"),
    )
    sdk, media, osroot = [tmp_path / n for n in ("sdk", "media", "os")]
    heads = {sdk: "a" * 40, media: "b" * 40, osroot: "c" * 40}
    for path in heads:
        path.mkdir()
    targets = [(path, rev) for path, rev in heads.items()]
    monkeypatch.setattr(m, "original", lambda root, *args: heads[root].encode())
    if mode == "wrong_sdk":
        heads[sdk] = "0" * 40
    if mode == "wrong_media":
        heads[media] = "0" * 40
    if mode == "wrong_os":
        heads[osroot] = "0" * 40
    if mode == "paused":
        (osroot / "PAUSE").touch()
    calls = []

    def wake(root, checkpoint, pins, **options):
        calls.append(root)
        checkpoint()
        assert set(pins) == set(options)
        for k, path in options.items():
            assert pins[k] == heads[path]
        if mode == "moved":
            heads[osroot] = "0" * 40
        if mode == "stop":
            (sdk / "STOP").touch()
        return dict(
            revision=heads[sdk],
            status="passed",
            task="verify",
            consumer=dict(provider="local-mock"),
            storage=dict(status="passed"),
            media=dict(
                status="passed",
                controller=heads[media],
                delivery=dict(status="held" if mode == "hls" else "passed"),
                edition=dict(status='held' if mode == 'edition' else 'passed'),
            ),
            ozmaos=dict(status="passed", revision=heads[osroot]),
        )

    monkeypatch.setattr(m.sdk_events, "wake", wake)

    def run():
        return m.run(merged, *targets, lambda: None)

    if mode == "busy":
        with m.sdk_events.owner(sdk), pytest.raises(ValueError):
            run()
        assert not calls
    elif mode in ("wrong_sdk", "stop"):
        with pytest.raises(PermissionError):
            run()
        assert len(calls) == int(mode == "stop")
    else:
        result = run()
        assert not result["dispatch_authorized"] and not result["live_handover"]
        assert result["status"] == ("passed" if mode == "none" else "held")
        if mode == "tests":
            assert not calls
        elif mode != "none":
            assert list(result["holds"]) == [
                "media" if mode in ("wrong_media", "hls") else 'controller_edition' if mode == 'edition' else "ozmaos"
            ]


@pytest.mark.parametrize("kind", ["media", "os"])
def test_recheck_pin_before_selection(tmp_path, monkeypatch, kind):
    from ozagia.integrations.ozma import sdk_media, sdk_os

    monkeypatch.setattr(sdk_media, "head", lambda root: "b" * 40)
    monkeypatch.setattr(sdk_os.leases.delivery, "original", lambda *args: b"b" * 40)
    with pytest.raises(PermissionError):
        if kind == "media":
            sdk_media.follow(
                None, "parent", tmp_path, "sdk", lambda: "sdk", tmp_path, expected="a" * 40
            )
        else:
            sdk_os.follow(None, "parent", "sdk", lambda: "sdk", tmp_path, expected="a" * 40)


@pytest.mark.parametrize('fault', ['none','unpaired','revision','tree','base','duplicate','unverified','head','paused'])
def test_paired_history_is_separate_from_tracking(monkeypatch,fault):
    from ozagia.integrations.ozma import sdk_history_check
    match=dict(status='matched',revision='r',tree='t',base='b',private_candidate=dict(commit='private'))
    row=dict(tree='t',base='b',head='h',branch_checks=dict(revision='h'),ci=dict(revision='r',verified=True))
    if fault=='unpaired':
        del row['branch_checks']
    if fault in ('tree','base','head'):
        row[fault]='different'
    if fault=='revision':
        row['ci']['revision']='later'
    if fault=='unverified':
        row['ci']['verified']=False
    calls=[]
    def check():
        calls.append(1)
        if fault=='paused' and len(calls)==2:
            raise PermissionError()
    def compare(*args):
        assert args==('repo','manifest','pin')
        return dict(deliveries=[row,row] if fault=='duplicate' else [row],scope='history',manifest='pin')
    monkeypatch.setattr(sdk_history_check,'compare',compare)
    def run():
        return m.historical_comparison(match,('repo','manifest','pin'),check)
    if fault=='none':
        result=run()
        assert result['private_commit']=='private' and result['delivery']==row
        assert result['scope']=='history' and result['live_handover'] is False and len(calls)==2
    else:
        with pytest.raises((PermissionError,ValueError)):
            run()


@pytest.mark.parametrize('fault',['ok','extra','duplicate','exit','filtered','renamed','missing','ignored'])
def test_provider_native_inventory(fault):
    from ozagia.integrations.ozma import sdk_os
    from subprocess import CompletedProcess
    lines=[]
    for name in sdk_os.PROVIDER_TESTS:
        lines.extend(['running 1 test','test '+name+' ... ok',
                      'test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1s'])
    if fault=='extra':
        lines.append('test extra ... ok')
    if fault=='duplicate':
        lines[4]=lines[1]
    if fault=='filtered':
        lines[2]=lines[2].replace('0 filtered','1 filtered')
    if fault=='renamed':
        lines[1]='test other ... ok'
    if fault=='missing':
        lines.pop()
    if fault=='ignored':
        lines[5]=lines[5].replace('0 ignored','1 ignored')
    proc=CompletedProcess([],int(fault=='exit'),stdout='\n'.join(lines).encode())
    if fault=='ok':
        result=sdk_os.provider_result(proc)
        assert result['host_lease'] is None and result['tests']==sdk_os.PROVIDER_TESTS
    else:
        with pytest.raises(PermissionError):
            sdk_os.provider_result(proc)


@pytest.mark.parametrize('fault',['none','parent','extra','tree','path','revision'])
@pytest.mark.parametrize('parallel',[False,True])
def test_provider_cursor_successor_is_bounded(tmp_path,monkeypatch,fault,parallel):
    from ozagia.integrations.ozma import sdk_os
    revision='a'*40
    def git(root,command,*args):
        assert root==tmp_path
        if command=='show':
            row=[revision,sdk_os.PROVIDER_SDK,sdk_os.CURSOR_TREE]
            if parallel:
                row=[revision,'7397bc64bef9321492d5c49f4bfadf282f29450d','950e79acc57d979088fa4bf911345a8444faf472']
            if fault=='extra':
                row.insert(1,'b'*40)
            if fault in ('parent','tree','revision'):
                row[{'parent':1,'tree':2,'revision':0}[fault]]='b'*40
            return ' '.join(row).encode()
        assert command=='diff'
        paths=b'conformance/suites/core/test_storage_supplement.py\0'
        if parallel:
            paths+=b'tools/storage_reference.py\0'
        return b'rust/Cargo.toml\0' if fault=='path' else paths
    monkeypatch.setattr(sdk_os.leases.delivery,'original',git)
    assert sdk_os.provider_archive(tmp_path,sdk_os.PROVIDER_SDK)==sdk_os.PROVIDER_ARCHIVE
    if fault=='none':
        assert sdk_os.provider_archive(tmp_path,revision)==sdk_os.CURSOR_ARCHIVE
    else:
        with pytest.raises(PermissionError):
            sdk_os.provider_archive(tmp_path,revision)
