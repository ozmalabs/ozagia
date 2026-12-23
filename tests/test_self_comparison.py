import json
from hashlib import sha256
import pytest
from ozagia.integrations.ozma.sdk_self_check import compare, digest


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "base",
        "revision",
        "replaced",
        "wrong_pin",
        "duplicate",
        "different",
        "skipped",
        "missing",
        "unreported",
        "unsupported",
        "count",
        "timeout",
        "bool_exit",
        "bool_count",
        "null_errors",
    ],
)
def test_compare_exact_self_check(tmp_path, fault):
    file = "tests/test_file.py"
    ids = [file + "::test_one", file + "::test_two"]
    local = dict(
        status="passed",
        base="a" * 40,
        revision="b" * 40,
        selected=[file],
        reported=[file],
        unreported=[],
        skipped=ids[1:],
        inventory=digest(ids),
        total=2,
    )
    report = dict(
        integration=dict(
            base=local["base"], head=local["revision"], ozagia_source="src/ozagia/__init__.py"
        ),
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
        selection=dict(selected_files=[file]),
        counts=dict(passed=2, skipped=0, failed=0, error=0),
        tests=[dict(nodeid=name, file=file, outcome="passed") for name in ids],
    )
    if fault == "base":
        report["integration"]["base"] = "c" * 40
    if fault == "revision":
        report["integration"]["head"] = "c" * 40
    if fault == "count":
        report["counts"]["passed"] = 1
    if fault == "duplicate":
        report["tests"][0]["nodeid"] = ids[1]
    if fault == "different":
        report["tests"][0]["nodeid"] = file + "::test_other"
    if fault == "missing":
        report["tests"].pop()
    if fault == "skipped":
        report["tests"][1]["outcome"] = "skipped"
    if fault == "timeout":
        report["timed_out"] = True
    if fault == "bool_exit":
        report["exit_code"] = False
    if fault == "bool_count":
        report["counts"]["error"] = False
    if fault == "null_errors":
        report["collection_errors"] = None
    if fault in ("unreported", "unsupported"):
        report[fault + "_files"] = [file]
    raw = json.dumps(report).encode()
    path = tmp_path / "result"
    path.write_bytes(raw)
    pin = "wrong" if fault == "wrong_pin" else sha256(raw).hexdigest()
    calls = []

    def guard():
        calls.append(1)
        if fault == "replaced" and len(calls) == 2:
            other = tmp_path / "other"
            other.write_bytes(raw)
            other.replace(path)

    if fault == "none":
        result = compare(local, path, pin, guard)
        assert result["separately_passed"] == local["skipped"] == ids[1:]
        assert not result["independent_review"] and result["acceptance"] is None
    else:
        with pytest.raises(PermissionError):
            compare(local, path, pin, guard)
