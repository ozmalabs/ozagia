"""Bounded Linux process-tree resource sampling using the proc filesystem."""

from __future__ import annotations

import os
import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_MAX_INTERVAL_SECONDS = 60.0
_MAX_SAMPLES = 120
_MAX_LIFECYCLE_SAMPLES = 3600


@dataclass(frozen=True)
class ProcessTreeSample:
    """One point-in-time observation; unavailable numeric fields are ``None``."""

    timestamp: float
    root_pid: int
    process_count: int | None
    rss_bytes: int | None
    pss_bytes: int | None
    thread_count: int | None
    cgroup_peak_bytes: int | None
    unavailable: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProcessTreeReport:
    """Samples and per-metric maxima over the requested interval."""

    root_pid: int
    samples: tuple[ProcessTreeSample, ...]
    peak_process_count: int | None
    peak_rss_bytes: int | None
    peak_pss_bytes: int | None
    peak_thread_count: int | None
    cgroup_peak_bytes: int | None


class ProcessTreeError(ValueError):
    """Invalid sampling parameters or an unavailable initial root process."""


class ProcessTreeSampler:
    """Sample a process tree periodically until stopped or the sample cap.

    The first sample is taken synchronously in :meth:`start`, which verifies
    that the root is present before the caller begins its measured operation.
    At most ``sample_count`` samples are retained, capped at 3,600 (one hour
    at a one-second interval). Stop the sampler in a ``finally`` block or use
    it as a context manager; ``stop`` returns the accumulated report and is
    idempotent.
    """

    def __init__(
        self,
        root_pid: int,
        *,
        interval_s: float = 1.0,
        sample_count: int = _MAX_SAMPLES,
        proc_root: str | os.PathLike[str] = "/proc",
    ) -> None:
        _validate_sampling_args(root_pid, interval_s, sample_count,
                                max_samples=_MAX_LIFECYCLE_SAMPLES)
        self.root_pid = root_pid
        self.interval_s = float(interval_s)
        self.sample_count = sample_count
        self.proc_root = Path(proc_root)
        self._samples: list[ProcessTreeSample] = []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = False
        self._result: ProcessTreeReport | None = None
        self._lock = threading.Lock()
        self._error: BaseException | None = None

    def start(self) -> "ProcessTreeSampler":
        """Take the initial sample and start periodic sampling."""
        if self._started:
            raise RuntimeError("process tree sampler can only be started once")
        initial = _sample_once(self.root_pid, self.proc_root)
        if initial.process_count is None:
            raise ProcessTreeError(
                f"root process {self.root_pid} is unavailable in {self.proc_root}")
        self._samples.append(initial)
        self._started = True
        if self.sample_count > 1 and initial.process_count is not None:
            self._thread = threading.Thread(
                target=self._sample_loop,
                name=f"ozagia-process-tree-{self.root_pid}",
                daemon=True,
            )
            self._thread.start()
        return self

    def _sample_loop(self) -> None:
        try:
            while len(self._samples) < self.sample_count:
                if self._stop_event.wait(self.interval_s):
                    return
                sample = _sample_once(self.root_pid, self.proc_root)
                with self._lock:
                    self._samples.append(sample)
                if sample.process_count is None:
                    return
        except BaseException as exc:  # retain for propagation by stop()
            self._error = exc

    def stop(self) -> ProcessTreeReport:
        """Stop sampling and return the samples collected so far."""
        if not self._started:
            raise RuntimeError("process tree sampler has not been started")
        if self._result is not None:
            return self._result
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join()
        if self._error is not None:
            if isinstance(self._error, ProcessTreeError):
                raise self._error
            raise ProcessTreeError(f"process tree sampling failed: {self._error}") from self._error
        with self._lock:
            samples = tuple(self._samples)
        self._result = _build_report(self.root_pid, samples)
        return self._result

    @property
    def report(self) -> ProcessTreeReport:
        """The completed report; available after :meth:`stop` or context exit."""
        if self._result is None:
            raise RuntimeError("process tree sampler has not been stopped")
        return self._result

    def __enter__(self) -> "ProcessTreeSampler":
        return self.start()

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        try:
            self.stop()
        except ProcessTreeError:
            if exc is None:
                raise


