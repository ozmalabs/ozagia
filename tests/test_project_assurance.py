import time
import json

import pytest

from ozagia.harness.project_runner import ProjectRunner
from ozagia.integrations.ozma.project_assurance import inspect, validate
from test_project_runner import fixture


def test_fresh_adversarial_review_unlocks_only_verified_dependent(tmp_path):
    store, intent, policy, first, second, _, source = fixture(tmp_path)
    config = dict(
        why="Prevent duplicate effects",
        level=2,
        implementer="worker",
        delegation="project-policy",
        requirements=[
            dict(
                id="restart",
                why="Preserve the first effect",
                capability="restart-test",
                external=False,
            )
        ],
    )
    policy["tasks"][first]["assurance"] = config
    runs = []

    def execute(row, *_):
        runs.append(row["work_id"])
        source.write_text(row["title"] + "\n")

    runner = ProjectRunner(store, intent, policy, execute, lambda *_: (0, "verified output"))
    assert runner.tick() == "advanced"
    with pytest.raises(ValueError, match="authority_required"):
        runner.tick()
    with pytest.raises(ValueError, match="authority_required"):
        runner.tick()
    assert len(runner.events("assurance")) == 1
    assert runs == [first]
    now = time.time_ns() // 1_000_000

    def facts(spec, pin):
        return dict(
            delegation_current=True,
            capabilities=["review", "restart-test", "repair"],
            observations=[
                dict(
                    requirement="restart",
                    subject=pin,
                    status="passed",
                    evidence="restart-log",
                    observed_ms=now,
                    expires_ms=now + 60000,
                )
            ],
            reviews=[
                dict(
                    reviewer="critic",
                    subject=pin,
                    verdict="pass",
                    fresh=True,
                    adversarial=True,
                    reproduced=True,
                    distinct_model=False,
                    independent_tests=False,
                    isolated=False,
                    operational=False,
                    external=False,
                    evidence="independent-log",
                    issued_ms=now,
                    expires_ms=now + 60000,
                )
            ],
        )

    graph = inspect(runner, [first], provider=facts)[first]
    assert graph["status"] == "evidence_satisfied" and graph["dispatch_authorized"] is False
    assert any(n["value"].get("why") == config["why"] for n in graph["nodes"].values())

    def disputed(spec, pin):
        result = facts(spec, pin)
        result["reviews"][0]["verdict"] = "reject"
        return result

    runner.assurance_provider = disputed
    with pytest.raises(ValueError, match="repair"):
        runner.tick()
    assert runner.events("assurance")[-1]["actions"][0]["action"] == "repair"
    assert len(store.inspect(intent)["attempts"]) == 1
    runner.assurance_provider = facts
    assert runner.tick() == "advanced" and runs == [first, second]
    runner.assurance_provider = None
    with pytest.raises(ValueError, match="authority_required"):
        runner.tick()
    from ozagia.integrations.ozma.project_assurance import host_provider

    directory = tmp_path / "proofs"
    directory.mkdir(mode=0o700)
    runner = ProjectRunner(
        store, intent, policy, execute, lambda *_: pytest.fail("unexpected verification")
    )
    runner.assurance_provider = host_provider(store.root, directory)
    pin = graph["subject"]
    artifact = directory / (pin + ".json")
    envelope = dict(subject=pin, valid_from_ms=now, expires_ms=now + 60000, facts=facts(None, pin))
    artifact.write_text(json.dumps(envelope))
    artifact.chmod(0o644)
    with pytest.raises(ValueError, match="invalid"):
        runner.tick()
    artifact.chmod(0o600)
    assert runner.tick() == "complete"
    assert runs == [first, second]


def test_invalid_assurance_floor():
    with pytest.raises(ValueError):
        validate(dict(why="reason", level=True, implementer="i", delegation="d", requirements=[]))


