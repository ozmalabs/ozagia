import json
from pathlib import Path

import pytest

from scripts import native_scale as scale


def test_nearest_rank_includes_first_call(monkeypatch):
    ticks = iter(t for i in range(100, 0, -1) for t in (0, i * 1000))
    monkeypatch.setattr(scale, 'perf_counter_ns', lambda: next(ticks))
    peaks = iter([100, 120])
    monkeypatch.setattr(scale, 'peak_rss_kib', lambda: next(peaks))
    calls = []
    result = scale.time_runs(lambda: calls.append(None))
    assert len(calls) == result['runs'] == 100
    assert result['first_ms'] == 0.1
    assert result['p95_ms'] == 0.095
    assert result['setup_peak_rss_kib'] == 100
    assert result['peak_rss_kib'] == 120


@pytest.mark.parametrize('case', scale.CASES)
def test_full_fixture_one_pass(case, monkeypatch):
    calls = []

    def once(operation):
        operation()
        calls.append(case)

    monkeypatch.setattr(scale, 'time_runs', once)
    scale.CASES[case]()
    assert calls == [case]


def test_published_evidence():
    evidence = Path(__file__).resolve().parents[1] / 'docs/results/native-scale.json'
    report = json.loads(evidence.read_text())
    assert set(report) == {'python', 'system', 'arch', *scale.CASES}
    for name in scale.CASES:
        row = report[name]
        samples = row['samples_us']
        assert len(samples) == row['runs'] == 100
        assert all(isinstance(t, int) and t > 0 for t in samples)
        assert samples[0] / 1000 == row['first_ms']
        assert sorted(samples)[94] / 1000 == row['p95_ms']
        assert 0 < row['setup_peak_rss_kib'] <= row['peak_rss_kib']
