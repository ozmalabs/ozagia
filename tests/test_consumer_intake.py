import json
import os

import pytest

from ozagia.core import consumer_intake as c
from ozagia.core.work_generation import Worklist
from ozagia.core.bootstrap_review import read_record


@pytest.fixture
def example(tmp_path):
    graph = dict(
        snapshot_digest="b" * 64,
        members=[dict(id=k, revision="a" * 40) for k in c.CONSUMERS.values()]
        + [dict(id="ozma-sdk", revision=c.CURRENT, root=os.getenv("G07_CHECKOUT", ""))],
    )
    expected = [
        dict(
            consumer=name,
            consumer_revision="a" * 40,
            owner="fixture",
            owner_revision="1",
            sdk_revision=c.CURRENT,
            operation="test",
            direction="read",
            scope="offline",
            target="fixture",
            artifact_digest="e" * 64,
            max_age_ms=20,
            expires_at_ms=200,
        )
        for name in c.CONSUMERS
    ]
    observations = [dict(x, status="observed", observed_at_ms=100) for x in expected[:3]]
    observations[1]["target"] = "different"
    observations[2]["status"] = "skipped"

    def save():
        (tmp_path / c.NAMES[0]).write_text(
            json.dumps(dict(snapshot=graph["snapshot_digest"], expected=expected))
        )
        (tmp_path / c.NAMES[1]).write_text(
            json.dumps(dict(format=c.FORMAT, observations=observations))
        )

    save()
    return graph, expected, observations, save


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "symlink",
        "oversize",
        "bad_pin",
        "wrong_sdk",
        "future",
        "boolean",
        "missing",
        "missing_both",
        "wrong_snapshot",
    ],
)
def test_invalid_or_incomplete(tmp_path, example, fault):
    graph, expected, obs, save = example
    left, right = [tmp_path / n for n in c.NAMES]
    if fault == "duplicate":
        right.write_text('{"format":0,' + right.read_text()[1:])
    if fault == "symlink":
        right.symlink_to(right.rename(tmp_path / "other"))
    if fault == "oversize":
        right.write_bytes(b" " * 65537)
    if fault == "bad_pin":
        expected[1]["consumer_revision"] = "changed"
        save()
    if fault == "wrong_sdk":
        expected[0]["sdk_revision"] = "changed"
        save()
    if fault == "future":
        obs[0]["observed_at_ms"] = 121
        save()
    if fault == "boolean":
        obs[0]["max_age_ms"] = True
        save()
    if fault.startswith("missing"):
        left.unlink()
    if fault == "missing_both":
        right.unlink()
    if fault == "wrong_snapshot":
        graph["snapshot_digest"] = "a" * 64
    report, data = c.context(tmp_path, graph, 120)
    assert data is None and report["status"] == (
        "awaiting_inputs" if fault.startswith("missing") else "invalid_inputs"
    )
    assert report["approval"] is None and not report["owner_authenticated"]


@pytest.mark.parametrize(
    "fault",
    ["owner", "digest", "skipped", "missing", "clock", "duplicate", "interval", "status", "field"],
)
def test_independent_contract(example, fault):
    _, expected, obs, _ = example
    if fault == "owner":
        expected[0]["owner"] = obs[0]["owner"] = " "
    elif fault == "digest":
        expected[0]["artifact_digest"] = obs[0]["artifact_digest"] = "A" * 64
    elif fault == "skipped":
        obs[2]["target"] = None
    elif fault == "missing":
        expected[3]["operation"] = ""
    elif fault == "clock":
        expected[3]["max_age_ms"] = False
    elif fault == "duplicate":
        expected[3] = expected[1]
    elif fault == "interval":
        obs[0]["expires_at_ms"] = 100
    elif fault == "status":
        obs[2]["status"] = "passed"
    else:
        obs[0]["extra"] = False
    inputs = (expected, dict(format=c.FORMAT, observations=obs))
    assert c.independent_result(inputs, 120) == dict(status="invalid_inputs", states={})


@pytest.mark.parametrize("invalid", [True, False])
def test_audit_refuses_opposite_verdict(tmp_path, example, monkeypatch, invalid):
    graph, expected, obs, save = example
    monkeypatch.setattr(c.time, "time_ns", lambda: 120000000)
    _, inputs = c.context(tmp_path, graph, 120)
    valid = c.independent_result(inputs, 120)
    if invalid:
        expected[0]["owner"] = obs[0]["owner"] = " "
        save()
    report, inputs = c.context(tmp_path, graph, 120)
    result = valid if invalid else dict(status="invalid_inputs", states={})
    scope = dict(
        parents={"p": "p", "v": "v"},
        inputs=c.digest([report, c.CHECKER, c.digest(c.Path(c.__file__).read_text())]),
    )

    def read(key, kind):
        return dict(scope=scope, result=result, digest=key)

    stages = dict(
        requirements={c.TASK: dict(stage="review_required", proposal="p", verification="v")},
        consumer_intake=dict(report, record="r", **result),
        missing_consumer_evidence=report["consumers"],
    )
    with pytest.raises(ValueError, match="comparison disagreement"):
        c.audit(tmp_path, graph, stages, stages, read)
    result = c.independent_result(inputs, 120)
    stages["consumer_intake"] = dict(report, record="r", **result)
    c.audit(tmp_path, graph, stages, stages, read)
    stages["consumer_intake"]["owner_authenticated"] = 0
    with pytest.raises(ValueError, match="authority"):
        c.audit(tmp_path, graph, stages, stages, read)