def sample_process_tree(
    root_pid: int,
    *,
    interval_s: float = 1.0,
    sample_count: int = 3,
    proc_root: str | os.PathLike[str] = "/proc",
) -> ProcessTreeReport:
    """Sample a process and its descendants on Linux.

    ``interval_s`` is the delay between samples (0 through 60 seconds), and
    ``sample_count`` is bounded to 1 through 120. RSS/PSS are summed across
    observed processes. A process that exits during a read is omitted; a
    missing metric remains ``None`` and is named in ``unavailable``.

    ``proc_root`` is exposed for deterministic testing with a procfs fixture.
    The first sample requires the root to exist; if it exits later, sampling
    ends with an unavailable sample rather than raising.
    """
    _validate_sampling_args(root_pid, interval_s, sample_count)

    proc = Path(proc_root)
    samples: list[ProcessTreeSample] = []
    for index in range(sample_count):
        sample = _sample_once(root_pid, proc)
        if index == 0 and sample.process_count is None:
            raise ProcessTreeError(f"root process {root_pid} is unavailable in {proc}")
        samples.append(sample)
        if sample.process_count is None:
            break
        if index + 1 < sample_count and interval_s:
            time.sleep(interval_s)

    return _build_report(root_pid, tuple(samples))


def _validate_sampling_args(root_pid: int, interval_s: float,
                            sample_count: int, *,
                            max_samples: int = _MAX_SAMPLES) -> None:
    if isinstance(root_pid, bool) or not isinstance(root_pid, int) or root_pid <= 0:
        raise ProcessTreeError("root_pid must be a positive integer")
    if (isinstance(interval_s, bool) or not isinstance(interval_s, (int, float))
            or not math.isfinite(interval_s)
            or not 0 <= interval_s <= _MAX_INTERVAL_SECONDS):
        raise ProcessTreeError(
            f"interval_s must be between 0 and {_MAX_INTERVAL_SECONDS}")
    if (isinstance(sample_count, bool) or not isinstance(sample_count, int)
            or not 1 <= sample_count <= max_samples):
        raise ProcessTreeError(
            f"sample_count must be between 1 and {max_samples}")


def _build_report(root_pid: int,
                  samples: tuple[ProcessTreeSample, ...]) -> ProcessTreeReport:
    return ProcessTreeReport(
        root_pid=root_pid,
        samples=samples,
        peak_process_count=_maximum(samples, "process_count"),
        peak_rss_bytes=_maximum(samples, "rss_bytes"),
        peak_pss_bytes=_maximum(samples, "pss_bytes"),
        peak_thread_count=_maximum(samples, "thread_count"),
        cgroup_peak_bytes=_maximum(samples, "cgroup_peak_bytes"),
    )


def _maximum(samples: list[ProcessTreeSample] | tuple[ProcessTreeSample, ...],
             field: str) -> int | None:
    values = [getattr(sample, field) for sample in samples]
    available = [value for value in values if value is not None]
    return max(available) if available else None


