import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


pytestmark = pytest.mark.skipif(
    not os.getenv("G07_BRIDGE"), reason="requires pinned v74 and Rust fixture"
)
DRIVER = Path(__file__).with_name("g07_lifecycle.py")


def client(root, *args, code=0):
    proc = subprocess.run(
        [sys.executable, "-B", DRIVER, *args], cwd=root, capture_output=True, timeout=30
    )
    assert proc.returncode == code, proc.stderr.decode()
    return json.loads(proc.stdout) if not code else proc.stderr.decode()


@pytest.fixture
def interrupted(tmp_path):
    tmp_path.chmod(0o700)
    client(tmp_path, "begin", os.environ["G07_PORTFOLIO"], code=73)
    return tmp_path


def test_restart(interrupted):
    root = interrupted
    product = root / "consumer.json"
    before = product.stat()
    journal = root / "g07-fixture.jsonl"
    prefix = journal.read_bytes()
    pending = client(root, "read")
    assert pending["cursor"] == 3 and pending["status"] == "uncertain"
    assert pending["ready"] == [] and not pending["verified_fixture"]
    assert journal.read_bytes() == prefix
    assert pending["trace"]["real_admission"] == "InvalidApprovalReference"
    assert pending["claim"]["admission"]["readiness"] == "unknown"
    assert pending == client(root, "replay")
    # Remove the whole edit backup tree from the recovery path.
    (root / ".ozagia").rename(root / "unused-backup")
    result = client(root, "resume")
    assert result["cursor"] == 6 and result["revision"] == 1
    assert result["ready"] == ["G09"] and result["verified_fixture"]
    assert result["owner_acceptance"] is None
    assert not any(result[k] for k in ("dispatch_authorized", "integrated", "live_handover"))
    assert result["rows"][2]["acknowledgement"] == "lost"
    assert result["commit"] == result["verdict"]
    after = journal.read_bytes()
    assert after.startswith(prefix)
    assert client(root, "resume") == client(root, "read") == result
    assert client(root, "replay") == result
    assert journal.read_bytes() == after and not (root / ".ozagia").exists()
    assert (before.st_ino, before.st_mtime_ns) == (
        product.stat().st_ino,
        product.stat().st_mtime_ns,
    )
    print(
        json.dumps(
            dict(
                path=str(root),
                head=result["head"],
                runner=result["claim"]["receipt"],
                receipt=result["commit"],
                ready=result["ready"],
            )
        )
    )


def test_changed_effect_and_journal_only_replay(interrupted):
    result = client(interrupted, "resume")
    product = interrupted / "consumer.json"
    product.write_bytes(b"{}")
    assert "changed effect" in client(interrupted, "read", code=1)
    product.unlink()
    (interrupted / ".ozagia").rename(interrupted.parent / "removed-backups")
    assert client(interrupted, "replay") == result
    journal = interrupted / "g07-fixture.jsonl"
    journal.write_bytes(journal.read_bytes().replace(b'"accepted"', b'"rejected"'))
    assert "CorruptJournal" in client(interrupted, "replay", code=1)


def test_rollback_copy_refuses_stale_verdict_and_second_restore(interrupted):
    from ozagia.core.connected_fixture import inspect, only_backup, ORIGINAL, PRODUCT, restored

    product = interrupted / "consumer.json"
    result = client(interrupted, "resume")
    proof = inspect(interrupted)
    backup = only_backup(interrupted, ORIGINAL)
    backup.rename(interrupted / "fixture-original.bin")
    (interrupted / ".ozagia").rename(interrupted / "old-state")
    client(interrupted, "restore-copy", code=74)
    assert product.read_bytes() == b"{}\n"
    assert restored(interrupted, proof)["prior"] == PRODUCT
    assert client(interrupted, "replay") == result
    before = product.stat()
    for action in ("consume", "resume"):
        assert "changed effect" in client(interrupted, action, code=1)
    assert "already attempted" in client(interrupted, "restore-copy", code=1)
    assert product.stat().st_ino == before.st_ino
    assert restored(interrupted, proof)["restored"] == ORIGINAL


def test_rejection(interrupted):
    (interrupted / "consumer.json").write_bytes(b'{"ci":"passed"}')
    result = client(interrupted, "resume")
    assert result["rows"][-1]["data"]["result"] == "rejected"
    assert not result["verified_fixture"] and not result["ready"] and result["commit"] is None
    assert client(interrupted, "resume") == result


def test_revocation(interrupted):
    assert client(interrupted, "revoke")["cancelled"]
    assert "revoked" in client(interrupted, "resume", code=1)


