"""Durable local verification jobs for the split project runner.

The scheduler supplies the pinned operator executable. That executable owns
the read-only sandbox for candidate code; setting cwd here is not a sandbox.
Keep the job store outside the candidate and retain claims for as long as an
attempt ID can be reused. The store and executable are operator-controlled.
"""

import hashlib
import json
import math
import os
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

OUTPUT_LIMIT = 65_536
_RECEIPT_GRACE_MS = 2_000
_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _job(directory: str | Path, job_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,199}", job_id):
        raise ValueError("Invalid verifier job ID")
    return Path(directory).resolve() / job_id


def _sync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _mkdir(directory: Path) -> None:
    if not directory.parent.is_dir():
        _mkdir(directory.parent)
    directory.mkdir(mode=0o700, exist_ok=True)
    _sync_dir(directory.parent)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _publish(path: Path, record: dict[str, Any]) -> bool:
    """Publish a complete record once, including across competing processes."""
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as file:
        json.dump(record, file)
        file.flush()
        os.fsync(file.fileno())
        try:
            os.link(file.name, path)
        except FileExistsError:
            return False
        _sync_dir(path.parent)
    return True


def _receipt(status: str, *, started_ms: int | None = None, finished_ms: int | None = None,
             elapsed_ms: int | None = None, exit_code: int | None = None,
             output: str = "") -> dict[str, Any]:
    return dict(status=status, exit_code=exit_code, output=output, started_ms=started_ms,
                finished_ms=finished_ms, elapsed_ms=elapsed_ms)


def _terminal(path: Path) -> dict[str, Any] | None:
    receipt = _read(path)
    if receipt is None or receipt.get("status") not in ("passed", "failed", "unknown"):
        return None
    if (type(receipt.get("finished_ms")) is not int or not isinstance(receipt.get("output"), str)
            or "exit_code" not in receipt):
        return None
    code = receipt["exit_code"]
    if code is not None and type(code) is not int:
        return None
    if receipt["status"] == "passed" and (code != 0 or type(receipt.get("started_ms")) is not int
                                          or type(receipt.get("elapsed_ms")) is not int):
        return None
    return receipt


def inspect(directory: str | Path, job_id: str, *, read_only: bool = False) -> dict[str, Any] | None:
    """Read a job after restart. A missing job is the only relaunchable state."""
    job = _job(directory, job_id)
    if not os.path.lexists(job):
        return None
    if job.is_symlink() or not job.is_dir():
        return _receipt("unknown", output="Invalid verifier job directory.")
    claim = _read(job / "claim.json") or {}
    deadline = claim.get("deadline_ms")
    if type(deadline) is not int:
        return _receipt("unknown", output="Missing or invalid verifier launch claim.")
    terminal = job / "receipt.json"
    receipt = _terminal(terminal)
    if receipt is not None:
        return receipt
    started_ms = (_read(job / "started.json") or {}).get("started_ms")
    if type(started_ms) is not int:
        started_ms = None
    if _now_ms() < deadline + _RECEIPT_GRACE_MS and not terminal.exists():
        return _receipt("running", started_ms=started_ms)
    receipt = _receipt("unknown", started_ms=started_ms, finished_ms=_now_ms(),
                       output="No valid verifier receipt by the deadline.")
    if read_only:
        return receipt
    if not _publish(terminal, receipt):
        # The supervisor may have published a receipt while we checked the deadline.
        winner = _terminal(terminal)
        if winner is not None:
            return winner
    return receipt


