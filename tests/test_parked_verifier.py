import select
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from ozagia.harness import parked_verifier as verifier


@pytest.fixture
def job_paths(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    return tmp_path / "state" / "jobs", candidate


def _operator(tmp_path, script):
    path = tmp_path / "operator-verifier"
    path.write_text("#!/bin/sh\nset -eu\n" + script, encoding="utf-8")
    path.chmod(0o700)
    return [str(path), "work 42"]


def _terminal(directory, job_id):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        receipt = verifier.inspect(directory, job_id)
        if receipt is not None and receipt["status"] != "running":
            return receipt
        time.sleep(0.02)
    pytest.fail(f"No terminal verifier receipt: {receipt}")


def test_concurrent_launches_execute_once_in_candidate(tmp_path, job_paths, monkeypatch):
    directory, candidate = job_paths
    marker = tmp_path / "executions"
    monkeypatch.setenv("UNAPPROVED_SECRET", "not safe to inherit")
    argv = _operator(tmp_path, f'printf x >> "{marker}"\nprintf "%s\\n" "$PWD" "$1"\n'
                               'printf "%s\\n" "${UNAPPROVED_SECRET:-clean}" >&2\n')
    assert verifier.inspect(directory, "attempt-1") is None
    with ThreadPoolExecutor(max_workers=8) as pool:
        launches = [pool.submit(verifier.launch, directory, "attempt-1", argv, candidate, 5)
                    for _ in range(8)]
        assert all(f.result()["status"] in {"running", "passed"} for f in launches)
    receipt = _terminal(directory, "attempt-1")
    assert marker.read_text() == "x"
    assert receipt["status"] == "passed"
    assert receipt["exit_code"] == 0
    assert receipt["output"] == f"{candidate}\nwork 42\nclean\n"
    assert 0 < receipt["started_ms"] <= receipt["finished_ms"]
    assert receipt["elapsed_ms"] >= 0
    assert verifier.launch(directory, "attempt-1", argv, candidate, 5) == receipt


def test_receipt_survives_controller_death(tmp_path, job_paths):
    directory, candidate = job_paths
    release = tmp_path / "release"
    argv = _operator(tmp_path, f'while [ ! -e "{release}" ]; do sleep 0.02; done\n'
                               'printf "retained output\\n"\nexit 11\n')
    controller = subprocess.Popen(
        [sys.executable, "-c", """
import signal
import sys
from ozagia.harness.parked_verifier import launch
launch(sys.argv[1], 'attempt-1', sys.argv[3:], sys.argv[2], 8)
print('claimed', flush=True)
signal.pause()
""", str(directory), str(candidate), *argv],
        stdout=subprocess.PIPE, text=True,
    )
    assert controller.stdout is not None
    try:
        assert select.select([controller.stdout], [], [], 5)[0], "Controller did not claim the job"
        assert controller.stdout.readline() == "claimed\n"
        assert verifier.inspect(directory, "attempt-1")["status"] == "running"
    finally:
        controller.kill()
        controller.wait(timeout=5)
        controller.stdout.close()
        release.touch()
    receipt = _terminal(directory, "attempt-1")
    assert receipt["status"] == "failed"
    assert receipt["exit_code"] == 11
    assert receipt["output"] == "retained output\n"


def test_lost_launch_is_never_retried(tmp_path, job_paths, monkeypatch):
    directory, candidate = job_paths
    argv = _operator(tmp_path, "exit 0\n")
    clock = 1000

    def lose_controller(*args, **kwargs):
        assert (directory / "attempt-1" / "claim.json").is_file()
        raise SystemExit(1)

    monkeypatch.setattr(verifier, "_now_ms", lambda: clock)
    monkeypatch.setattr(verifier.subprocess, "Popen", lose_controller)
    with pytest.raises(SystemExit):
        verifier.launch(directory, "attempt-1", argv, candidate, 1)
    assert verifier.launch(directory, "attempt-1", argv, candidate, 1)["status"] == "running"
    clock += 1000 + verifier._RECEIPT_GRACE_MS
    verifier._supervise(directory / "attempt-1")
    receipt = verifier.inspect(directory, "attempt-1")
    assert receipt["status"] == "unknown"
    assert receipt["exit_code"] is None
    assert verifier.launch(directory, "attempt-1", argv, candidate, 1) == receipt


def test_invalid_receipt_cannot_be_passed_or_rerun(tmp_path, job_paths):
    directory, candidate = job_paths
    argv = _operator(tmp_path, "exit 0\n")
    verifier.launch(directory, "attempt-1", argv, candidate, 5)
    assert _terminal(directory, "attempt-1")["status"] == "passed"
    (directory / "attempt-1" / "receipt.json").write_text('{"status": "passed", "exit_code": 0}')
    assert verifier.inspect(directory, "attempt-1")["status"] == "unknown"
    assert verifier.launch(directory, "attempt-1", argv, candidate, 5)["status"] == "unknown"


def test_changed_verifier_is_rejected_before_and_after_launch_claim(tmp_path, job_paths, monkeypatch):
    directory, candidate = job_paths
    marker = tmp_path / "executed"
    argv = _operator(tmp_path, f'touch "{marker}"\n')
    with pytest.raises(ValueError, match="approved digest"):
        verifier.launch(directory, "attempt-1", argv, candidate, 5, executable_sha256="wrong")
    assert verifier.inspect(directory, "attempt-1") is None

    with monkeypatch.context() as patch:
        def fail_spawn(*_args, **_kwargs):
            raise OSError("launch interrupted")

        patch.setattr(verifier.subprocess, "Popen", fail_spawn)
        assert verifier.launch(directory, "attempt-1", argv, candidate, 5)["status"] == "running"
    _operator(tmp_path, f'echo changed\ntouch "{marker}"\n')
    verifier._supervise(directory / "attempt-1")
    receipt = verifier.inspect(directory, "attempt-1")
    assert receipt["status"] == "failed"
    assert "no longer matches the launch claim" in receipt["output"]
    assert not marker.exists()


def test_timeout_kills_group_and_bounds_log(tmp_path, job_paths):
    directory, candidate = job_paths
    pid_file = tmp_path / "descendant"
    argv = _operator(tmp_path, f'sleep 30 &\nprintf "%s\\n" "$!" > "{pid_file}"\nexec yes\n')
    verifier.launch(directory, "attempt-1", argv, candidate, 1)
    receipt = _terminal(directory, "attempt-1")
    assert receipt["status"] == "failed"
    assert receipt["exit_code"] == -signal.SIGKILL
    assert receipt["output"].endswith("\n[truncated]\n\n[verifier timed out]\n")
    assert len(receipt["output"]) < verifier.OUTPUT_LIMIT + 100
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except FileNotFoundError:
            break
        if stat.rsplit(") ", 1)[1].startswith("Z "):
            break
        time.sleep(0.01)
    else:
        pytest.fail("Verifier descendant survived the timeout")


def test_rejects_candidate_controlled_job_state_and_executable(tmp_path, job_paths):
    directory, candidate = job_paths
    argv = _operator(tmp_path, "exit 0\n")
    with pytest.raises(ValueError, match="job state must be outside"):
        verifier.launch(candidate / "jobs", "attempt-1", argv, candidate, 5)
    with pytest.raises(ValueError, match="executable must be outside"):
        verifier.launch(directory, "attempt-1", _operator(candidate, "exit 0\n"), candidate, 5)
    with pytest.raises(ValueError, match="Invalid verifier job ID"):
        verifier.launch(directory, "../attempt-1", argv, candidate, 5)
    assert verifier.inspect(directory, "attempt-1") is None
