import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ozagia.program_graph import storage
from ozagia.edit import txn


_EXAMPLE = Path(__file__).parents[1] / "examples" / "program-graph"


def _cli(root, *args, check=True):
    result = subprocess.run(
        [sys.executable, "-m", "ozagia.program_graph", "--root", str(root), *map(str, args)],
        capture_output=True,
        text=True,
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result


def _status(root):
    result = _cli(root, "status", check=False)
    assert result.returncode in (0, 1), result.stderr
    return json.loads(result.stdout)


def _cargo(root, succeeds):
    result = subprocess.run(
        ["cargo", "test", "--locked", "--offline"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is succeeds, result.stdout + result.stderr
    if not succeeds:
        assert "admission_boundary ... FAILED" in result.stdout


@pytest.mark.skipif(not shutil.which("cargo"), reason="requires cargo")
def test_program_graph_cli_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("CARGO_TARGET_DIR", str(tmp_path / "target"))
    root = tmp_path / "program-graph"
    shutil.copytree(_EXAMPLE, root, ignore=shutil.ignore_patterns("target", ".ozagia"))

    before_status = _status(root)
    assert not before_status["drift"]
    assert json.loads(_cli(root, "inspect", "src/lib.rs").stdout)
    projected = _cli(root, "project").stdout.encode()
    assert projected == (root / "src/lib.rs").read_bytes()
    head = before_status["head"]
    token = next(
        t for t in before_status["tokens"] if t["kind"] == "integer_literal" and t["value"] == "8"
    )

    preview = json.loads(
        _cli(root, "edit", "integer", token["id"], "8", "9", "--expected", head).stdout
    )
    assert preview["diff"]
    assert (root / "src/lib.rs").read_bytes() == projected
    assert _status(root)["head"] == head
    _cargo(root, True)

    applied = json.loads(
        _cli(root, "edit", "integer", token["id"], "8", "9", "--expected", head, "--apply").stdout
    )
    changed_head = applied["head"]
    assert b"9" in (root / "src/lib.rs").read_bytes()
    _cargo(root, False)
    metadata = tmp_path / "metadata.json"
    metadata.write_bytes(
        subprocess.check_output(
            ["cargo", "metadata", "--offline", "--locked", "--format-version", "1"], cwd=root
        )
    )
    plan = json.loads(
        _cli(root, "plan", metadata, "--target", "host", "--toolchain", "stable").stdout
    )
    assert plan["revision"] == changed_head and plan["changed"] == [token["id"]]
    assert plan["contracts"][0]["test"] == "admission_boundary"
    assert (
        _cli(
            root, "edit", "integer", token["id"], "8", "9", "--expected", head, check=False
        ).returncode
        != 0
    )

    source = root / "src/lib.rs"
    edited = source.read_bytes()
    source.write_bytes(edited.replace(b"9", b"8", 1))
    drifted = _status(root)
    assert drifted["drift"]
    reconciled = _cli(
        root,
        "reconcile",
        "--expected",
        changed_head,
        "--source-sha256",
        drifted["source_sha256"],
        "--apply",
    )
    assert not json.loads(reconciled.stdout)["drift"]
    assert source.read_bytes() == edited
    _cargo(root, False)
    restored = _cli(
        root, "restore", changed_head, "--expected", changed_head, "--apply", check=False
    )
    assert restored.returncode != 0
    source.write_bytes(edited)
    final_status = _status(root)
    restored = _cli(root, "restore", head, "--expected", final_status["head"], "--apply")
    assert json.loads(restored.stdout)["head"] != final_status["head"]
    _cargo(root, True)


def test_program_graph_cli_recovers_partial_two_file_write(tmp_path, monkeypatch):
    root = tmp_path / "program-graph"
    shutil.copytree(_EXAMPLE, root, ignore=shutil.ignore_patterns("target", ".ozagia"))
    original = txn.write_source
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated source write failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(txn, "write_source", fail_second)
    status = _status(root)
    token = next(
        t for t in status["tokens"] if t["kind"] == "integer_literal" and t["value"] == "8"
    )
    from ozagia.program_graph import model

    candidate = model.edit(
        storage.load(root),
        status["head"],
        [{"op": "integer", "id": token["id"], "before": "8", "after": "9"}],
    )
    with pytest.raises(OSError, match="simulated"):
        storage.commit(root, status["head"], candidate, apply=True)
    assert calls == 2
    assert storage.status(root)["drift"]
    assert storage.load(root)["head"] != status["head"]

    monkeypatch.setattr(txn, "write_source", original)
    drift = storage.status(root)
    fixed = _cli(
        root,
        "reconcile",
        "--expected",
        drift["head"],
        "--source-sha256",
        drift["source_sha256"],
        "--apply",
    )
    assert not json.loads(fixed.stdout)["drift"]
    assert not storage.status(root)["drift"]