def test_pause_steer_and_recover_without_commit(interrupted):
    from ozagia.core.connected_fixture import inspect_controls, digest
    import shutil

    original = interrupted / "original"
    original.mkdir(mode=0o700)
    for name in ("consumer.json", "g07-fixture.jsonl"):
        shutil.copy2(interrupted / name, original / name)
    client(original, "resume")
    product = interrupted / "consumer.json"
    before = product.stat()
    paused = client(interrupted, "pause")
    assert paused["coordinator"]["epoch"] == 1 and not paused["cancelled"]
    assert "paused" in client(interrupted, "resume", code=1)
    assert client(interrupted, "read")["head"] == paused["head"]
    assert client(interrupted, "verify-only")["coordinator"]["epoch"] == 2
    assert "paused" in client(interrupted, "consume", code=1)
    assert client(interrupted, "continue")["coordinator"]["epoch"] == 3
    verified = client(interrupted, "resume")
    assert verified["verified_fixture"] and verified["revision"] == 0 and verified["commit"] is None
    assert verified["coordinator"]["directive"] == "verify-only" and verified["ready"] == []
    assert client(interrupted, "resume") == client(interrupted, "replay") == verified
    assert "dependent blocked" in client(interrupted, "consume", code=1)
    proc = subprocess.run(
        [os.environ["G07_BRIDGE"]],
        cwd=interrupted,
        capture_output=True,
        timeout=10,
        input=json.dumps(
            dict(op="commit", runner=verified["claim"]["receipt"], cursor=verified["cursor"])
        ).encode(),
    )
    assert proc.returncode != 0 and b"verify-only directive" in proc.stderr
    assert client(interrupted, "read") == verified
    assert client(interrupted, "revoke")["coordinator"]["epoch"] == 4
    assert "revoked" in client(interrupted, "resume", code=1)
    assert inspect_controls(original, interrupted)["revision"] == 0
    journal = interrupted / "g07-fixture.jsonl"
    saved = journal.read_bytes().splitlines(keepends=True)
    for index, field in ((4, "approval_ref"), (6, "scope"), (7, "attempt_id")):
        head = json.loads(saved[index - 1])["hash"]
        with journal.open("wb") as out:
            out.writelines(saved[:index])
            for i, line in enumerate(saved[index:], index):
                row = json.loads(line)
                if i == index:
                    row["event"][field] = "changed"
                row.pop("hash")
                row["prev_hash"] = head
                head = digest(row)
                out.write(json.dumps(dict(row, hash=head)).encode() + b"\n")
        with pytest.raises(ValueError):
            inspect_controls(original, interrupted)
    assert (before.st_ino, before.st_mtime_ns) == (
        product.stat().st_ino,
        product.stat().st_mtime_ns,
    )


def test_missing_effect(interrupted):
    (interrupted / "consumer.json").write_bytes(b"{}\n")
    assert "effect unresolved" in client(interrupted, "resume", code=1)
    assert client(interrupted, "read")["cursor"] == 3


def test_changed_runner(interrupted, monkeypatch):
    binary = interrupted / "different-runner"
    binary.write_bytes(Path(os.environ["G07_BRIDGE"]).read_bytes() + b"different")
    binary.chmod(0o700)
    monkeypatch.setenv("G07_BRIDGE", str(binary))
    assert "runner changed" in client(interrupted, "resume", code=1)


def test_consumer_joins_committed_evidence_without_writes(interrupted):
    assert "dependent blocked" in client(interrupted, "consume", code=1)
    producer = client(interrupted, "resume")
    journal = interrupted / "g07-fixture.jsonl"
    before = journal.read_bytes()
    result = client(interrupted, "consume")["consumer"]
    assert result["task"] == "G09" and result["receipt"] == producer["commit"]
    assert result["owner_evidence"] == "unobservable" and result["real_dependent"] == "blocked"
    assert result["fixture_result"] == "passed" and not result["dispatch_authorized"]
    assert client(interrupted, "consume")["consumer"] == result
    assert journal.read_bytes() == before
    (interrupted / "consumer.json").write_bytes(b"{}")
    assert "changed effect" in client(interrupted, "consume", code=1)


def test_rejected_producer_cannot_activate_worker(interrupted):
    (interrupted / "consumer.json").write_bytes(b'{"ci":"passed"}')
    assert not client(interrupted, "resume")["ready"]
    assert "dependent blocked" in client(interrupted, "consume", code=1)


def test_consumer_independently_refuses_stale_revision_and_wrong_receipt(interrupted):
    state = client(interrupted, "resume")
    product = json.loads((interrupted / "consumer.json").read_bytes())
    rubric = state["rows"][3]["data"]["rubric"]
    for changed, body in [
        (state, dict(product, revision="different")),
        (dict(state, commit="other"), product),
    ]:
        result = subprocess.run(
            [sys.executable, "-IB", DRIVER.with_name("g09_consume.py")],
            input=json.dumps(dict(state=changed, product=body, rubric=rubric)).encode(),
            capture_output=True,
            timeout=10,
        )
        assert result.returncode == 1 and b"ValueError" in result.stderr and not result.stdout
