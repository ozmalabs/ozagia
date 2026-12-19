from hashlib import sha256
import json

import pytest

from ozagia.core import fixture_review
from ozagia.core.fixture_deadline import version


def test_deadline_preserves_original_time_and_failed_generation(tmp_path, monkeypatch):
    monkeypatch.setattr(fixture_review, "sandbox", lambda *_: dict(count=1, failures=0, errors=[]))
    monkeypatch.setattr(fixture_review.time, "time", lambda: 100)
    runner = dict(fixture="conformance/golden/x.json", suite="conformance/test_x.py", runtime="one")

    def run(snapshot):
        packet = dict(
            task=dict(id="t", needs=[], summary="`conformance/golden/x.json`"),
            revision="a",
            snapshot=snapshot,
        )
        job, _ = version(tmp_path, packet, runner, now=100)
        ev = fixture_review.fixture_review(
            packet,
            {runner["fixture"]: b"{}", runner["suite"]: b"test"},
            runner["suite"],
            runner["fixture"],
            tmp_path,
            runner=dict(runner, job=job),
        )
        path = tmp_path / (sha256(json.dumps([snapshot, "t", job]).encode()).hexdigest() + ".json")
        path.write_text(
            json.dumps(
                dict(
                    task="t",
                    snapshot=snapshot,
                    dispatch_authorized=False,
                    status=ev["status"],
                    evidence=ev,
                )
            )
        )
        return packet, job, path

    packet, job, path = run("one")
    other, _, _ = run("two")
    assert version(tmp_path, packet, runner, now=86499) == (job, 86500)
    assert version(tmp_path, other, runner, now=86499) == (job, 86500)
    assert version(tmp_path, packet, runner, now=86500)[0] != job
    assert version(tmp_path, packet, dict(runner, runtime="new"), now=101)[0] != job
    with pytest.raises(ValueError):
        version(tmp_path, packet, runner, now=99)
    path.write_text(
        json.dumps(dict(task="t", snapshot="one", dispatch_authorized=False, status="running"))
    )
    assert version(tmp_path, packet, runner, now=90000) == (job, None)
    with pytest.raises(ValueError):
        version(tmp_path, other, runner, now=101)