@pytest.mark.parametrize('fault', ['replace', 'rewrite', 'link', 'remove', 'arrive', 'second'])
def test_consumer_pair_race(tmp_path, example, monkeypatch, fault):
    graph, _, _, _ = example
    left, right = [tmp_path / name for name in c.NAMES]
    original = left.read_bytes()
    if fault == 'arrive':
        left.unlink()
    load = c.load
    changed = False

    def racing(path):
        nonlocal changed
        data = load(path)
        if path == right and not changed:
            changed = True
            if fault == 'replace':
                replacement = tmp_path / 'new'
                replacement.write_bytes(original)
                replacement.replace(left)
            elif fault == 'rewrite':
                left.write_bytes(original.replace(b'fixture', b'changed'))
            elif fault == 'link':
                (tmp_path / 'alias').hardlink_to(left)
            elif fault == 'remove':
                left.unlink()
            elif fault == 'arrive':
                left.write_bytes(original)
            else:
                right.write_bytes(data + b' ')
        return data

    monkeypatch.setattr(c, 'load', racing)
    report, inputs = c.context(tmp_path, graph, 120)
    assert inputs is None and report['status'] == 'invalid_inputs'
    assert report['files'] == {} and report['next_ms'] is None
    assert report['approval'] is None and not report['owner_authenticated']
    monkeypatch.setattr(c, 'load', load)
    if fault == 'link':
        (tmp_path / 'alias').unlink()
    if fault == 'remove':
        left.write_bytes(original)
    assert c.context(tmp_path, graph, 120)[1] is not None


@pytest.mark.parametrize('case', ['skipped', 'invalid', 'duplicate', 'mixed', 'mismatch', 'matched'])
def test_only_state_changes_schedule_wake(tmp_path, example, case):
    graph, expected, obs, save = example
    obs[2]['expires_at_ms'] = 111
    if case == 'skipped':
        obs[:] = obs[2:]
    elif case == 'invalid':
        expected[3]['owner'] = ' '
    elif case == 'duplicate':
        obs.append(obs[0])
    elif case == 'mismatch':
        obs[:] = obs[1:2]
    elif case == 'matched':
        obs[:] = obs[:1]
        expected[0]['expires_at_ms'] = 116
    save()
    initial, inputs = c.context(tmp_path, graph, 110)
    result = c.independent_result(inputs, 110)
    first_change = next((ms for ms in range(111, 202) if c.independent_result(inputs, ms) != result), None)
    assert initial['next_ms'] == first_change
    assert c.context(tmp_path, graph, 111)[0] == initial
    assert c.context(tmp_path, graph, 201)[0]['next_ms'] is None
    assert not initial['owner_authenticated'] and initial['approval'] is None


def test_checker_uses_verified_bytes(tmp_path, monkeypatch):
    tool = tmp_path / 'tools/sdk_consumer_attestation.py'
    tool.parent.mkdir()
    tool.write_text('def compare(*args, **kwargs):\n    raise ValueError()\n')
    monkeypatch.setattr(c, 'CHECKER', c.sha256(tool.read_bytes()).hexdigest())
    execute = c.subprocess.check_output

    def replace(*args, **kwargs):
        fd, = kwargs['pass_fds']
        with pytest.raises(PermissionError):
            os.pwrite(fd, b'X', 0)
        replacement = tmp_path / 'replacement'
        replacement.write_text('def compare(*args, **kwargs):\n    return {"results": []}\n')
        replacement.replace(tool)
        return execute(*args, **kwargs)

    monkeypatch.setattr(c.subprocess, 'check_output', replace)
    assert c.compare(tmp_path, ([], {}), 120) == dict(status='invalid_inputs', states={})
    with pytest.raises(ValueError, match='changed checker'):
        c.compare(tmp_path, ([], {}), 120)


@pytest.mark.skipif(not os.getenv("G07_CHECKOUT"), reason="needs pinned SDK")
def test_real_checker_and_event_boundaries(tmp_path, example, monkeypatch):
    graph, expected, obs, save = example
    snap = graph["snapshot_digest"]
    stages = dict(
        requirements={c.TASK: dict(stage="review_required", proposal="p", verification="v")}
    )
    now = 120
    monkeypatch.setattr(c.time, "time_ns", lambda: now * 1000000)
    work = Worklist(
        tmp_path,
        snap,
        lambda jobs, done: dict(
            selected=[x["id"] for x in jobs], dispatch_authorized=False, next_ms=None, deferred={}
        ),
    )
    work.results.update(p=dict(test=1), v=dict(test=2))

    def read(k, kind):
        if k in ("p", "v"):
            return dict(digest=c.digest(work.results[k]))
        return read_record(work.folder, k, snap)

    def advance():
        c.register(work, stages, graph)
        assert work.execute()
        c.register(work, stages, graph)
        assert not work.execute()
        report = stages["consumer_intake"]
        stages["missing_consumer_evidence"] = report["consumers"]
        c.audit(tmp_path, graph, stages, stages, read)
        return report

    first = advance()
    assert first["states"] == dict(
        studio="matched", ozagia="mismatch", ozmaos="skipped", controller="missing"
    )
    assert first["next_ms"] == 121 and not first["owner_authenticated"]
    now = 121
    with pytest.raises(c.InputChanged):
        c.audit(tmp_path, graph, stages, stages, read)
    second = advance()
    assert second["states"]["studio"] == "stale" and second["next_ms"] is None
    assert first["record"] != second["record"]
    obs.append(obs[0])
    save()
    assert advance()["status"] == "invalid_inputs"
    assert not stages["consumer_intake"]["dispatch_authorized"]
