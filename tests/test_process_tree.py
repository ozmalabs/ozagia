from pathlib import Path

import pytest

from ozagia.eval.process_tree import (
    ProcessTreeError,
    ProcessTreeSampler,
    sample_process_tree,
)


def _process(proc: Path, pid: int, parent: int, rss_kb: int, pss_kb: int, threads: int) -> None:
    directory = proc / str(pid)
    directory.mkdir(parents=True)
    # comm deliberately contains a right parenthesis to cover robust stat parsing.
    (directory / "stat").write_text(f"{pid} (process ) fixture) S {parent} 0\n")
    (directory / "status").write_text(
        f"Name:\tfixture\nVmRSS:\t{rss_kb} kB\nThreads:\t{threads}\n"
    )
    (directory / "smaps_rollup").write_text(f"Rss: {rss_kb} kB\nPss: {pss_kb} kB\n")
    (directory / "cgroup").write_text("0::/test\n")


def test_samples_descendants_and_reports_missing_cgroup_peak(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    _process(proc, 10, 1, 100, 60, 2)
    _process(proc, 11, 10, 50, 30, 3)
    _process(proc, 12, 11, 25, 20, 1)
    _process(proc, 20, 1, 500, 400, 20)
    (proc / "self").mkdir()

    report = sample_process_tree(10, interval_s=0, sample_count=2, proc_root=proc)

    assert len(report.samples) == 2
    sample = report.samples[0]
    assert sample.process_count == 3
    assert sample.rss_bytes == 175 * 1024
    assert sample.pss_bytes == 110 * 1024
    assert sample.thread_count == 6
    assert sample.cgroup_peak_bytes is None
    assert "cgroup_peak_bytes" in sample.unavailable
    assert report.peak_process_count == 3
    assert report.peak_rss_bytes == 175 * 1024


def test_initial_missing_root_is_an_explicit_error(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()

    with pytest.raises(ProcessTreeError, match="root process 123 is unavailable"):
        sample_process_tree(123, interval_s=0, sample_count=1, proc_root=proc)


def test_lifecycle_sampler_context_collects_report_and_stops(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    _process(proc, 10, 1, 100, 60, 2)
    (proc / "self").mkdir()

    with ProcessTreeSampler(
        10, interval_s=0, sample_count=3, proc_root=proc,
    ) as sampler:
        pass

    report = sampler.report
    assert report.root_pid == 10
    assert 1 <= len(report.samples) <= 3
    assert report.peak_rss_bytes == 100 * 1024
    assert sampler.stop() is report
    assert sampler._thread is None or not sampler._thread.is_alive()


def test_lifecycle_sampler_has_separate_bounded_horizon(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    _process(proc, 10, 1, 100, 60, 2)
    (proc / "self").mkdir()

    sampler = ProcessTreeSampler(10, interval_s=1, sample_count=3600,
                                 proc_root=proc)
    assert sampler.sample_count == 3600
    with pytest.raises(ProcessTreeError, match="sample_count.*3600"):
        ProcessTreeSampler(10, interval_s=0, sample_count=3601,
                           proc_root=proc)


def test_lifecycle_sampler_rejects_missing_initial_root(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()

    sampler = ProcessTreeSampler(123, interval_s=0, sample_count=1,
                                 proc_root=proc)
    with pytest.raises(ProcessTreeError, match="root process 123 is unavailable"):
        sampler.start()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval_s": -1}, "interval_s"),
        ({"sample_count": 0}, "sample_count"),
        ({"sample_count": 121}, "sample_count"),
    ],
)
def test_bounds_are_validated(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ProcessTreeError, match=message):
        sample_process_tree(1, **kwargs)  # type: ignore[arg-type]
