import pytest

from ozagia.integrations.ozma.inference_comparison import compare


def row(policy, case, verified, amount=1):
    return {
        "policy": policy,
        "case": case,
        "verified": verified,
        "input_tokens": amount,
        "output_tokens": amount * 2,
        "elapsed_ms": amount * 3,
        "actual_micro_usd": amount * 4,
    }


def test_comparison_matches_unique_cases_and_only_returns_aggregates():
    result = compare(
        [
            row("base", "secret-1", False),
            row("new", "secret-1", True, 3),
            row("base", "secret-2", True),
            row("new", "secret-2", None, 500),
            row("base", "base-only", False),
            row("new", "new-only", True),
        ],
        baseline="base",
        min_pairs=2,
    )
    c = result["comparisons"]["new"]
    assert (c["pairs"], c["verified_pairs"], c["wins"], c["losses"]) == (2, 1, 1, 0)
    assert c["incomplete"] == 1 and c["unmatched"] == 2
    assert c["deltas"] == {
        "input_tokens": 2,
        "output_tokens": 4,
        "elapsed_ms": 6,
        "actual_micro_usd": 8,
    }
    assert not c["eligible"]
    assert "secret-1" not in repr(result) and "secret-2" not in repr(result)


def test_duplicate_pairs_and_invalid_rows_are_excluded():
    result = compare(
        [
            row("base", "x", True),
            row("base", "x", False),
            row("new", "x", True),
            {**row("base", "y", True), "elapsed_ms": -1},
        ],
        baseline="base",
    )
    assert result["duplicates"] == 1 and result["invalid"] == 1
    assert result["comparisons"]["new"]["pairs"] == 0


@pytest.mark.parametrize("kwargs", [{"baseline": ""}, {"baseline": "b", "min_pairs": -1}])
def test_bad_options_rejected(kwargs):
    with pytest.raises(ValueError):
        compare([], **kwargs)


def test_manifest_pairs_verified_retries_without_exposing_work(tmp_path, monkeypatch):
    import json
    from ozagia.integrations.ozma import inference_qualification as iq

    def load(usage, journal, **kwargs):
        policy = usage.name
        rows, outcomes = [], {}
        for i in range(2 if policy == "candidate" else 1):
            key = f"request-{i}"
            rows.append(dict(request=key, actual=5, receipt=dict(input=4, output=3, elapsed_ms=20)))
            outcomes[key] = dict(
                sequence=i,
                verified=i == 1,
                evidence="private",
                attempt=key,
                work="hidden",
                trajectory="t",
                policy=policy,
            )
        return rows, outcomes

    monkeypatch.setattr(iq, "_load_run", load)
    manifest = tmp_path / "comparison.json"
    spec = dict(
        baseline="base",
        min_pairs=1,
        runs=[
            dict(
                policy=p,
                usage=p,
                journal="journal",
                principal="user",
                cases={"hidden": "private-case"},
            )
            for p in ("base", "candidate")
        ],
    )
    manifest.write_text(json.dumps(spec))
    report = iq.compare_runs(manifest)
    assert "private" not in repr(report) and "hidden" not in repr(report)
    candidate = report["comparisons"]["candidate"]
    assert candidate["wins"] == 1 and candidate["eligible"]
    assert candidate["deltas"]["elapsed_ms"] == 20
    spec["runs"][0]["cases"] = {}
    manifest.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="case mapping"):
        iq.compare_runs(manifest)