def launch(directory: str | Path, job_id: str, argv: Sequence[str], cwd: str | Path,
           timeout: float, *, executable_sha256: str | None = None) -> dict[str, Any]:
    """Claim an attempt and detach its supervisor; an existing claim always wins."""
    job = _job(directory, job_id)
    existing = inspect(directory, job_id)
    if existing is not None:
        return existing
    candidate = Path(cwd).resolve(strict=True)
    if not candidate.is_dir() or job.is_relative_to(candidate) or candidate.is_relative_to(job):
        raise ValueError("Verifier job state must be outside the candidate directory")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Verifier timeout must be positive and finite")
    if (isinstance(argv, str) or len(argv) != 2 or not all(isinstance(arg, str) and arg for arg in argv)
            or not Path(argv[0]).is_absolute()):
        raise ValueError("Verifier argv must contain an absolute operator executable and a work ID")
    executable = Path(argv[0]).resolve(strict=True)
    if executable.is_relative_to(candidate) or not executable.is_file():
        raise ValueError("Verifier executable must be outside the candidate directory")

    executable_digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    if executable_sha256 is not None and executable_digest != executable_sha256:
        raise ValueError("Verifier executable does not match the approved digest")
    _mkdir(job.parent)
    claim = {"argv": [str(executable), argv[1]], "cwd": str(candidate),
             "executable_sha256": executable_digest,
             "deadline_ms": _now_ms() + math.ceil(timeout * 1000)}
    # An atomic rename of a nonempty directory both publishes the claim and
    # elects the sole launcher; competing renames cannot replace it.
    with tempfile.TemporaryDirectory(prefix=".claim-", dir=job.parent) as staging:
        _publish(Path(staging) / "claim.json", claim)
        try:
            Path(staging).rename(job)
        except OSError:
            existing = inspect(directory, job_id)
            if existing is None:
                raise
            return existing
        _sync_dir(job.parent)

    try:
        supervisor = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).resolve()), str(job)],
            cwd=job, env=_ENV, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError:
        # Keep the claim even if the controller cannot confirm the spawn.
        pass
    else:
        threading.Thread(target=supervisor.wait, daemon=True).start()
    return inspect(directory, job_id) or _receipt("unknown", output="Verifier claim disappeared.")


def _capture(proc: subprocess.Popen[bytes], deadline: float, output: bytearray) -> tuple[int, bool, bool]:
    """Drain merged logs while holding the leader PID until the group is killed."""
    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    truncated = False
    timed_out = False

    def read() -> bool:
        nonlocal truncated
        try:
            chunk = os.read(fd, OUTPUT_LIMIT)
        except BlockingIOError:
            return False
        space = OUTPUT_LIMIT - len(output)
        output.extend(chunk[:space])
        truncated |= len(chunk) > space
        return bool(chunk)

    try:
        with selectors.DefaultSelector() as ready:
            ready.register(fd, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG):
                    break
                wait = max(0, min(0.05, deadline - time.monotonic()))
                if ready.get_map():
                    if ready.select(wait) and not read():
                        ready.unregister(fd)
                else:
                    time.sleep(wait)
            else:
                timed_out = True
    finally:
        # WNOWAIT leaves the PID reserved, so killpg cannot hit a reused PID.
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        try:
            code = proc.wait(timeout=0.5)
            while not truncated and read():
                pass
        finally:
            proc.stdout.close()
    return code, truncated, timed_out


def _supervise(job: Path) -> None:
    claim = _read(job / "claim.json")
    if claim is None:
        return
    started_ms = _now_ms()
    started = time.monotonic()
    deadline = started + (claim["deadline_ms"] - started_ms) / 1000
    if deadline <= started or not _publish(job / "started.json", {"started_ms": started_ms}):
        return
    code = None
    output = bytearray()
    suffix = ""
    timed_out = False
    try:
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(claim["argv"], 0)
        executable = Path(claim["argv"][0])
        if hashlib.sha256(executable.read_bytes()).hexdigest() != claim.get("executable_sha256"):
            raise OSError("verifier executable no longer matches the launch claim")
        proc = subprocess.Popen(claim["argv"], cwd=claim["cwd"], env=_ENV, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        code, truncated, timed_out = _capture(proc, deadline, output)
        if truncated:
            suffix = "\n[truncated]\n"
    except subprocess.TimeoutExpired:
        timed_out = True
    except OSError as exc:
        suffix = f"\n[verifier failed to run: {exc}]\n"
    if timed_out:
        suffix += "\n[verifier timed out]\n"
        # A deadline race must not turn a late candidate-failure exit code
        # into permission to repair. Retain signal exits for diagnostics.
        if code is not None and code >= 0:
            code = None
    finished_ms = _now_ms()
    if finished_ms < claim["deadline_ms"] + _RECEIPT_GRACE_MS:
        _publish(job / "receipt.json", _receipt(
            "passed" if code == 0 and not timed_out else "failed", exit_code=code, started_ms=started_ms,
            finished_ms=finished_ms, elapsed_ms=round((time.monotonic() - started) * 1000),
            output=output.decode("utf-8", errors="replace") + suffix,
        ))


if __name__ == "__main__":
    _supervise(Path(sys.argv[1]))
