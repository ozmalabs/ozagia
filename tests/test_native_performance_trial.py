import pytest

from ozagia import native_performance_trial as trial


@pytest.mark.parametrize("authorization", [False, None, 1, "true"])
def test_requires_explicit_opt_in(authorization, monkeypatch):
    def unexpected_worker(**kwargs):
        pytest.fail("Created a worker without authorization")

    monkeypatch.setattr(trial, "ThreadPoolExecutor", unexpected_worker)
    with pytest.raises(PermissionError):
        trial.run(authorized=authorization)


def test_real_trial_restores_contention():
    result = trial.run(authorized=True)
    assert result["restored"] is True
    for key in ("before_ns", "after_ns", "restored_ns"):
        assert type(result[key]) is int and result[key] > 0
    assert result["after_ns"] < min(result["before_ns"], result["restored_ns"])


def test_failed_lookup_still_repeats_with_contention(monkeypatch):
    lookup = trial._lookup
    states = []

    def fail_when_suspended(lock, attempted):
        states.append(lock.locked())
        if not states[-1]:
            raise ValueError("lookup failed")
        return lookup(lock, attempted)

    monkeypatch.setattr(trial, "_lookup", fail_when_suspended)
    with pytest.raises(ValueError, match="lookup failed"):
        trial.run(authorized=True)
    assert states == [True] * 7 + [False] + [True] * 7
