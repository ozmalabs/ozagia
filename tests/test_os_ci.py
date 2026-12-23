import pytest
from ozagia.integrations.ozma import os_ci as ci


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "cancelled",
        "missing",
        "duplicate",
        "wrong_attempt",
        "wrong_revision",
        "skipped",
        "diagnostics",
        "aggregate",
        "failed",
    ],
)
def test_rust_core_inventory(fault):
    revision = "a" * 40
    url = "https://github.com/ozmalabs/ozmaos/actions/runs/123"
    jobs = []
    for i, (name, count) in enumerate(ci.COUNTS.items(), 1):
        case = name.startswith("Signed app StatusRead (")
        skips = {12} if case else ci.SKIPS.get(name, set())
        steps = [
            dict(
                number=n,
                name="step",
                status="completed",
                conclusion="skipped" if n in skips else "success",
            )
            for n in range(1, count + 1)
        ]
        if case:
            steps[9]["name"] = "Run isolated signed app StatusRead case"
            steps[10]["name"] = "Upload isolated StatusRead case evidence"
            steps[11]["name"] = "Retain incomplete StatusRead case diagnostics"
        if name == ci.MATRIX:
            steps[3]["name"] = "Require every strict StatusRead case report exactly once"
        jobs.append(
            dict(
                name=name,
                status="completed",
                conclusion="success",
                databaseId=i,
                url=f"{url}/job/{i}",
                steps=steps,
            )
        )
    row = dict(
        headSha=revision,
        headBranch="main",
        event="push",
        databaseId=123,
        url=url + "/attempts/1",
        attempt=1,
        name="Rust Core",
        workflowDatabaseId=446026362,
        jobs=jobs,
        status="completed",
        conclusion="success",
    )
    if fault == "cancelled":
        jobs[5].update(conclusion="cancelled", steps=[])
    if fault == "missing":
        jobs.pop()
    if fault == "duplicate":
        jobs[-1] = jobs[-2]
    if fault == "wrong_attempt":
        row["url"] = url + "/attempts/2"
    if fault == "wrong_revision":
        row["headSha"] = "b" * 40
    if fault == "skipped":
        jobs[-1]["steps"][10]["conclusion"] = "skipped"
    if fault == "diagnostics":
        jobs[-1]["steps"][11]["name"] = "different"
    if fault == "aggregate":
        jobs[7]["steps"][3]["name"] = "different"
    if fault == "failed":
        row["conclusion"] = "failure"

    def check():
        return ci.inspect(
            row, revision=revision, branch="main", event="push", number=123, attempt=1
        )

    if fault in ("none", "cancelled", "failed"):
        result = check()
        assert result["verified"] == (fault == "none")
        if fault == "none":
            assert (result["jobs"], result["successful_steps"], result["expected_skips"]) == (
                17,
                280,
                36,
            )
        if fault == "cancelled":
            assert result["held_jobs"][0]["name"] == ci.MAC
    else:
        with pytest.raises(ValueError):
            check()
