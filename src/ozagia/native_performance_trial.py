"""Opt-in, in-memory OzmaSpan trial of a contended command palette lookup."""

from concurrent.futures import ThreadPoolExecutor
from statistics import median
from threading import Event, Lock
from time import perf_counter_ns, sleep


def _hold(lock, ready: Event, attempted: Event) -> None:
    with lock:
        ready.set()
        if not attempted.wait(timeout=5):
            raise TimeoutError("Palette lookup did not start")
        sleep(0.003)


def _lookup(lock, attempted: Event) -> int:
    start = perf_counter_ns()
    attempted.set()
    with lock:
        matches = tuple(
            item for item in ("Open file", "Save file", "Open folder") if item.startswith("Open")
        )
    elapsed = perf_counter_ns() - start
    if matches != ("Open file", "Open folder"):
        raise RuntimeError("Unexpected palette results")
    return max(1, elapsed)


def _measure(worker: ThreadPoolExecutor, lock, suspended: Event) -> int:
    samples = []
    for _ in range(7):
        ready, attempted = Event(), Event()
        holder = None if suspended.is_set() else worker.submit(_hold, lock, ready, attempted)
        try:
            if holder is not None and not ready.wait(timeout=5):
                raise TimeoutError("Contention worker did not acquire the lock")
            if lock.locked() == suspended.is_set():
                raise RuntimeError("Unexpected palette lock state")
            samples.append(_lookup(lock, attempted))
        finally:
            attempted.set()
            if holder is not None:
                holder.result()
    return median(samples)


def run(*, authorized: bool) -> dict:
    """Measure median latency with, without, and again with synthetic contention."""
    if authorized is not True:
        raise PermissionError("Synthetic performance trial requires explicit authorization")

    lock, suspended = Lock(), Event()
    with ThreadPoolExecutor(max_workers=1) as worker:
        before = _measure(worker, lock, suspended)
        try:
            suspended.set()
            after = _measure(worker, lock, suspended)
        finally:
            suspended.clear()
            restored = _measure(worker, lock, suspended)

    return {
        "before_ns": before,
        "after_ns": after,
        "restored_ns": restored,
        "restored": not suspended.is_set() and not lock.locked(),
    }
