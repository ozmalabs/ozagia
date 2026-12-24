import sqlite3
import time
from contextlib import closing

import pytest

from ozagia.integrations.ozma import local_sdk_workers as m


@pytest.mark.parametrize("mode", ["wrong", "dirty", "paused", "missing-package"])
def test_self_followup_requires_clean_pinned_checkout(tmp_path, monkeypatch, mode):
    from ozagia.integrations.ozma import sdk_self_check as own

    pin = "a" * 40

    def git(root, command, *args):
        if command == "rev-parse":
            return b"b" * 40 if mode == "wrong" else pin.encode()
        if command == "status":
            return b"changed" if mode == "dirty" else b""
        assert command == "ls-tree"
        return b""

    monkeypatch.setattr(own, "original", git)
    if mode == "paused":
        (tmp_path / "PAUSE").touch()
    with pytest.raises(PermissionError):
        own.follow(None, "parent", "sdk", lambda: "sdk", (tmp_path, pin))


@pytest.mark.parametrize(
    "fault", ["none", "during", "stale", "wrong_base", "unrelated", "short", "head"]
)
def test_self_check_binds_planner(tmp_path, monkeypatch, fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_self_check as own

    pin = "a" * 40
    planner = tmp_path / "planner.py"
    base = {"short": "bbb", "head": pin}.get(fault, "b" * 40)
    planner.write_text("first")
    monkeypatch.setattr(own, "testing", SimpleNamespace(__file__=str(planner)))
    monkeypatch.setattr(
        own,
        "original",
        lambda root, cmd, *args: {
            "status": b"",
            "rev-parse": pin.encode(),
            "ls-tree": b"100644 blob test",
            "merge-base": b"c" * 40 if fault == "unrelated" else base.encode(),
        }[cmd],
    )
    keys = []

    class Work:
        records = {"key": {"status": "observed"}}

        def add(self, project, kind, inputs, *args, **kwargs):
            keys.append(own.digest(inputs))
            self.results = {
                "key": dict(
                    revision=pin,
                    base=None if fault == "wrong_base" else base,
                    planner="old" if fault == "stale" else inputs[-1],
                )
            }
            return "key"

        def execute(self):
            if fault == "during":
                planner.write_text("changed")
            return False

    def run():
        return own.follow(Work(), "parent", "sdk", lambda: "sdk", (tmp_path, pin, base))

    if fault != "none":
        with pytest.raises(PermissionError):
            run()
    else:
        assert run() == run()
        planner.write_text("second")
        run()
        assert keys[0] == keys[1] != keys[2]
        own.follow(Work(), "parent", "sdk", lambda: "sdk", (tmp_path, pin))
        assert keys[2] != keys[3]


@pytest.mark.parametrize("fault", ["none", "omitted", "failed", "ignored", "duplicate"])
def test_os_event_exact_results(fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_os

    names = list(sdk_os.TESTS)
    if fault == "omitted":
        names.pop()
    if fault == "duplicate":
        names[-1] = names[0]
    log = "running 14 tests\n" + "".join(f"test {name} ... ok\n" for name in names)
    log += f"test result: ok. 14 passed; 0 failed; {int(fault == 'ignored')} ignored; 0 measured; 826 filtered out; finished in 0.01s\n"
    proc = SimpleNamespace(returncode=int(fault == "failed"), stdout=log.encode())
    if fault == "none":
        assert sdk_os.completed(proc) == sorted(names)
    else:
        with pytest.raises(PermissionError):
            sdk_os.completed(proc)


@pytest.mark.parametrize('fault', ['none', 'wrong_count', 'missing', 'duplicate', 'wrong_filtered', 'legacy'])
def test_handoff_inventory(fault):
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_os

    names = sdk_os.TESTS + sdk_os.HANDOFF_TESTS
    if fault == 'missing':
        names.pop()
    if fault == 'duplicate':
        names[-1] = names[0]
    text = 'running 18 tests\n' + ''.join(f'test {name} ... ok\n' for name in names)
    text += 'test result: ok. 18 passed; 0 failed; 0 ignored; 0 measured; 822 filtered out; finished in 0.40s\n'
    if fault == 'wrong_count':
        text = text.replace('running 18', 'running 14')
    if fault == 'wrong_filtered':
        text = text.replace('822 filtered', '826 filtered')
    proc = SimpleNamespace(returncode=0, stdout=text.encode())
    if fault == 'none':
        assert sdk_os.completed(proc, handoff=True) == sorted(names)
    else:
        with pytest.raises(PermissionError):
            sdk_os.completed(proc, handoff=fault != 'legacy')

def test_os_event_unsupported_or_paused(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import sdk_os

    rev = "b" * 40
    monkeypatch.setattr(sdk_os.leases.delivery, "original", lambda *_: rev.encode())
    assert sdk_os.follow(None, "key", "sdk", lambda: "sdk", tmp_path)["status"] == "held"
    rev = next(iter(sdk_os.ARCHIVES))
    (tmp_path / "PAUSE").touch()
    with pytest.raises(PermissionError):
        sdk_os.follow(None, "key", "sdk", lambda: "sdk", tmp_path)


def test_os_failure_summary_is_bounded():
    from types import SimpleNamespace
    from ozagia.integrations.ozma import sdk_os
    from hashlib import sha256

    known = sdk_os.HANDOFF_TESTS[0]
    text = (f'test {known} ... FAILED\ntest private-name ... FAILED\n'
            'test unknown ... ok\ntest unknown ... ok\n/tmp/local/path').encode() + b'\xff'
    row = sdk_os.failure_summary(SimpleNamespace(stdout=text, returncode=101), handoff=True)
    assert row['failed'] == [known] and row['exit_code'] == 101
    assert row['output_sha256'] == sha256(text).hexdigest()
    assert row['duplicates'] == row['unexpected_count'] == 1
    assert len(row['missing']) == 18 and row['passed_count'] == 2
    assert all(word not in str(row) for word in ('private-name', 'unknown', '/tmp/local'))


@pytest.mark.parametrize("mode", ["recover", "twice", "blocked", "pause", "failed_suite"])
def test_os_check_interruption(tmp_path, monkeypatch, mode):
    import io
    import tarfile
    import json
    from hashlib import sha256
    from ozagia.integrations.ozma import sdk_os
    from ozagia.core.work_generation import Worklist, StartHistory

    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w"):
        pass
    raw = archive.getvalue()
    tip = "b" * 40
    monkeypatch.setattr(sdk_os, "ARCHIVES", {tip: sha256(raw).hexdigest()})
    monkeypatch.setattr(
        sdk_os.leases.delivery,
        "original",
        lambda root, cmd, *args: raw if cmd == "archive" else tip.encode(),
    )
    calls = []

    def execute(tmp, selectors):
        calls.append(tmp)
        if mode == "blocked":
            raise ValueError("failed")
        if mode == 'failed_suite':
            from types import SimpleNamespace
            return SimpleNamespace(stdout=b'failed to compile', returncode=101)
        return selectors

    monkeypatch.setattr(sdk_os.leases, "execute", execute)
    if mode != 'failed_suite':
        monkeypatch.setattr(sdk_os, "completed", lambda names: sorted(names))
    selected = []

    def allocate(jobs, done):
        ids = [j["id"] for j in jobs]
        selected.extend(ids)
        return dict(selected=ids, deferred={}, next_ms=None, dispatch_authorized=False)

    def run():
        work = Worklist(tmp_path, "a" * 64, allocate)
        work.results["sdk"] = dict(status="passed")
        return sdk_os.follow(work, "sdk", "sdk", lambda: "sdk", tmp_path)

    def interrupt(*args):
        raise InterruptedError()

    if mode == 'failed_suite':
        first, again = run(), run()
        assert first['status'] == 'held' and first['diagnostic']['exit_code'] == 101
        assert first['host_lease'] is None and first['acceptance'] is None
        assert again == dict(first, reused=True) and len(calls) == 1
        return
    if mode != "blocked":
        with monkeypatch.context() as patch:
            patch.setattr(StartHistory, "complete", interrupt)
            for _ in range(2 if mode == "twice" else 1):
                with pytest.raises(InterruptedError):
                    run()
        if mode == "pause":
            (tmp_path / "PAUSE").touch()
            with pytest.raises(PermissionError):
                run()
            assert len(selected) == 1
            (tmp_path / "PAUSE").unlink()
    row = run()
    again = run()
    assert row["status"] == ("held" if mode in ("twice", "blocked") else "passed")
    assert again["reused"] and again["record"] == row["record"] == selected[-1]
    assert len(calls) == len(set(selected)) == len(selected) == (1 if mode == "blocked" else 2)
    assert row["interrupted"] == selected[:-1]
    first = next(tmp_path.glob("generated-*/" + selected[0] + ".json"))
    assert json.loads(first.read_bytes())["status"] == (
        "blocked" if mode == "blocked" else "running"
    )


@pytest.mark.parametrize("mode", ["missing", "changed", "ready"])
def test_media_delivery_dependency(tmp_path, monkeypatch, mode):
    from ozagia.integrations.ozma import sdk_media as media
    from ozagia.core import controller_hls
    from types import SimpleNamespace

    monkeypatch.setattr(media, "sys", SimpleNamespace(version_info=(3, 13)))
    if mode != "missing":
        (tmp_path / ".venv/lib/python3.13/site-packages").mkdir(parents=True)
    monkeypatch.setattr(media, "git", lambda *_: b"controller/api.py" if mode == "changed" else b"")
    calls = []

    def compare(root, tmp, env, guard):
        guard()
        calls.append("delivery")
        return dict(baseline=True)

    monkeypatch.setattr(controller_hls, "compare", compare)

    class Jobs:
        def add(self, project, kind, inputs, run, *, heavy, parents):
            assert project == "ozma-controller" and heavy and parents == ["media"]
            self.results = {"key": run()}
            self.records = {"key": dict(status="observed")}
            return "key"

        def execute(self):
            return True

    row = media.delivery(Jobs(), "media", tmp_path, "a" * 40, lambda: None)
    assert row["status"] == ("passed" if mode == "ready" else "held")
    assert calls == (["delivery"] if mode == "ready" else [])


@pytest.mark.parametrize("twice", [False, True])
def test_scratch_retry_bound(tmp_path, monkeypatch, twice):
    from ozagia.integrations.ozma import sdk_events as events
    from ozagia.core.work_generation import StartHistory

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    rev = "a" * 40
    calls = []
    monkeypatch.setattr(m.retention.migration_delivery, "original", lambda *_: rev.encode())
    monkeypatch.setattr(m.retention, "compare", lambda *_: dict(files=m.retention.FILES))

    def solo(*a, **kw):
        calls.append(rev)
        return dict(
            revision=rev,
            files=m.retention.FILES,
            status="passed",
            independent_review=False,
            dispatch_authorized=False,
            acceptance=None,
        )

    monkeypatch.setattr(m, "solo", solo)

    def interrupt(*_):
        raise InterruptedError()

    with monkeypatch.context() as patch:
        patch.setattr(StartHistory, "complete", interrupt)
        for _ in range(2 if twice else 1):
            with pytest.raises(InterruptedError):
                events.wake(tmp_path)
    result = events.wake(tmp_path)
    assert len(result["interrupted"]) == 1 and result["record"] != result["interrupted"][0]
    assert result["status"] == ("held" if twice else "passed")
    assert events.wake(tmp_path)["record"] == result["record"]
    (journal,) = tmp_path.rglob("stream-events.jsonl")
    assert len(journal.read_text().splitlines()) == len(calls) == 2


@pytest.mark.parametrize("replace", [False, True])
def test_listener_standby(tmp_path, replace):
    import subprocess
    import select
    import sys
    from ozagia.integrations.ozma import sdk_events as events

    root = tmp_path / "checkout"
    root.mkdir()
    code = """from ozagia.integrations.ozma.sdk_events import owner
import sys
with owner(sys.argv[1], standby=True):
    print('acquired')
"""
    with events.owner(root):
        proc = subprocess.Popen(
            [sys.executable, "-c", code, str(root)], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        try:
            assert select.select([proc.stderr], [], [], 10)[0]
            assert b"waiting for checkout release" in proc.stderr.readline()
            assert proc.poll() is None
            if replace:
                root.rename(tmp_path / "old")
                root.mkdir()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
    try:
        out, err = proc.communicate(timeout=10)
        if replace:
            assert proc.returncode != 0 and b"PermissionError" in err and not out
        else:
            assert proc.returncode == 0 and out.strip() == b"acquired"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize(
    "retry", [None, "followup", "revision_check", "item_check", "effect_check", "revocation_check", "head_check"]
)
@pytest.mark.parametrize("fault", ["none", "tree", "product", "parent-record", "media", "busy-media", "busy-os"])
def test_isolation_event_chain(tmp_path, monkeypatch, fault, retry):
    import difflib
    from ozagia.integrations.ozma import sdk_events as events, storage_isolation as iso

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    parent = "a" * 40
    head = "b" * 40
    rev = parent
    files = {**m.retention.FILES, m.retention.TEST_PATH: m.retention.REVERSE_TEST}
    base = "header\nfirst\n"
    product = base + "second\n"
    patch = "".join(
        difflib.unified_diff(
            base.splitlines(True), product.splitlines(True), "a/" + iso.TARGET, "b/" + iso.TARGET
        )
    )

    def git(root, command, *args):
        if command == "rev-list":
            return (head + " " + parent).encode() if rev == head else parent.encode()
        if command == "rev-parse":
            return rev.encode()
        if command == "ls-tree":
            return b"present"
        if command == "show":
            return (base if args[0].startswith(parent) else product).encode()
        assert command == "diff"
        return iso.TARGET.encode() + b"\0"

    test, blob = {
        None: (iso.TEST, iso.EXPANDED),
        "followup": (iso.MEDIA_TEST, iso.MEDIA_BLOB),
        "revision_check": (iso.REVISION_TEST, iso.REVISION_BLOB),
        "item_check": (iso.ITEM_TEST, iso.ITEM_BLOB),
        "effect_check": (iso.ITEM_TEST, iso.EFFECT_BLOB),
        "revocation_check": (iso.REVOCATION_TEST, iso.REVOCATION_BLOB),
        "head_check": (iso.HEAD_TEST, iso.HEAD_BLOB),
    }[retry]

    def propose(*args):
        result = proposal()
        if retry:
            return dict(status="verified", revision=rev, **{retry: result})
        return result

    def proposal():
        row = dict(
            revision=rev,
            detected=[test],
            product=iso.case.checksum(product.encode()),
            acceptance=None,
        )
        if rev == parent:
            return dict(
                row,
                status="review_required",
                passed=[test],
                candidate_tree=head if fault != "tree" else parent,
                preview=patch,
                dispatch_authorized=False,
                independent_review=False,
            )
        return dict(row, status="verified")

    monkeypatch.setattr(m.retention.migration_delivery, "original", git)
    monkeypatch.setattr(m.retention, "compare", lambda *_: dict(files=files))
    monkeypatch.setattr(
        m,
        "solo",
        lambda *a, **kw: dict(
            status="passed",
            revision=rev,
            consumer={"provider": "local-mock"},
            files=files,
            acceptance=None,
            dispatch_authorized=False,
            independent_review=False,
        ),
    )
    monkeypatch.setattr(
        events,
        "storage_check",
        lambda *_: dict(
            status="passed",
            revision=rev,
            tests=["one", "two", test],
            files={iso.TARGET: blob if rev == head else iso.EXPANDED},
        ),
    )
    monkeypatch.setattr(iso, "propose", propose)
    if fault in ('busy-media','busy-os'):
        from ozagia.integrations.ozma import sdk_media, sdk_os
        media,system=tmp_path/'media',tmp_path/'os'
        media.mkdir()
        system.mkdir()
        def follow(*args,**kwargs):
            with pytest.raises(events.ScopeBusy),events.owner(args[-1]):
                pytest.fail('second dependent owner')
            return dict(status='passed')
        monkeypatch.setattr(sdk_media,'follow',follow)
        monkeypatch.setattr(sdk_os,'follow',follow)
        with events.owner(media if fault=='busy-media' else system):
            old=events.wake(tmp_path,media=media,ozmaos=system)
            assert old['status']=='passed'
            assert old['media']['status']==('held' if fault=='busy-media' else 'passed')
            assert old['ozmaos']['status']==('held' if fault=='busy-os' else 'passed')
        again=events.wake(tmp_path,media=media,ozmaos=system)
        assert again['media']['status']==again['ozmaos']['status']=='passed'
        return
    if fault == "media":
        from ozagia.integrations.ozma import sdk_media

        monkeypatch.setattr(sdk_media, "head", lambda *_: "d" * 40)

        def changed(*args):
            raise ValueError("changed controller bytes")

        monkeypatch.setattr(sdk_media.suites, "projection", changed)
        controller = tmp_path / "controller"
        controller.mkdir()
        old = events.wake(tmp_path, media=controller)
        assert old["media"]["status"] == "held" and old["status"] == "passed"
    else:
        old = events.wake(tmp_path)
    rev = head
    if fault == "product":
        product += "drift\n"
    if fault == "parent-record":
        (record,) = tmp_path.rglob(old["storage"]["record"] + ".json")
        record.write_text(record.read_text().replace("passed", "changed"))
    if fault not in ("none", "media"):
        with pytest.raises((ValueError, PermissionError)):
            events.wake(tmp_path)
        return
    result = events.wake(tmp_path)
    assert result["proposal"]["readback"]["preview_record"] == old["proposal"]["record"]
    assert events.wake(tmp_path) == dict(result, reused=True)


@pytest.mark.parametrize(
    "line,exception,caller,site", [(31, "Refused", 77, 32), (48, "KeyError", 67, 50)]
)
def test_storage_repair_only_exact_diagnostic(line, exception, caller, site):
    from ozagia.integrations.ozma import storage_isolation as isolation, sdk_integration

    source = sdk_integration.storage_product() + isolation.INITIAL
    detail = dict(
        test=isolation.TEST,
        stage="test",
        exception=exception,
        frames=[[isolation.TARGET, caller], [isolation.MODEL, site]],
    )
    row = dict(errors=[isolation.TEST], details=[detail])
    assert isolation.diagnose(line, row, source) == f"control-{line}:{exception}"
    for change in (
        dict(stage="setup"),
        dict(exception="ValueError"),
        dict(test="other"),
        dict(frames=[[isolation.MODEL, site]]),
    ):
        with pytest.raises(PermissionError):
            isolation.diagnose(line, dict(row, details=[dict(detail, **change)]), source)
    with pytest.raises(PermissionError):
        isolation.diagnose(line, row, "\n" + source)
    with pytest.raises(PermissionError):
        isolation.diagnose(29, row, source)
    assert isolation.repair([line]) != isolation.ADDITION


@pytest.mark.parametrize("mode", ["missing", "changed", "pass"])
def test_storage_dependency(tmp_path, monkeypatch, mode):
    from ozagia.integrations.ozma import sdk_events as events

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    rev = "c" * 40
    files = {**m.retention.FILES, m.retention.TEST_PATH: m.retention.REVERSE_TEST}
    calls = []

    def git(root, cmd, *args):
        if cmd == "ls-tree":
            return b"" if mode == "missing" else b"changed"
        return rev.encode()

    def solo(*a, **kw):
        calls.append("roles")
        return dict(
            status="passed",
            revision=rev,
            consumer={},
            files=files,
            acceptance=None,
            dispatch_authorized=False,
            independent_review=False,
        )

    def storage(root, revision, current):
        assert current() == revision == rev and calls == ["roles"]
        calls.append("storage")
        return dict(status="passed", revision=rev)

    monkeypatch.setattr(m.retention.migration_delivery, "original", git)
    monkeypatch.setattr(m.retention, "compare", lambda *_: dict(files=files))
    monkeypatch.setattr(m, "solo", solo)
    if mode == "pass":
        from ozagia.integrations.ozma import storage_isolation

        monkeypatch.setattr(
            storage_isolation, "propose", lambda *a: dict(status="review_required", revision=rev)
        )
        monkeypatch.setattr(events, "storage_check", storage)
    r = events.wake(tmp_path)
    assert r["status"] == ("held" if mode == "changed" else "passed")
    assert (r["storage"] is None) == (mode == "missing")
    assert events.wake(tmp_path) == dict(r, reused=True)
    assert calls == (["roles", "storage"] if mode == "pass" else ["roles"])


def test_event_owner_release(tmp_path, monkeypatch):
    from io import StringIO
    from ozagia.integrations.ozma import sdk_events as events

    with events.owner(tmp_path):
        monkeypatch.setenv("OZAGIA_STATE_DIR", str(tmp_path / "other"))
        with pytest.raises(ValueError, match="already active"):
            events.listen(tmp_path, StringIO(""))
        with pytest.raises(ValueError, match="already active"):
            events.watch(tmp_path)
        other = tmp_path / "second"
        other.mkdir()
        assert events.listen(other, StringIO("")) == 0
    assert events.listen(tmp_path, StringIO("")) == 0


@pytest.mark.parametrize('damage', ['receipt', 'ledger', 'occupied'])
def test_consumer_recovery_after_renewal(tmp_path, damage):
    import sqlite3
    from ozagia.integrations.ozma import sdk_consumer as consumer

    epoch = time.time_ns() // 1000000
    def run(phase):
        return consumer.step(tmp_path, epoch, phase)

    assert run('start') == [1, 1]
    assert run('release') == 'release'
    assert run('takeover') == [2, 1]
    assert run('renew') is None
    before = consumer.audit(tmp_path, pending=True)
    assert before['transitions'] == 4 and not before['vacant']
    with pytest.raises(PermissionError):
        consumer.audit(tmp_path)
    assert run('old_write') == run('old_release') == 'fenced'
    assert run('recover') == [2, 2]
    assert consumer.audit(tmp_path, pending=True) == before
    assert run('finish_renewed') == run('repeat_release') == 'release'
    assert consumer.audit(tmp_path)['transitions'] == 5
    with sqlite3.connect(tmp_path / 'leases.sqlite') as db:
        db.execute({'receipt': "DELETE FROM role_requests WHERE request='renew-successor'",
                    'ledger': 'DELETE FROM delta_ledger',
                    'occupied': "UPDATE role_current SET lease='{}'"}[damage])
    with pytest.raises(PermissionError):
        consumer.audit(tmp_path)

def test_consumer_handoff(tmp_path):
    from ozagia.integrations.ozma import sdk_consumer as consumer

    epoch = time.time_ns() // 1000000

    def run(phase):
        return consumer.step(tmp_path, epoch, phase)

    assert run("start") == [1, 1]
    assert run("overlap") == "excluded"
    assert run("release") == "release"
    assert run("takeover") == [2, 1]
    assert run("stale") == "fenced"
    assert run("finish") == "release"
    assert (tmp_path / "1").read_text() == "incumbent"
    assert (tmp_path / "2").read_text() == "successor"
    with pytest.raises(PermissionError):
        run("takeover")


@pytest.mark.parametrize("kind", ["direct", "followup", "done", "held"])
def test_event_preparation(tmp_path, monkeypatch, kind):
    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    from ozagia.integrations.ozma import sdk_events, sdk_integration, sdk_storage_verifier

    proposal = dict(status="review_required")
    if kind != "direct":
        proposal = dict(
            status="verified", followup=proposal if kind != "done" else dict(status="verified")
        )
    event = dict(status="held" if kind == "held" else "passed", proposal=proposal)

    def prepare(root, **kwargs):
        assert root == tmp_path and kwargs["review"] is sdk_storage_verifier.review
        assert kwargs["event"] is event
        folder = sdk_events.state_path(root, "sdk-events", sdk_events.digest(str(root)))
        folder.mkdir(parents=True, exist_ok=True)
        assert not kwargs["stopped"]()
        (folder / "PAUSE").touch()
        assert kwargs["stopped"]()
        return "private"

    monkeypatch.setattr(sdk_integration, "_prepare_owned", prepare)
    result = sdk_events._prepare(tmp_path, event)
    assert result == (event if kind in ("held", "done") else dict(event, prepared="private"))


@pytest.mark.parametrize("fault", ["none", "contract", "reference", "already", "errors"])
def test_contract_selection(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import storage_isolation as iso
    import json

    fields = ["item", "requestId", "expectedRevision", "mediaType", "encoding", "value"]

    def git(root, command, *args):
        if command == "show":
            return json.dumps(
                dict(operations=dict(commit=dict(input=dict(required=fields), repeatSafe=True)))
            ).encode()
        path = args[-1]
        if path == iso.CONTRACT:
            blob = iso.CONTRACT_BLOB if fault != "contract" else "changed"
        else:
            blob = "fe1f5426b7cffab5b8e40fea97d82eb0bc29e331" if fault != "reference" else "changed"
        return f"100644 blob {blob}\t{path}\n".encode()

    def suite(*args, overlay):
        data = overlay[1]
        hits = (
            []
            if b"media_type, None," in data or (b"= None," in data and fault != "already")
            else ["case"]
        )
        return dict(
            tests=["case"],
            failed_tests=hits,
            failures=len(hits),
            errors=fault == "errors",
            excluded=[],
        )

    monkeypatch.setattr(iso.case.retention.migration_delivery, "original", git)
    monkeypatch.setattr(iso.diagnostic_suite, "run_suite", suite)

    def scan():
        return iso.contract_scan(
            tmp_path,
            "rev",
            lambda: "rev",
            tmp_path,
            b"content = item, expected, media_type, encoding, value",
            ["case"],
        )

    if fault == "errors":
        with pytest.raises(PermissionError):
            scan()
    elif fault in ("reference", "contract"):
        assert scan()["status"] == "held"
    else:
        assert scan()["pending"] == ([] if fault == "already" else ["item"])


@pytest.mark.parametrize("fault", ["none", "line", "exception", "extra", "excluded", "failure"])
def test_repair_only_exact_replay_failure(fault):
    from ozagia.integrations.ozma import storage_isolation as iso

    test = iso.REVOCATION_TEST
    detail = dict(
        test=test,
        stage="test",
        exception="Refused",
        frames=[[iso.TARGET, 116], [iso.TARGET, 16], [iso.MODEL, 32]],
    )
    row = dict(
        tests=["old", test],
        errors=[test],
        details=[detail],
        failures=1,
        failed_tests=["old"],
        excluded=[],
    )
    if fault == "line":
        detail["frames"][0][1] += 1
    if fault == "exception":
        detail["exception"] = "KeyError"
    if fault == "extra":
        row["errors"].append("unexpected")
    if fault == "excluded":
        row["excluded"] = ["old"]
    if fault == "failure":
        row["failures"] = 0
    if fault == "none":
        assert iso.replay_obligations(row, ["old"], True) == [iso.REPLAY_DIAGNOSTIC]
        row.update(errors=[], details=[], failures=2, failed_tests=["old", test])
        assert iso.replay_obligations(row, ["old"], False) == []
    else:
        with pytest.raises(PermissionError):
            iso.replay_obligations(row, ["old"], True)


def test_revocation_and_orphan_have_distinct_controls():
    from ozagia.integrations.ozma import sdk_storage_verifier as verifier, storage_isolation as iso

    anchor = (
        b"        self.check(caller, 'commit', item)\n                raise Refused('conflict')"
    )
    blob, count, name = verifier.CASES[iso.EFFECT_BLOB]
    assert blob == iso.REVOCATION_BLOB and count == 13 and iso.REVOCATION_TEST.endswith("." + name)
    assert b"orphan" in verifier.control(anchor, count, "test_retry_item_conflict")
    assert b"self.receipts.get" in verifier.control(anchor, count, name)
    assert b"return outcome" in iso.revoked_retry(anchor)
    for source in (b"", anchor * 2):
        with pytest.raises(PermissionError):
            verifier.control(source, count, name)
        with pytest.raises(PermissionError):
            iso.revoked_retry(source)


@pytest.mark.parametrize("count", [9, 10, 11, 12, 13])
def test_storage_verifier_rejects_changed_model(count):
    from ozagia.integrations.ozma import sdk_storage_verifier as verifier

    for source in (b"", b"if key in self.receipts:\nif content != original:\n" * 2):
        with pytest.raises(PermissionError):
            verifier.control(source, count)


@pytest.mark.parametrize("fault", ["none", "commit", "tests", "tree", "patch", "parent", "product"])
def test_private_candidate_readback(tmp_path, monkeypatch, fault):
    import json
    from ozagia.integrations.ozma import sdk_integration as job

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    base = "b" * 40
    folder = job.candidate_folder(tmp_path, base)
    folder.mkdir(parents=True, mode=0o700)
    (folder / "repo/.git").mkdir(parents=True)
    (folder / "change.patch").write_text("diff")
    assessment = dict(
        base=base,
        verified=True,
        tree="tree",
        product="product",
        tests=["test"],
        detected="test",
        verification="local process",
        approval=None,
    )
    monkeypatch.setattr(job, 'check_roles', lambda *_: None)
    saved = dict(commit="commit", assessment=assessment)
    if fault == "commit":
        saved["commit"] = "different"
    if fault == "tests":
        assessment["tests"] = []
    if fault == "product":
        assessment["product"] = "different"
    (folder / "verification.json").write_text(json.dumps(saved))

    def git(repo, command, *args):
        if command == "remote":
            return b""
        if command == "rev-list":
            return ("commit " + ("wrong" if fault == "parent" else base)).encode()
        return b"commit" if args[0] == "HEAD" else b"tree"

    monkeypatch.setattr(job, "git", git)
    match = dict(
        base=base,
        product="product",
        candidate_tree_match=True,
        exact_single_file=True,
        integrated_tree="wrong" if fault == "tree" else "tree",
        patch=job.case.checksum(b"wrong" if fault == "patch" else b"diff"),
    )
    if fault == "none":
        assert job.candidate_readback(tmp_path, match, ["test"], "test", None)["commit"] == "commit"
    else:
        with pytest.raises(PermissionError):
            job.candidate_readback(tmp_path, match, ["test"], "test", None)


@pytest.mark.parametrize("fault", ["none", "interrupted", "corrupt", "pause", "dirty", "during"])
def test_local_review_request_once(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_review_packet as review

    root = tmp_path / "export"
    root.mkdir()
    context = {"commit": "a" * 40}
    prepared = dict(review_packet=context, review_checkout=dict(path=str(root)))
    monkeypatch.setattr(review, "packet", lambda _: context)
    monkeypatch.setattr(review, "git", lambda *_: b"changed" if fault == "dirty" else b"")
    calls = []

    def reviewer(packet):
        calls.append(packet)
        if fault == "interrupted":
            raise InterruptedError()
        if fault == "during":
            (root / "PAUSE").touch()
        return "technical comments"

    reviewer.reviewer_id = "test-reviewer"

    def request():
        return review.advisory(prepared, reviewer, lambda: None)

    if fault in ("dirty", "pause"):
        if fault == "pause":
            (root / "PAUSE").touch()
        with pytest.raises(PermissionError):
            request()
        assert calls == []
    elif fault == "during":
        with pytest.raises(PermissionError):
            request()
        (root / "PAUSE").unlink()
        assert request()["status"] == "held" and len(calls) == 1
    elif fault == "interrupted":
        with pytest.raises(InterruptedError):
            request()
        assert request()["status"] == "held" and len(calls) == 1
    else:
        first = request()
        assert first["approval"] is None and first["dispatch_authorized"] is False
        if fault == "corrupt":
            (report,) = tmp_path.glob("review-*/report.json")
            report.write_text(report.read_text().replace("technical comments", "different"))
            with pytest.raises(PermissionError):
                request()
        else:
            assert request() == dict(first, reused=True)
        assert len(calls) == 1


def test_review_effect_extension_keeps_identity(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import (
        sdk_review_packet as packet,
        storage_isolation as iso,
        sdk_integration as job,
    )
    import json

    old = (
        job.storage_product() + iso.ADDITION + iso.MEDIA_CASE + iso.REVISION_CASE + iso.ITEM_CASE
    ).encode()
    data = old + iso.EFFECT_CASE.encode()
    blobs = {
        iso.TARGET: iso.EFFECT_BLOB,
        iso.CONTRACT: iso.CONTRACT_BLOB,
        iso.MODEL: "45f537d5753855a76198470f05794911d537db40",
    }

    def git(root, cmd, *args):
        if cmd == "rev-list":
            return b"commit base"
        if cmd == "diff":
            return iso.TARGET.encode() + b"\0"
        if cmd == "rev-parse":
            return iso.ITEM_BLOB.encode() if args[0].startswith("base:") else b"tree"
        if cmd == "ls-tree":
            return f"100644 blob {blobs[args[-1]]}\t{args[-1]}\n".encode()
        ref, path = args[0].split(":")
        if path == iso.MODEL:
            return b"                raise Refused('conflict')\n"
        if path == iso.CONTRACT:
            return json.dumps(
                dict(operations=dict(commit=dict(guarantees=["a", "b", "c", "d"])))
            ).encode()
        return old if ref == "base" else data

    monkeypatch.setattr(packet, "git", git)
    tests = [iso.ITEM_TEST, *map(str, range(12))]
    product = iso.case.checksum(data)
    local = dict(
        revision="commit",
        rollback_revision="base",
        status="passed",
        storage=dict(status="passed", revision="commit", tests=tests),
        readback=dict(product=product, integrated_tree="tree"),
    )
    assessment = dict(
        verified=True,
        approval=None,
        base="base",
        verification="local process",
        tree="tree",
        tests=tests,
        product=product,
        detected=iso.ITEM_TEST,
        results=dict(
            parent_with_fault_passed=13,
            candidate_passed=13,
            candidate_with_fault_failed=[iso.ITEM_TEST],
        ),
    )
    prepared = dict(
        review_checkout=dict(path=str(tmp_path), commit="commit"),
        candidate="commit",
        base="base",
        tree="tree",
        local=local,
        assessment=assessment,
    )
    report = packet.packet(prepared)
    assert report["addition"] == iso.EFFECT_CASE and "orphan" in report["fault_only"]
    assessment["results"]["candidate_passed"] = 14
    with pytest.raises(PermissionError):
        packet.packet(prepared)


def test_private_storage_candidate(tmp_path, monkeypatch):
    import difflib
    from ozagia.integrations.ozma import sdk_integration as job, storage_isolation as iso

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)

    def git(*args):
        return job.git(tmp_path, *args).decode().strip()

    git("init", "-q", "--template=")
    path = tmp_path / iso.TARGET
    path.parent.mkdir(parents=True)
    old = job.storage_product() + iso.ADDITION
    path.write_text(old)
    git("add", iso.TARGET)
    git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    new = old + iso.MEDIA_CASE
    patch = "".join(
        difflib.unified_diff(
            old.splitlines(True), new.splitlines(True), "a/" + iso.TARGET, "b/" + iso.TARGET
        )
    )
    candidate = job.storage_candidate(tmp_path, base)
    proposal = dict(candidate, revision=base, preview=patch, status="review_required")
    monkeypatch.setattr(
        job.sdk_events,
        "wake",
        lambda *_: dict(
            status="passed",
            revision=base,
            storage=dict(status="passed"),
            proposal=dict(status="verified", followup=proposal),
        ),
    )

    def rehearsal(repo, check_owner):
        check_owner(None)
        assert job.git(repo, "show", "HEAD:" + iso.TARGET) == new.encode()
        assert not job.git(repo, "remote")
        return dict(
            status="passed",
            revision=job.git(repo, "rev-parse", "HEAD").decode().strip(),
            readback=dict(integrated_tree=candidate["candidate_tree"]),
        )

    monkeypatch.setattr(job, "rehearse", rehearsal)

    def prepare(review):
        return job.prepare_storage(tmp_path, review=review, stopped=lambda: False)

    good = dict(
        verified=True, base=base, product=candidate["product"], tree=candidate["candidate_tree"]
    )
    for bad in (dict(good, verified=False), dict(good, base="other"), dict(good, approval=True)):
        with pytest.raises(PermissionError):
            prepare(lambda *_: bad)
    assert not (tmp_path / ".ozagia/sdk-candidates" / base).exists()
    first = prepare(lambda *_: good)
    assert not first["reused"] and prepare(lambda *_: pytest.fail()) == dict(first, reused=True)
    source = tmp_path / ".ozagia/sdk-candidates" / base
    monkeypatch.setattr(job, "candidate_folder", lambda *_: source)
    destination = tmp_path.parent / (tmp_path.name + "-review")
    destination.mkdir(mode=0o700)

    def export():
        return job.stage_review(tmp_path, first, destination, lambda: False)

    (destination / "STOP").touch()
    with pytest.raises(PermissionError):
        export()
    (destination / "STOP").unlink()
    receipt = export()
    assert not receipt["reused"] and export() == dict(receipt, reused=True)
    review = destination / first["candidate"]
    assert not (review / ".git/objects/info/alternates").exists()
    (review / iso.TARGET).write_text("reviewer edit")
    with pytest.raises(PermissionError):
        export()
    assert (review / iso.TARGET).read_text() == "reviewer edit"
    assert git("rev-parse", "HEAD") == base and path.read_text() == old
    (tmp_path / ".ozagia/sdk-candidates" / base / "change.patch").write_text("wrong")
    with pytest.raises(PermissionError):
        prepare(lambda *_: pytest.fail())


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "local",
        "moved",
        "offline",
        "stop",
        "wrong_runs",
        "wrong_tip",
        "pin",
        "missing",
        "replaced",
        "pair_replaced",
        "pair_missing",
    ],
)
def test_event_ci_discovery_scope(tmp_path, monkeypatch, fault):
    from ozagia.core import media_delivery, sdk_tracking_ci
    from ozagia.integrations.ozma import sdk_events

    rev = "a" * 40
    calls = []

    def git(root, *args):
        if args[0] == "config":
            return (
                b"/tmp/local" if fault == "local" else b"https://github.com/ozmalabs/ozma-sdk.git"
            )
        return b"b" * 40 if fault == "moved" and calls else rev.encode()

    def read(revision, guard):
        calls.append(revision)
        if fault == "offline":
            raise OSError()
        guard()
        return dict(
            status="held" if fault == "missing" else "review_required",
            verified=False,
            runs={"workflow": 123},
        )

    hosted = []
    (tmp_path / "plan").touch()
    pair = tmp_path / "handover-publication.json"
    if fault != "pair_missing":
        pair.touch()

    def compare(state, *, plan_path, pin, check_local):
        hosted.append(state)
        if fault in ("replaced", "pair_replaced"):
            replacement = tmp_path / "replacement"
            replacement.touch()
            replacement.replace(plan_path if fault == "replaced" else pair)
        assert plan_path == tmp_path / "plan" and pin == "review"
        if fault == "pin":
            raise ValueError("mismatched review")
        check_local("b" * 40 if fault == "wrong_tip" else rev)
        return dict(verified=True, revision=rev, runs=[456 if fault == "wrong_runs" else 123])

    monkeypatch.setattr(sdk_tracking_ci, "hosted", compare)

    monkeypatch.setattr(media_delivery, "git", git)
    monkeypatch.setattr(sdk_events, "git_inputs", lambda root: {root / "STOP"})
    monkeypatch.setattr(sdk_tracking_ci, "discover_revision", read)
    if fault == "stop":
        (tmp_path / "STOP").touch()
    result = sdk_events._discover(
        tmp_path, dict(status="passed", revision=rev), (tmp_path, tmp_path / "plan", "review")
    )
    assert result["status"] == "passed" and not result["ci_discovery"]["verified"]
    ready = fault in ("none", "wrong_runs", "wrong_tip", "pin", "replaced", "pair_replaced")
    discovered = ready or fault == "pair_missing"
    assert result["ci_discovery"]["status"] == ("review_required" if discovered else "held")
    assert hosted == ([tmp_path] if ready else [])
    assert result["hosted_ci"]["verified"] == (fault == "none")
    assert calls == ([] if fault in ("local", "stop") else [rev])


@pytest.mark.parametrize("marker", ["STOP", "PAUSE"])
@pytest.mark.parametrize("parent", [False, True])
def test_portfolio_hold_precedes_discovery(tmp_path, monkeypatch, marker, parent):
    from ozagia.integrations.ozma import sdk_events
    from ozagia.core import sdk_tracking_ci

    state = tmp_path / "state"
    state.mkdir()
    (tmp_path if parent else state).joinpath(marker).touch()
    monkeypatch.setattr(
        sdk_tracking_ci, "discover_revision", lambda *_: pytest.fail("unexpected GitHub request")
    )
    monkeypatch.setattr(
        sdk_events, "git_inputs", lambda *_: pytest.fail("unexpected checkout inspection")
    )
    result = sdk_events._discover(
        tmp_path / "checkout",
        dict(status="passed", revision="a" * 40),
        (state, tmp_path / "plan", "pin"),
    )
    assert result["status"] == "passed" and result["hosted_ci"]["status"] == "held"
    assert result["ci_discovery"]["reason"] == "portfolio paused, stopped or unavailable"


def test_hosted_inputs_follow_publication_and_controls(tmp_path):
    from ozagia.integrations.ozma.sdk_events import _hosted_inputs
    from ozagia.core.bootstrap_review import PAIR

    state = tmp_path / "state"
    state.mkdir()
    plan = tmp_path / "plan"
    plan.touch()

    def current():
        return _hosted_inputs((state, plan, "pin"))

    initial = current()
    assert initial[1] == (state / PAIR, None)
    (state / PAIR).touch()
    published = current()
    assert published != initial
    for folder in (state, tmp_path):
        for name in ("STOP", "PAUSE"):
            marker = folder / name
            marker.touch()
            assert current() != published
            marker.unlink()
            assert current() == published
    other = state / "other"
    other.touch()
    other.replace(state / PAIR)
    assert current() != published
    (state / PAIR).unlink()
    assert current() == initial


def test_plan_input_arrival(tmp_path):
    from ozagia.integrations.ozma.sdk_events import _plan_input

    plan = tmp_path / "review" / "plan"
    assert _plan_input(plan) == (plan.parent, None)
    plan.parent.mkdir()
    assert _plan_input(plan) == (plan, None)
    plan.touch()
    first = _plan_input(plan)
    other = tmp_path / "same"
    other.touch()
    other.replace(plan)
    assert first[1] and first != _plan_input(plan)
    plan.unlink()
    assert _plan_input(plan) == (plan, None)


@pytest.mark.parametrize("fault", ["paused", "interrupted", "blocked", "passed"])
def test_media_recovery_one_replacement(fault):
    from ozagia.integrations.ozma import sdk_media as media
    from types import SimpleNamespace

    calls = []

    def run():
        if fault == "paused":
            raise media.ControllerPaused()
        if fault == "blocked":
            raise PermissionError()
        return dict(status="passed")

    def add(project, kind, inputs, callback, **kwargs):
        key = "retry" if len(inputs) > 1 else "first"
        if key not in work.records:
            calls.append(key)
            if fault == "interrupted":
                work.records[key] = dict(status="interrupted")
            else:
                try:
                    work.results[key] = callback()
                    work.records[key] = dict(status="observed")
                except PermissionError:
                    work.records[key] = dict(status="blocked")
        return key

    work = SimpleNamespace(add=add, records={}, results={})
    for _ in range(3):
        media._selection(
            work, "ozma-media", "media-sdk-comparison", ["input"], run, "parent", lambda: None
        )
    assert calls == (["first", "retry"] if fault in ("paused", "interrupted") else ["first"])


def test_secondary_identity_change_during_head(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import sdk_events, sdk_media

    path = tmp_path / "controller"
    path.mkdir()

    def replace(root):
        root.rename(tmp_path / "old")
        root.mkdir()
        return "a" * 40

    monkeypatch.setattr(sdk_media, "head", replace)
    with pytest.raises(PermissionError):
        sdk_events._secondary_tip(path)


def test_missing_checkout_rearms_at_nearest_directory(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import sdk_events as events

    checkout = tmp_path / "group/controller"

    def unavailable(root):
        raise FileNotFoundError()

    monkeypatch.setattr(events, "git_inputs", unavailable)
    assert events._secondary_inputs(checkout) == {tmp_path / "group"}
    checkout.parent.mkdir()
    assert events._secondary_inputs(checkout) == {checkout}
    checkout.mkdir()
    assert events._secondary_inputs(checkout) == {checkout, checkout / ".git"}
    (checkout / ".git").mkdir()
    assert checkout / ".git/HEAD" in events._secondary_inputs(checkout)
    monkeypatch.setattr(events, "git_inputs", lambda root: {root / "PAUSE"})
    assert checkout / "PAUSE" in events._secondary_inputs(checkout)


def test_consumer_source_drift(tmp_path, monkeypatch):
    from ozagia.integrations.ozma import sdk_consumer as consumer

    monkeypatch.setattr(m.retention.migration_delivery, "original", lambda *_: b"drift")
    with pytest.raises(PermissionError):
        consumer.check(tmp_path, "a" * 40, lambda: pytest.fail())


@pytest.mark.parametrize(
    "mode",
    ["role", "storage", "drift", "isolation", "wrong_proposal", "review_rejected", "reviewed"],
)
def test_private_rehearsal_resume(tmp_path, monkeypatch, mode):
    import subprocess
    from ozagia.integrations.ozma import sdk_integration as job

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)

    def git(*args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    tmp_path,
                    "-c",
                    "user.name=test",
                    "-c",
                    "user.email=t@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ]
            )
            .decode()
            .strip()
        )

    git("init", "-q", "--template=")
    path = tmp_path / job.case.PATH
    path.parent.mkdir(parents=True)
    path.write_text("base\n")
    git("add", "--", job.case.PATH)
    git("commit", "-qm", "base")
    if mode == "role":
        path.write_text("new\n")
    else:
        path = tmp_path / job.sdk_events.SUPPLEMENT
        path.parent.mkdir(parents=True)
        path.write_text(job.storage_product())
        git("add", "--", path)
        assert (
            git("rev-parse", ":" + job.sdk_events.SUPPLEMENT)
            == "00ab5e78d5e2be99d3a215333ec5210c045ab8b9"
        )
        if mode in ("isolation", "wrong_proposal", "review_rejected", "reviewed"):
            from ozagia.integrations.ozma import storage_isolation

            git("commit", "-qm", "supplement")
            path.write_text(job.storage_product() + storage_isolation.ADDITION)
            git("add", "--", path)
            assert git("rev-parse", ":" + job.sdk_events.SUPPLEMENT) == storage_isolation.EXPANDED
            product = job.case.checksum(path.read_bytes())
        if mode == "drift":
            path.write_text("drift\n")
    git("add", "--", path)
    git("commit", "-qm", "new")
    head = git("rev-parse", "HEAD")
    parent = git("rev-parse", "HEAD^")
    tree = git("rev-parse", "HEAD^{tree}")
    path.write_text("pending\n")
    monkeypatch.setattr(
        m.retention,
        "compare",
        lambda root, rev: dict(
            files=m.retention.FILES
            if rev == parent and mode == "role"
            else {job.case.PATH: m.retention.REVERSE_TEST}
        ),
    )
    calls = []

    def wake(root):
        assert root != tmp_path
        current = job.git(root, "rev-parse", "HEAD").decode().strip()
        calls.append(current)
        if current == parent:
            if mode in ("isolation", "wrong_proposal", "review_rejected", "reviewed"):
                return dict(
                    status="passed",
                    revision=parent,
                    task="verify",
                    proposal=dict(
                        status="review_required",
                        candidate_tree=tree,
                        product=product if mode != "wrong_proposal" else "wrong",
                    ),
                )
            if mode != "role":
                return dict(status="passed", task="verify", revision=parent, storage=None)
            return dict(status="passed", task="preview", candidate_tree=tree)
        if len(calls) == 2:
            raise InterruptedError()
        return dict(
            status="passed",
            revision=head,
            storage=dict(status="passed", revision=head),
            readback=dict(candidate_tree_match=True, exact_single_file=True, integrated_tree=tree),
        )

    monkeypatch.setattr(job.sdk_events, "wake", wake)
    original = job.git

    def strict_git(repo, *args):
        if args[:3] == ("update-ref", "--no-deref", "HEAD"):
            previous = (repo / ".git/HEAD").read_text().strip()
            if previous.startswith("ref:"):
                assert args[3:] == (parent,)
            else:
                assert args[3:] == (head, parent)
        return original(repo, *args)

    monkeypatch.setattr(job, "git", strict_git)
    if mode.startswith("review"):
        attempts = []

        def review(repo, base, proposal, observed, guard):
            guard()
            assert base == parent and observed == tree
            attempts.append(proposal is None)
            return dict(base=parent, tree=tree, product=product, verified=mode == "reviewed")

        if mode == "review_rejected":
            for field in ("base", "tree", "product"):

                def mismatch(*args):
                    result = dict(base=parent, tree=tree, product=product, verified=True)
                    result[field] = "wrong"
                    return result

                with pytest.raises(PermissionError):
                    job.rehearse(tmp_path, review=mismatch)
            with pytest.raises(PermissionError):
                job.rehearse(tmp_path, review=review)
            (scratch,) = tmp_path.glob(".ozagia/sdk-rehearsals/*/scratch")
            assert original(scratch, "rev-parse", "HEAD").decode().strip() == parent
            assert calls == [parent] * 4
        else:
            with pytest.raises(InterruptedError):
                job.rehearse(tmp_path, review=review)
            with pytest.raises(PermissionError):
                job.rehearse(
                    tmp_path,
                    review=lambda *_: dict(base=parent, tree=tree, product="wrong", verified=True),
                )
            assert calls == [parent, head]
            assert job.rehearse(tmp_path, review=review)["assessment"]["verified"]
            assert attempts == [False, True]
        return
    if mode == "wrong_proposal":
        with pytest.raises(PermissionError):
            job.rehearse(tmp_path)
        assert calls == [parent]
        return
    if mode == "drift":
        with pytest.raises(PermissionError):
            job.rehearse(tmp_path)
        assert not calls
        return
    with pytest.raises(InterruptedError):
        job.rehearse(tmp_path)
    assert job.rehearse(tmp_path)["rollback_revision"] == parent
    assert not job.rehearse(tmp_path)["published"]
    assert (
        calls == [parent, head, head, head]
        and git("rev-parse", "HEAD") == head
        and path.read_text() == "pending\n"
    )
    (tmp_path / "PAUSE").touch()
    with pytest.raises(PermissionError):
        job.rehearse(tmp_path)


def test_private_tree_preserves_checkout(tmp_path):
    import subprocess
    from ozagia.integrations.ozma import sdk_reverse_case as case

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                tmp_path,
                "-c",
                "user.name=test",
                "-c",
                "user.email=t@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ]
        )

    git("init", "-q", "--template=")
    path = tmp_path / case.PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(b"old\n")
    git("add", "--", case.PATH)
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD").decode().strip()
    path.write_bytes(b"new\n")
    git("add", "--", case.PATH)
    patch = git("diff", "--cached")
    tree = git("write-tree").decode().strip()
    path.write_bytes(b"unrelated\n")
    assert case.candidate_tree(tmp_path, base, patch, b"new\n") == tree
    with pytest.raises(PermissionError):
        case.candidate_tree(tmp_path, base, patch, b"wrong\n")
    assert git("diff", "--cached") == patch and path.read_bytes() == b"unrelated\n"


@pytest.mark.parametrize("fault", ["none", "extra", "changed", "missing", "tree"])
def test_event_readback(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_events as events
    import difflib

    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    parent = "a" * 40
    head = "b" * 40
    rev = parent
    path = events.case.PATH
    before = b"one\ntwo\nthree\n"
    after = b"one\ntwo\nadded\nthree\n"
    patch = "".join(
        difflib.unified_diff(
            before.decode().splitlines(True),
            after.decode().splitlines(True),
            "a/" + path,
            "b/" + path,
        )
    )

    def git(root, command, *args):
        if command == "rev-parse":
            return rev.encode()
        if command == "rev-list":
            return (head + " " + parent).encode()
        if command == "show":
            return before if args[0].startswith(parent) else after
        assert command == "diff"
        return path.encode() + b"\0" + (b"extra\0" if fault == "extra" else b"")

    def files(*_):
        data = m.retention.FILES.copy()
        if rev == head:
            data[path] = m.retention.REVERSE_TEST
        return dict(files=data)

    def solo(root, preview):
        return dict(
            revision=rev,
            **files(),
            status="passed",
            acceptance=None,
            independent_review=False,
            dispatch_authorized=False,
            preview=patch,
            candidate_tree=head if fault == "none" else "d" * 40,
            rollback=events.case.checksum(before),
            negative_control=True,
            passed=[events.case.CASE] + [str(i) for i in range(12)],
        )

    monkeypatch.setattr(m.retention.migration_delivery, "original", git)
    monkeypatch.setattr(m.retention, "compare", files)
    monkeypatch.setattr(m, "solo", solo)
    if fault != "missing":
        prior = events.wake(tmp_path)
    rev = head
    if fault in ("changed", "tree"):
        if fault == "changed":
            after += b"different\n"
        with pytest.raises(PermissionError):
            events.wake(tmp_path)
        return
    result = events.wake(tmp_path)["readback"]
    if fault == "missing":
        assert result is None
    else:
        assert result["candidate_tree_match"] == (fault == "none")
        assert result["preview_record"] == prior["record"] and result["exact_single_file"] == (
            fault == "none"
        )
        assert events.wake(tmp_path)["readback"] == result


@pytest.mark.parametrize("mode", ["continuous", "once", "failed", "stopped"])
def test_local_git_events(tmp_path, monkeypatch, mode):
    import subprocess
    import shutil
    from ozagia.integrations.ozma import sdk_events as events

    if not all(shutil.which(tool, path="/usr/bin") for tool in ("inotifywait", "setpriv")):
        pytest.skip("requires inotifywait and setpriv")
    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                tmp_path,
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ]
        )

    git("init", "-q", "--template=")
    git("commit", "--allow-empty", "-qm", "first")
    branch = git("symbolic-ref", "HEAD").decode().strip()
    assert tmp_path / ".git" / branch in events.git_inputs(tmp_path)
    calls = []

    def wake(root):
        calls.append(git("rev-parse", "HEAD"))
        if len(calls) == 1:
            git("commit", "--allow-empty", "-qm", "second")
        else:
            (root / "STOP").touch()
        return dict(status="passed")

    if mode == "stopped":
        (tmp_path / "STOP").touch()
    monkeypatch.setattr(
        events, "wake", wake if mode != "failed" else lambda root: dict(wake(root), status="held")
    )
    assert events.watch(tmp_path, once=mode != "continuous") == (2 if mode == "failed" else 0)
    assert len(calls) == len(set(calls)) == {"continuous": 2, "stopped": 0}.get(mode, 1)
    with events.owner(tmp_path) as checkout:
        assert checkout == tmp_path


@pytest.mark.parametrize("mode", ["success", "failure", "pause", "move"])
def test_event_selection(tmp_path, monkeypatch, mode):
    from ozagia.integrations.ozma import sdk_events as events
    from io import StringIO

    rev = "a" * 40
    calls = []
    files = dict(m.retention.FILES)
    monkeypatch.delenv("OZAGIA_STATE_DIR", raising=False)
    monkeypatch.setattr(m.retention.migration_delivery, "original", lambda *_: rev.encode())
    monkeypatch.setattr(m.retention, "compare", lambda *_: dict(files=files.copy()))

    def solo(root, preview):
        nonlocal rev
        calls.append(preview)
        if mode == "failure":
            raise ValueError("no result")
        if mode == "move":
            rev = "c" * 40
        return dict(
            revision=rev,
            files=files.copy(),
            status="passed",
            independent_review=False,
            dispatch_authorized=False,
            acceptance=None,
        )

    monkeypatch.setattr(m, "solo", solo)
    with pytest.raises(ValueError):
        events.listen(tmp_path, StringIO("arbitrary command\n"))
    if mode == "pause":
        (tmp_path / "PAUSE").touch()
        with pytest.raises(PermissionError):
            events.wake(tmp_path)
        assert calls == []
        return
    first = events.wake(tmp_path)
    if mode != "success":
        assert first["status"] == "held"
        rev = "a" * 40
        assert events.wake(tmp_path)["status"] == "held" and calls == [True]
        return
    assert not first["reused"] and first["task"] == "preview"
    assert events.wake(tmp_path) == dict(first, reused=True)
    rev = "b" * 40
    files[m.retention.TEST_PATH] = m.retention.REVERSE_TEST
    assert events.wake(tmp_path)["task"] == "verify"
    assert calls == [True, False]


@pytest.mark.parametrize("mode", ["ok", "missing", "pause", "changed"])
def test_solo_checkout(tmp_path, monkeypatch, capsys, mode):
    import json
    from ozagia import check

    revision = "a" * 40
    monkeypatch.setattr(m.retention.migration_delivery, "original", lambda *_: revision.encode())
    monkeypatch.setattr(m.retention, "compare", lambda *_: dict(files=m.retention.FILES))

    def run(root, rev):
        nonlocal revision
        if mode == "missing":
            raise FileNotFoundError()
        if mode == "changed":
            revision = "b" * 40
        assert mode != "pause"
        return dict(passed=["test"])

    monkeypatch.setattr(m, "checkout_tests", run)
    if mode == "pause":
        (tmp_path / "PAUSE").touch()
    rc = check.main(["--sdk-roles", "--json", "--root", str(tmp_path)])
    assert rc == (0 if mode == "ok" else 2)
    assert not (tmp_path / ".ozagia").exists()
    if mode in ("missing", "ok"):
        result = json.loads(capsys.readouterr().out)
        assert result["verification"] == "self-check" and not result["independent_review"]
        assert result["ci"] is None and result["acceptance"] is None and len(result["files"]) == 5


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_MOCK_START_MS", str(time.time_ns() // 1000000))
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    return root


def test_local_role_exclusion(folder):
    writer = m.local_session(folder, "writer", lambda: False)
    lease = writer.acquire("writer", 30000, request_id="first")
    with pytest.raises(PermissionError):
        writer.acquire("writer", 30000, request_id="overlap")
    writer.release(lease, request_id="done")
    with pytest.raises(PermissionError):
        writer.acquire("review", 30000, request_id="self")
    with pytest.raises(PermissionError):
        writer.fenced(lease, "project", lambda *_: pytest.fail())
    checked = m.leased(folder, "review", lambda: False, lambda: "checked")
    assert checked["agent"] == "mock.review" and checked["acceptance"] is None


def test_private_candidate_and_rollback(folder, monkeypatch):
    from ozagia.integrations.ozma import sdk_reverse_case as case

    base = b"""class RoleTests:
    def test_writer_and_checker_conflict_survives_restart_and_aliases(self):
        self.claim("author", "reviewer")

    def test_revision_replay_and_takeover(self):pass
"""
    monkeypatch.setattr(m.retention.sdk_tip, "tracking", lambda _: folder / "a/b/c/d/e")
    monkeypatch.setattr(m.retention.migration_delivery, "original", lambda *_: base)
    calls = []

    def test(state, rev, *, candidate=None, control=False):
        calls.append((candidate is not None, control))
        if candidate:
            assert b'self.claim("reviewer", "author")' in candidate
        return True if control else dict(passed=["a", case.CASE] if candidate else ["a"])

    monkeypatch.setattr(m, "sdk_tests", test)
    rows = []
    for role in m.ROLES:
        rows.append(case.run(role, folder, None, "b" * 40, lambda: False, rows))
    case.reopen(folder, rows)
    assert calls == [(False, False), (True, False), (True, True)]
    assert rows[-1]["rollback"] == case.checksum(base) and not rows[-1]["integrated"]
    (folder / "sdk-review.patch").write_bytes(b"changed")
    with pytest.raises(PermissionError):
        case.reopen(folder, rows)


@pytest.mark.parametrize("fault", ["none", "failure", "pause", "changed"])
def test_local_restart(folder, monkeypatch, fault):
    state = folder.parent / "state"
    state.mkdir()
    observation = dict(snapshot="a" * 64, revision="b" * 40, record="c" * 64)
    monkeypatch.setattr(m.retention, "reconcile", lambda state: observation)
    calls = []

    def verify(state, rev):
        calls.append("test")
        if fault == "failure":
            raise ValueError("failed")
        return dict(revision=rev)

    report = dict(observation, verified=True)

    def compare(*args, **kwargs):
        calls.append("compare")
        return report.copy()

    monkeypatch.setattr(m, "sdk_tests", verify)
    monkeypatch.setattr(m.ci, "reconcile", compare)

    def step():
        return m.stage(folder, state, None, None, "d" * 64)

    assert not step()
    if fault == "pause":
        (state / "PAUSE").touch()
    if fault in ("failure", "pause"):
        for _ in range(2):
            with pytest.raises(PermissionError):
                step()
        assert calls == (["test"] if fault == "failure" else [])
        return
    assert not step() and not step() and step()
    if fault == "changed":
        report["verified"] = False
        with pytest.raises(PermissionError):
            step()
    else:
        assert step()
    assert calls.count("test") == 1
    assert len((folder / "stream-events.jsonl").read_text().splitlines()) == 3
    with closing(sqlite3.connect(folder / "mock-leases.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM delta_ledger").fetchone() == (6,)
        assert db.execute(
            "SELECT count(*) FROM role_current WHERE lease IS NOT NULL"
        ).fetchone() == (0,)


@pytest.mark.parametrize('change',['replace','symlink','STOP','PAUSE'])
def test_dependent_checkout_guard(tmp_path,change):
    from ozagia.integrations.ozma import sdk_events as events
    path=tmp_path/'checkout'
    path.mkdir()
    with events.dependent_owner(path) as check:
        assert check(lambda:'ready')=='ready'
        if change in ('replace','symlink'):
            prior=path.rename(tmp_path/'prior')
            if change=='replace':
                path.mkdir()
            else:
                path.symlink_to(prior)
        else:
            (path/'.ozagia').mkdir()
            (path/'.ozagia'/change).touch()
        with pytest.raises(PermissionError):
            check(lambda:pytest.fail('changed checkout admitted'))


@pytest.mark.parametrize('fault',['ok','passed','failure','other','code','missing','lease','archive','dispatch'])
def test_recovery_requires_empty_native_inventory(fault):
    from ozagia.integrations.ozma import sdk_os as m
    from types import SimpleNamespace
    diagnostic=m.failure_summary(SimpleNamespace(stdout=b'no inventory',returncode=101),handoff=True)
    row=dict(status='held',reason='OS test inventory incomplete',revision=m.HANDOFF_REVISION,
             sdk_revision='sdk',archive=m.ARCHIVES[m.HANDOFF_REVISION],host_lease=None,acceptance=None,
             dispatch_authorized=False,live_handover=False,diagnostic=diagnostic)
    if fault=='ok':
        m.missing_inventory(row,'sdk')
        return
    if fault=='passed':
        diagnostic['passed_count']=1
    if fault=='failure':
        diagnostic['failed']=[m.TESTS[0]]
    if fault=='other':
        diagnostic['unexpected_count']=1
    if fault=='code':
        diagnostic['exit_code']=1
    if fault=='missing':
        diagnostic['missing'].pop()
    if fault=='lease':
        row['host_lease']='invalid'
    if fault=='archive':
        row['archive']='other'
    if fault=='dispatch':
        row['dispatch_authorized']=True
    with pytest.raises(PermissionError):
        m.missing_inventory(row,'sdk')


@pytest.mark.parametrize('fault',['ok','failed','other','wrong_merge','wrong_parent','missing','changed','lease','authority'])
def test_reconciled_os_keeps_other_holds(fault):
    from ozagia.integrations.ozma import sdk_os as m
    from types import SimpleNamespace
    diagnostic=m.failure_summary(SimpleNamespace(stdout=b'no inventory',returncode=101),handoff=True)
    prior=dict(status='held',reason='OS test inventory incomplete',record='old',revision=m.HANDOFF_REVISION,
               sdk_revision='sdk',archive=m.ARCHIVES[m.HANDOFF_REVISION],host_lease=None,acceptance=None,
               dispatch_authorized=False,live_handover=False,diagnostic=diagnostic)
    holds={name:dict(status='held') for name in ('ozmaos','os_push','os_pull_request','media')}
    checks=dict(ozmaos=prior,revision='sdk',os_runs={n:dict(status='held') for n in ('push','pull_request')})
    merged=dict(integration='matched',merge='rev',dependents=dict(merge='rev',checks=checks,holds=holds))
    local=dict(prior,record='new',tests=sorted(m.TESTS+m.HANDOFF_TESTS),status='passed',interrupted=[])
    runs={n:dict(event=n,revision=m.HANDOFF_REVISION,dispatch_authorized=False,approval=None,acceptance=None,
                 verified=n=='push',held_jobs=[] if n=='push' else ['cancelled']) for n in ('push','pull_request')}
    receipt=dict(original='old',source='pin',merge='rev',local=local,approval=None,acceptance=None,
                 dispatch_authorized=False,runs=runs)
    if fault=='failed':
        local['status']='held'
    if fault=='other':
        runs['push']['revision']='other'
    if fault=='wrong_merge':
        receipt['merge']='other'
    if fault=='wrong_parent':
        receipt['original']='other'
    if fault=='missing':
        del runs['push']
    if fault=='changed':
        local['tests'].pop()
    if fault=='lease':
        local['host_lease']='other'
    if fault=='authority':
        runs['push']['dispatch_authorized']=True
    if fault=='ok':
        row=m.reconcile_inventory(merged,receipt)['dependents']
        assert set(row['holds'])=={'media','os_pull_request'} and len(holds)==4
        assert row['os_recovery']['original']==prior and row['checks']['ozmaos']==local
    else:
        with pytest.raises(PermissionError):
            m.reconcile_inventory(merged,receipt)


@pytest.mark.parametrize('mode',['first','restart','mismatch','pause','partial','reported'])
def test_os_recovery_pins_original_before_replacement(tmp_path,monkeypatch,mode):
    from ozagia.integrations.ozma import sdk_os as m,merge_dependents
    from types import SimpleNamespace
    from hashlib import sha256
    import json
    tmp_path.chmod(0o700)
    sdk=tmp_path/'sdk'
    sdk.mkdir()
    os_root=tmp_path/'os'
    os_root.mkdir()
    diagnostic=m.failure_summary(SimpleNamespace(stdout=b'no inventory',returncode=101),handoff=True)
    prior=dict(status='held',reason='OS test inventory incomplete',record='a'*64,revision=m.HANDOFF_REVISION,
               sdk_revision='sdk',archive=m.ARCHIVES[m.HANDOFF_REVISION],host_lease=None,acceptance=None,
               dispatch_authorized=False,live_handover=False,diagnostic=diagnostic,reused=False,interrupted=[])
    checks=dict(ozmaos=prior,revision='sdk',record='b'*64,files={},sdk_integration=dict(status='matched'))
    merged=dict(integration='matched',merge='rev',tree='tree',dependents=dict(checks=checks),
                local_tests=dict(status='matched'),overview_transfer=dict(vacant=True))
    targets=((sdk,'sdk'),None,(os_root,m.HANDOFF_REVISION))
    monkeypatch.setattr(merge_dependents,'pinned',lambda target:(target[0],lambda:None))
    calls=[]
    def recover(checkout,root,folder,controls,source,pin,lock,coordinates,*,checkpoint):
        checkpoint()
        assert sha256(source.read_bytes()).hexdigest()==pin
        calls.append(pin)
        if len(calls)==1 and mode!='partial':
            output=tmp_path/('os-recovery-'+prior['record'])
            output.mkdir()
            (output/'source.json').write_text(json.dumps(dict(pin=pin)))
        return dict(pin=pin)
    monkeypatch.setattr(m,'recover_inventory',recover)
    monkeypatch.setattr(m,'reconcile_inventory',lambda row,receipt:receipt)
    def run():return m.resume_inventory(merged,targets,[],tmp_path,tmp_path/'lock',lambda:None)
    if mode=='pause':
        (tmp_path/'PAUSE').touch()
    if mode=='reported':
        diagnostic['passed_count']=1
    if mode in ('pause','reported'):
        assert 'os_recovery_hold' in run() and not calls
        return
    original=run()
    assert len(calls)==1
    prior['reused']=True
    if mode=='mismatch':
        merged['merge']='different'
    if mode in ('partial','mismatch'):
        assert 'os_recovery_hold' in run() and len(calls)==1
    elif mode=='restart':
        assert run()==original and calls==[original['pin']]*2