def _sample_once(root_pid: int, proc: Path) -> ProcessTreeSample:
    timestamp = time.time()
    parents: dict[int, int] = {}
    try:
        entries = tuple(proc.iterdir())
    except OSError as exc:
        raise ProcessTreeError(f"cannot read proc filesystem at {proc}: {exc}") from exc
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            parents[pid] = _read_parent(entry / "stat")
        except (OSError, ValueError, IndexError):
            continue

    if root_pid not in parents:
        return ProcessTreeSample(timestamp, root_pid, None, None, None, None, None,
                                 ("process_count", "rss_bytes", "pss_bytes", "thread_count", "cgroup_peak_bytes"))

    children: dict[int, list[int]] = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    pids: list[int] = []
    stack = [root_pid]
    visited: set[int] = set()
    while stack:
        pid = stack.pop()
        if pid in visited:
            continue
        visited.add(pid)
        pids.append(pid)
        stack.extend(children.get(pid, ()))

    rss_total = pss_total = threads_total = 0
    rss_ok = pss_ok = threads_ok = True
    measured = 0
    for pid in pids:
        try:
            status = _read_status(proc / str(pid) / "status")
        except (OSError, ValueError):
            rss_ok = threads_ok = False
            pss_ok = False
            continue
        measured += 1
        rss = status.get("VmRSS")
        threads = status.get("Threads")
        if rss is None:
            rss_ok = False
        else:
            rss_total += rss
        if threads is None:
            threads_ok = False
        else:
            threads_total += threads
        try:
            pss = _read_kb_metric(proc / str(pid) / "smaps_rollup", "Pss")
        except (OSError, ValueError):
            pss_ok = False
        else:
            if pss is None:
                pss_ok = False
            else:
                pss_total += pss

    unavailable: list[str] = []
    if measured != len(pids):
        unavailable.append("process_metrics_raced")
    if not rss_ok:
        unavailable.append("rss_bytes")
    if not pss_ok:
        unavailable.append("pss_bytes")
    if not threads_ok:
        unavailable.append("thread_count")
    try:
        cgroup_peak = _read_cgroup_peak(root_pid, proc)
    except (OSError, ValueError):
        cgroup_peak = None
    if cgroup_peak is None:
        unavailable.append("cgroup_peak_bytes")

    return ProcessTreeSample(
        timestamp, root_pid, len(pids), rss_total if rss_ok else None,
        pss_total if pss_ok else None, threads_total if threads_ok else None,
        cgroup_peak, tuple(unavailable),
    )


def _read_parent(stat_path: Path) -> int:
    raw = stat_path.read_text(encoding="ascii")
    # comm may contain spaces and ')' characters; fields after the last ')' are stable.
    tail = raw[raw.rfind(")") + 1 :].split()
    return int(tail[1])


def _read_status(path: Path) -> dict[str, int]:
    values: dict[str, int] = {}
    for line in path.read_text(encoding="ascii").splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        if key in {"VmRSS", "Threads"}:
            parts = value.split()
            if parts:
                values[key] = int(parts[0]) * (1024 if key == "VmRSS" and len(parts) > 1 and parts[1] == "kB" else 1)
    return values


def _read_kb_metric(path: Path, metric: str) -> int | None:
    for line in path.read_text(encoding="ascii").splitlines():
        key, sep, value = line.partition(":")
        if key == metric and sep:
            parts = value.split()
            return int(parts[0]) * 1024 if parts else None
    return None


def _read_cgroup_peak(pid: int, proc: Path) -> int | None:
    memberships = (proc / str(pid) / "cgroup").read_text(encoding="utf-8").splitlines()
    mountinfo = (proc / "self" / "mountinfo").read_text(encoding="utf-8").splitlines()
    for line in memberships:
        hierarchy, controllers, path = line.split(":", 2)
        if hierarchy == "0" and not controllers:
            metric = "memory.peak"
            controller = ""
        elif "memory" in controllers.split(","):
            metric = "memory.max_usage_in_bytes"
            controller = "memory"
        else:
            continue
        for mount in mountinfo:
            fields = mount.split()
            if "-" not in fields:
                continue
            separator = fields.index("-")
            fs_type = fields[separator + 1]
            mount_root = _unescape_mount(fields[3])
            mount_point = Path(_unescape_mount(fields[4]))
            if fs_type == "cgroup2" and not controller:
                relative = _relative_cgroup(path, mount_root)
            elif fs_type == "cgroup" and controller and controller in fields[separator + 3].split(","):
                relative = _relative_cgroup(path, mount_root)
            else:
                continue
            if relative is None:
                continue
            raw = (mount_point / relative.lstrip("/") / metric).read_text(encoding="ascii").strip()
            return int(raw) if raw.isdigit() else None
    return None


def _relative_cgroup(path: str, mount_root: str) -> str | None:
    path = re.sub(r"/+", "/", path)
    mount_root = re.sub(r"/+", "/", mount_root)
    if mount_root == "/":
        return path
    if path == mount_root:
        return "/"
    if path.startswith(mount_root.rstrip("/") + "/"):
        return path[len(mount_root.rstrip("/")) :]
    return None


def _unescape_mount(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), value)
