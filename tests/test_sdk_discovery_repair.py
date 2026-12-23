from hashlib import sha256
import pytest
from ozagia.core import sdk_discovery_repair as repair

SOURCE = """import pytest
pytest.importorskip('PyQt5.QtWidgets')
def test_one():
    x = NativeTable("qt5", model())
def test_both(toolkit):
    pytest.importorskip("gi" if toolkit == "gtk4" else "PyQt5")
    x = NativeTable(toolkit, model())
"""


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "unconfirmed",
        "wrong_job",
        "changed",
        "revision",
        "task",
        "authority",
        "mixed",
        "failed",
        "infrastructure",
    ],
)
def test_scoped_preview(tmp_path, fault):
    path = tmp_path / repair.PATH
    path.parent.mkdir(parents=True)
    data = SOURCE.replace('"qt5"', '"other"') if fault == "mixed" else SOURCE
    path.write_text(data)
    base = sha256(data.encode()).hexdigest()
    packet = dict(
        snapshot="a" * 64,
        revision="b" * 40,
        dispatch_authorized=False,
        task=dict(id="ozma-sdk:ci:test_program_table"),
    )
    diagnostic = dict(
        snapshot=packet["snapshot"],
        revision=packet["revision"],
        capture="c" * 64,
        verified=False,
        repair_authorized=False,
        dispatch_authorized=False,
        failed_steps=[
            dict(workflow="Core draft conformance", job=k, name=v, run=1)
            for k, v in repair.JOBS.items()
        ],
    )
    if fault == "wrong_job":
        diagnostic["failed_steps"].pop()
    if fault == "authority":
        diagnostic["repair_authorized"] = True
    if fault == "revision":
        packet["revision"] = "d" * 40
    if fault == "task":
        packet["task"]["id"] = "other"
    pin = repair.digest(diagnostic)
    if fault == "changed":
        diagnostic["capture"] = "d" * 64

    def check(raw):
        if fault == "unconfirmed":
            return []
        if fault == "infrastructure":
            return None
        return [repair.FAILURE] if raw == data.encode() or fault == "failed" else []

    def run():
        return repair.preview(
            tmp_path, packet, diagnostic, base=base, diagnostic_pin=pin, reproduce=check
        )

    if fault in ("none", "mixed", "failed"):
        report, text = run()
        assert not report["repair_authorized"] and len(report["attempts"]) == 1
        if fault == "none":
            assert report["status"] == "review_required" and text.count("PyQt5.QtWidgets") == 2
            assert all(not repair.skip(n) for n in repair.ast.parse(text).body)
        else:
            assert text is None and report["status"] == "blocked"
    else:
        with pytest.raises(ValueError):
            run()
    assert path.read_text() == data


@pytest.mark.parametrize("fault", ["none", "skip", "mismatch", "stop", "missing", "changed"])
def test_incident_worklist_restart(tmp_path, fault):
    tmp_path.chmod(0o700)
    from ozagia.core.work_generation import Worklist
    from ozagia.core import sdk_repair_worklist as jobs

    path = tmp_path / repair.PATH
    path.parent.mkdir(parents=True)
    path.write_text(SOURCE)
    base = sha256(path.read_bytes()).hexdigest()
    snapshot = "a" * 64
    event = dict(
        snapshot=snapshot,
        revision="b" * 40,
        capture="c" * 64,
        verified=False,
        repair_authorized=False,
        dispatch_authorized=False,
        failed_steps=[
            dict(workflow="Core draft conformance", job=k, name=v, run=1)
            for k, v in repair.JOBS.items()
        ],
    )
    calls = []
    held = False

    def reproduce(data):
        nonlocal held
        calls.append("import")
        if fault == "stop":
            held = True
        return [repair.FAILURE] if data == SOURCE.encode() else []

    def verify(data):
        calls.append("verify")
        return dict(
            verifier="d" * 64,
            product=sha256(data).hexdigest(),
            passed=jobs.TESTS[:-1] if fault == "missing" else jobs.TESTS,
            failed=[],
            skipped=["test"] if fault == "skip" else [],
        )

    def readback(rev, name):
        calls.append("read")
        assert rev == "e" * 40 and name == repair.PATH
        return (
            b"wrong" if fault == "mismatch" else repair.strategy(SOURCE, (repair.FAILURE,)).encode()
        )

    import json

    journal = tmp_path / "stream-events.jsonl"
    journal.touch()

    def allocate(tasks, done):
        row = dict(
            snapshot=snapshot,
            selected=[t["id"] for t in tasks],
            dispatch_authorized=False,
            next_ms=None,
            deferred={},
        )
        with journal.open("a") as stream:
            print(json.dumps(row), file=stream)
        return row

    for _ in range(5):
        work = Worklist(tmp_path, snapshot, allocate, require_journal=True)
        if not calls and fault == "none":
            tmp_path.chmod(0o755)
            with pytest.raises(ValueError):
                jobs.register(
                    work,
                    tmp_path,
                    event,
                    diagnostic_pin=repair.digest(event),
                    base=base,
                    reproduce=reproduce,
                    verify=verify,
                    verifier_pin="d" * 64,
                    integration="e" * 40,
                    readback=readback,
                    stopped=lambda: held,
                )
            tmp_path.chmod(0o700)
            assert not work.pending
        keys = jobs.register(
            work,
            tmp_path,
            event,
            diagnostic_pin=repair.digest(event),
            base=base,
            reproduce=reproduce,
            verify=verify,
            verifier_pin="d" * 64,
            integration="e" * 40,
            readback=readback,
            stopped=lambda: held,
        )
        if fault == "changed":
            path.write_text("changed")
        work.execute()
        if fault in ("stop", "changed"):
            break
    if fault == "none":
        assert calls == ["import", "import", "verify", "read"] and len(keys) == 3
        assert not work.results[keys[-1]]["live_handover"]
    else:
        assert work.records[keys[-1]]["status"] == "blocked"
        if fault != "mismatch":
            assert "read" not in calls
        if fault in ("stop", "changed"):
            assert len(calls) <= 1
