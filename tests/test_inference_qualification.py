from ozagia.integrations.ozma.inference_qualification import qualify, replay
import pytest


def test_replay_binds_attempt_revision_policy_and_verifier(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace as Record
    from ozagia.core.outcomes import store

    policy = 'a' * 64
    attempt = dict(attempt_id='r', work_id='w', revision_hash='rev')
    detail = dict(policy=policy, status='passed', exit_code=0)
    evidence = dict(method='parked-verification', source='local-project-runner', refs=['r','w'],
                    revision_hash='rev', detail=json.dumps(detail))
    scan = Record(state='current', records=[
        Record(event='attempt.started', intent_id='i', seq=1, payload=dict(attempt, assignment_ref=policy)),
        Record(event='evidence.recorded', record_id='e', intent_id='i', seq=2, payload=evidence),
        Record(event='attempt.finished', intent_id='i', seq=3,
               payload=dict(attempt, evidence_refs=['e'], outcome='succeeded')),
        Record(event='attempt.finished', intent_id='i', seq=4, payload=dict(attempt_id='milestone', evidence_refs=['e'])),
    ])
    monkeypatch.setattr(store, '_scan_journal', lambda _: scan)
    usage = tmp_path / 'usage.json'
    usage.write_text(json.dumps([dict(principal='p', request='r', actual=0,
                                      receipt=dict(id='r', input=4, output=2, elapsed_ms=6))]))
    assert replay(usage, tmp_path, principal='p')['policies'][policy]['verified_final'] == 1
    with pytest.raises(ValueError, match='single-principal'):
        replay(usage, tmp_path, principal='other')
    evidence['detail'] = json.dumps(dict(detail, exit_code=1))
    with pytest.raises(ValueError, match='does not match'):
        replay(usage, tmp_path, principal='p')
    scan.state = 'partial'
    with pytest.raises(ValueError, match='complete journal'):
        replay(usage, tmp_path, principal='p')


def test_qualifies_complete_trajectory_without_leaking_evidence():
    rows = [
        {
            "request": "r1",
            "reserved": 8,
            "actual": 5,
            "receipt": {"input": 2, "output": 3, "elapsed_ms": 7},
            "decision": {"status": "ok"},
        },
        {
            "request": "r2",
            "reserved": 9,
            "actual": 6,
            "receipt": {"input": 3, "output": 4, "elapsed_ms": 8},
            "decision": {"status": "ok"},
        },
    ]
    outcomes = {
        rid: {
            "verified": rid == "r2",
            "sequence": int(rid[1]),
            "evidence": "private evidence",
            "trajectory": "task-1",
            "policy": "p",
        }
        for rid in ("r1", "r2")
    }
    result = qualify(reversed(rows), outcomes, min_samples=1)
    summary = result["policies"]["p"]
    assert summary["attempts"] == 2
    assert summary["trajectories"] == 1
    assert summary["verified_final"] == 1
    assert summary["reserved_micro_usd"] == 17
    assert summary["actual_micro_usd"] == 11
    assert summary["input_tokens"] == 5
    assert summary["elapsed_ms"] == 15
    assert summary["sufficient_support"] is True
    assert result["promotion"] == "none"
    assert "private evidence" not in repr(result)


def test_incomplete_and_unknown_are_not_successes():
    result = qualify(
        [
            {
                "request": "x",
                "reserved": 4,
                "actual": None,
                "receipt": None,
                "decision": {"status": "blocked"},
            }
        ],
        {},
    )
    summary = result["policies"]["unknown"]
    assert summary["unknown"] == 1
    assert summary["blocked"] == 1
    assert summary["verified_final"] == 0
    assert summary["sufficient_support"] is False


def test_missing_attempt_and_duplicate_ids_cannot_qualify():
    row = dict(request="b", reserved=10, actual=3, receipt=dict(input=1, output=2, elapsed_ms=3))
    outcomes = {
        name: dict(verified=True, evidence="ref", sequence=i, policy="pilot", trajectory="one")
        for i, name in enumerate(("a", "b"))
    }
    report = qualify([row], outcomes, min_samples=1)
    assert report["incomplete_evidence"] == 1
    assert not report["policies"]["pilot"]["sufficient_support"]
    assert report["policies"]["pilot"]["verified_final"] == 0
    with pytest.raises(ValueError, match="unique request"):
        qualify([row, row], outcomes)
    with pytest.raises(ValueError, match="one principal"):
        qualify([row, dict(row, request="a", principal="other")], outcomes)


def test_verified_failure_is_complete_and_not_unknown():
    row = dict(request="a", actual=0, receipt=dict(input=1, output=1, elapsed_ms=7))
    outcome = dict(verified=False, evidence="ref", trajectory="t", policy="pilot")
    summary = qualify([row], {"a": outcome})["policies"]["pilot"]
    assert summary["complete"] == 1 and summary["unknown"] == summary["verified_final"] == 0
