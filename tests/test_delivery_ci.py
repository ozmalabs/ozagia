from hashlib import sha256
import json

import pytest

from ozagia.core import delivery_ci as ci
from ozagia.core.work_generation import Worklist


def example():
    rows = []
    for name, (workflow, run, jobs) in ci.RUNS.items():
        url = f"https://github.com/ozmalabs/ozma-sdk/actions/runs/{run}"
        ok = dict(status="completed", conclusion="success")
        items = []
        for i, (job, count) in enumerate(jobs.items()):
            key = run * 100 + i
            steps = [dict(ok, number=n + 1, name=str(n)) for n in range(count)]
            if job == "semantic-vectors":
                steps[1]["name"] = "Run python3 -m unittest discover -s conformance/suites/core -v"
            items.append(dict(ok, name=job, databaseId=key, url=f"{url}/job/{key}", steps=steps))
        rows.append(
            dict(
                ok,
                name=name,
                databaseId=run,
                workflowDatabaseId=workflow,
                headSha=ci.COMMIT,
                headBranch="main",
                event="push",
                url=url,
                attempt=1,
                jobs=items,
            )
        )
    return rows


@pytest.mark.parametrize("fault", ["sha", "attempt", "duplicate", "step", "missing", "url"])
def test_capture_refuses_wrong_workflow_inventory(fault):
    rows = example()
    first = rows[0]
    if fault == "sha":
        first["headSha"] = "0" * 40
    elif fault == "attempt":
        first["attempt"] = True
    elif fault == "duplicate":
        rows[1] = first
    elif fault == "step":
        first["jobs"][0]["steps"][1]["name"] = "unrelated"
    elif fault == "missing":
        first["jobs"].pop()
    else:
        first["jobs"][0]["url"] = "elsewhere"
    with pytest.raises(ValueError):
        ci.inspect(rows)


@pytest.mark.parametrize('fault', ['valid', 'name', 'number', 'job', 'run', 'extra', 'missing'])
def test_skip_requires_exact_expected_identity(fault):
    rows = example()
    job = rows[0]['jobs'][0]
    step = job['steps'][0]
    step['conclusion'] = 'skipped'
    assert not ci.inspect(rows)['verified']
    expected = [rows[0]['databaseId'], job['name'], step['number'], step['name']]
    if fault in ('name', 'number', 'job', 'run'):
        index = ['run', 'job', 'number', 'name'].index(fault)
        expected[index] = 999 if index % 2 == 0 else 'changed'
    elif fault == 'extra':
        job['steps'][1]['conclusion'] = 'skipped'
    elif fault == 'missing':
        step['conclusion'] = 'success'

    def inspect():
        return ci.inspect_commit(rows, ci.COMMIT, ci.RUNS, expected_skips=[tuple(expected)])

    if fault == 'valid':
        assert inspect()['verified']
    else:
        with pytest.raises(ValueError):
            inspect()


def test_failed_step_cannot_inherit_green_run():
    rows = example()
    rows[0]["jobs"][0]["steps"][0]["conclusion"] = "failure"
    result = ci.inspect(rows)
    assert result["verified"] is False and result["failures"] == [
        "Core draft conformance:semantic-vectors"
    ]


def test_capture_change_and_restart(tmp_path, monkeypatch):
    def allocate(items, done):
        return dict(
            selected=[i["id"] for i in items], dispatch_authorized=False, deferred={}, next_ms=None
        )

    def cycle():
        work = Worklist(tmp_path, ci.V76, allocate)
        work.results["parent"] = dict(commit=ci.COMMIT, verified=True)
        stages = dict(migration_delivery=dict(record="parent"))
        ci.register(work, stages)
        ran = work.execute()
        ci.register(work, stages)
        return ran, stages

    assert cycle()[1]["delivery_ci"]["status"] == "awaiting_capture"
    path = tmp_path / ci.NAME
    path.write_text(json.dumps(example()))
    assert cycle()[1]["delivery_ci"]["status"] == "unreviewed_capture"
    monkeypatch.setattr(ci, "PIN", sha256(path.read_bytes()).hexdigest())
    ran, stages = cycle()
    link = stages["delivery_ci"]
    assert ran and link["verified"] and link["jobs"] == 7 and link["steps"] == 69
    assert link["approval"] is link["acceptance"] is None and link["dispatch_authorized"] is False
    assert cycle() == (False, stages)

    def read(key, kind):
        if key == "parent":
            return dict(digest=ci.digest(dict(commit=ci.COMMIT, verified=True)))
        return json.loads((tmp_path / ("generated-" + ci.V76) / (key + ".json")).read_bytes())

    args = (tmp_path, dict(snapshot_digest=ci.V76), stages, stages, read)
    ci.audit(*args)
    path.write_bytes(b"{}")
    with pytest.raises(ci.InputChanged):
        ci.audit(*args)
    assert cycle()[1]["delivery_ci"]["verified"] is False
