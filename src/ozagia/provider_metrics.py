"""Opt-in local runner measurements. Remote accelerator use is unknown."""
from __future__ import annotations

import os
import threading
import subprocess
import sys
import time
from typing import Any, Mapping
from collections import deque


def _token(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**53 else None


def reported_tokens(usage: Mapping[str, Any] | None) -> dict[str, int | None]:
    usage = usage if isinstance(usage, Mapping) else {}
    return {'input_tokens': _token(usage.get('input_tokens', usage.get('prompt_tokens'))),
            'output_tokens': _token(usage.get('output_tokens', usage.get('completion_tokens')))}


def _gpu_bytes() -> int | None:
    try:
        result = subprocess.run(['/usr/bin/nvidia-smi', '--query-compute-apps=pid,used_memory',
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True,
                                timeout=0.5, check=True)
        sizes = []
        for line in result.stdout.splitlines():
            fields = [part.strip() for part in line.split(',')]
            if len(fields) == 2 and fields[0] == str(os.getpid()):
                if not fields[1].isdigit():
                    return None
                sizes.append(int(fields[1]) * 1024 * 1024)
        return sum(sizes) if sizes else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def begin_call():
    started = time.monotonic_ns()
    cpu = time.thread_time_ns()

    def finish(usage, *, gpu=False):
        elapsed = time.monotonic_ns() - started
        used = time.thread_time_ns() - cpu
        peak = None
        if sys.platform.startswith('linux'):
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        return {'elapsed_ns': elapsed, 'thread_cpu_ns': used, 'process_peak_rss_bytes': peak,
                'gpu_memory_bytes': _gpu_bytes() if gpu else None, **reported_tokens(usage)}

    return finish


RESOURCE_KEYS = ('thread_cpu_ns', 'process_peak_rss_bytes', 'gpu_memory_bytes',
                 'input_tokens', 'output_tokens')


class WorkerResourceHistory:
    """Opt-in bounded, thread-safe metrics keyed only by caller-projected IDs."""

    def __init__(self, max_workers: int = 256, history_per_worker: int = 8):
        if type(max_workers) is not int or max_workers < 1:
            raise ValueError('max_workers must be a positive integer')
        if type(history_per_worker) is not int or history_per_worker < 1:
            raise ValueError('history_per_worker must be a positive integer')
        self._limit = max_workers
        self._history = history_per_worker
        self._lock = threading.Lock()
        self._values: dict[str, deque[dict[str, int | None]]] = {}
        self._order: deque[str] = deque()

    def __call__(self, worker_id: str, measurement: Mapping[str, Any]) -> None:
        """Record a measurement; worker_id must already be a visible safe ID."""
        if not isinstance(worker_id, str) or not worker_id or len(worker_id) > 256:
            return
        if not isinstance(measurement, Mapping):
            return
        values = {key: _token(measurement.get(key)) for key in RESOURCE_KEYS}
        with self._lock:
            if worker_id not in self._values:
                if len(self._values) >= self._limit:
                    expired = self._order.popleft()
                    self._values.pop(expired, None)
                self._values[worker_id] = deque(maxlen=self._history)
                self._order.append(worker_id)
            self._values[worker_id].append(values)

    def latest(self, worker_id: str) -> dict[str, int | None] | None:
        """Return an isolated latest safe-integer resource dictionary."""
        with self._lock:
            history = self._values.get(worker_id)
            return dict(history[-1]) if history else None
