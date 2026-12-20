import json

import pytest

from ozagia.core import qualification_bundle as bundle
from ozagia.core.work_generation import digest


def fixture(folder):
    snap = "a" * 64
    results = {}

    def save(kind, data, parents=()):
        scope = dict(
            snapshot=snap,
            project="ozmaos",
            kind=kind,
            inputs=digest(data),
            parents={k: digest(results[k]) for k in parents},
        )
        key = digest(scope)
        results[key] = data
        row = dict(
            scope=scope,
            status="observed",
            result=data,
            digest=digest(data),
            approval=None,
            dispatch_authorized=False,
        )
        (folder / (key + ".json")).write_text(json.dumps(row))
        return key

    refs = {}
    for label, (kind, verifier) in bundle.TYPES.items():
        data = dict(
            revision=bundle.CURRENT if label in ("D7", "D10") else bundle.OS,
            current=bundle.CURRENT,
            phase="shared" if kind == "rust-storage-v1" else label,
            approval=None,
            dispatch_authorized=False,
        )
        obs = save(kind, data)
        check = save(
            verifier,
            dict(
                verified=True,
                approval=None,
                dispatch_authorized=False,
                qualified=[],
                cut=label,
                mismatches=[],
            ),
            [obs],
        )
        refs[label] = dict(observation=obs, verification=check)
    matrix = save(
        "qualification-matrix-v1", {f"Q{i:02d}": dict(qualified=False) for i in range(1, 14)}
    )
    review = save(
        "qualification-review-v1", dict(verified=True, qualified=[], related_only=refs), [matrix]
    )
    task = save("requirement-check-v1", dict(task=bundle.TASK, revision=bundle.OS))
    report = bundle.assemble(snap, refs, results, matrix)
    key = save("qualification-bundle-v1", report, list(results))
    return folder, snap, key, matrix, review, task


def test_shared_observation_counted_once(tmp_path):
    result = bundle.verify(*fixture(tmp_path))
    assert result["unique_observations"] == 7 and result["checks"] == 10
    assert (
        len(result["open_cases"]) == 13 and not result["qualified"] and result["acceptance"] is None
    )


@pytest.mark.parametrize("change", ["swap", "qualified", "missing", "count", "digest"])
def test_rehashed_bundle_still_requires_independent_lineage(tmp_path, change):
    args = fixture(tmp_path)
    path = tmp_path / (args[2] + ".json")
    record = json.loads(path.read_bytes())
    data = record["result"]
    if change == "swap":
        refs = data["references"]
        refs["D7"], refs["D10"] = refs["D10"], refs["D7"]
    elif change == "qualified":
        data["qualified"] = True
    elif change == "missing":
        data["open_cases"].pop()
    elif change == "count":
        data["unique_observations"] = 10
    else:
        data["digests"].popitem()
    record["digest"] = digest(data)
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        bundle.verify(*args)
