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