def test_split_no_dispatch_with_revoked_or_expired_review(tmp_path):
    from ozagia.harness.split_project_runner import SplitProjectRunner
    from ozagia.integrations.ozma.project_assurance import summary
    from test_split_project_runner import Jobs, drive

    store,intent,policy,first,second,_,source = fixture(tmp_path)
    policy.update(inference_slots=1,verifier_slots=1)
    policy['tasks'][first]['assurance'] = dict(why='No replay',level=1,implementer='producer',
        delegation='private-ref',requirements=[dict(id='r',why='Correctness',capability='check',external=False)])
    jobs=Jobs()
    def execute(row,config,paused,checkout):
        (checkout/source.name).write_text(row['title']+'\n')
    runner=SplitProjectRunner(store,intent,policy,execute,lambda key:[key],jobs)
    try:
        drive(runner,lambda:len(jobs.launches)==1)
        jobs.finish(jobs.launches[0][0])
        assert 'authority_required' in runner.tick()
        now=time.time_ns()//1_000_000
        def facts(spec,pin):
            return dict(delegation_current=True,capabilities=['review','check'],
                        observations=[dict(requirement='r',subject=pin,status='passed',evidence='private-test',
                                           observed_ms=now,expires_ms=now+60000)],
                        reviews=[dict(reviewer='private-critic',subject=pin,verdict='pass',fresh=True,adversarial=False,
                                      reproduced=False,distinct_model=False,independent_tests=False,isolated=False,
                                      operational=False,external=False,evidence='private-log',issued_ms=now-1,expires_ms=now)])
        runner.assurance_provider=facts
        assert 'follow-up' in runner.tick()
        assert 'private-' not in json.dumps(summary(inspect(runner,[first],provider=facts)))
        states=iter([True,False])
        runner.assurance_provider=lambda spec,pin:dict(facts(spec,pin),delegation_current=next(states))
        assert 'invalid' in runner.tick()
        assert len(jobs.launches)==1 and all(a['work_id']!=second for a in store.inspect(intent)['attempts'])
    finally:
        runner.close()


def _pub_candidate(**overrides):
    candidate = {
        "repository": "example/repo",
        "base": "a" * 40,
        "tree": "b" * 40,
        "generation": "c" * 64,
        "report": "d" * 64,
    }
    candidate.update(overrides)
    return candidate


def test_publication_readiness_requires_independent_decisions():
    from ozagia.integrations.ozma.project_assurance import publication_readiness

    candidate = _pub_candidate()
    review = dict(actor='reviewer', candidate=dict(candidate), accepted=True)
    approval = dict(actor='owner', candidate=dict(candidate), accepted=True)
    options = dict(worker='worker', reviewers={'reviewer', 'worker'},
                   approvers={'owner', 'reviewer', 'worker'}, review=review, approval=approval)

    def check(**changes):
        return publication_readiness(candidate, **(options | changes))

    assert check(review=None, approval=None) == 'review_required'
    assert check(approval=None) == 'approval_required'
    assert check(review=None) == 'held'
    assert check() == 'ready'
    assert check(approval=dict(approval, actor='reviewer')) == 'held'
    for key, decision in [('review', review), ('approval', approval)]:
        for change in (dict(actor='worker'), dict(actor='unknown'), dict(accepted=False),
                       dict(accepted=1), dict(extra=True), dict(candidate=None)):
            assert check(**{key: decision | change}) == 'held'
        for field, value in candidate.items():
            stale = candidate | {field: 'e' * len(value)}
            assert check(**{key: dict(decision, candidate=stale)}) == 'held'
    assert candidate == _pub_candidate()
    assert check() == 'ready'


@pytest.mark.parametrize('change', [dict(tree='short'), dict(base='A' * 40), dict(repository=' '),
                                    dict(report=None), dict(generation='x' * 64), dict(extra=True)])
def test_publication_readiness_rejects_invalid_subject(change):
    from ozagia.integrations.ozma.project_assurance import publication_readiness

    candidate = _pub_candidate(**change)
    assert publication_readiness(candidate, worker='worker', reviewers={'reviewer'}, approvers={'owner'},
                                 review=None, approval=None) == 'held'
