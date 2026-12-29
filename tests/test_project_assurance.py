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


def _auth_record(actor, candidate, issued, expires, accepted=True):
    import copy

    return dict(actor=actor, candidate=copy.deepcopy(candidate), accepted=accepted,
                issued=issued, expires=expires)


def _auth_valid_records(candidate, review_issued=900, approval_issued=950, expires=1100):
    return {
        'review': _auth_record('reviewer', candidate, review_issued, expires),
        'approval': _auth_record('owner', candidate, approval_issued, expires),
    }


def _auth_resolve(records, calls=None):
    import copy

    def resolve(role, ref):
        if calls is not None:
            calls.append((role, ref))
        return copy.deepcopy(records[role])

    return resolve


def _auth_kwargs(**overrides):
    kwargs = dict(worker='worker', reviewers={'reviewer'}, approvers={'owner'},
                  review_ref='review-ref', approval_ref='approval-ref', now=1000)
    kwargs.update(overrides)
    return kwargs


def test_authenticated_publication_valid_and_boundaries():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    records = _auth_valid_records(candidate)
    calls = []
    assert authenticated_publication(candidate, resolve=_auth_resolve(records, calls),
                                     **_auth_kwargs()) == 'ready'
    assert calls.count(('review', 'review-ref')) >= 2
    assert calls.count(('approval', 'approval-ref')) >= 2
    assert set(calls) == {('review', 'review-ref'), ('approval', 'approval-ref')}
    assert candidate == _pub_candidate()
    assert records == _auth_valid_records(candidate)
    # Boundaries: issued == now, expires == now + 1, approval issued == review issued.
    boundary = _auth_valid_records(candidate, review_issued=1000, approval_issued=1000, expires=1001)
    assert authenticated_publication(candidate, resolve=_auth_resolve(boundary),
                                     **_auth_kwargs()) == 'ready'


def test_authenticated_publication_missing_refs_pass_through():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    calls = []
    assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate), calls),
                                     **_auth_kwargs(review_ref=None, approval_ref=None)) == 'review_required'
    assert calls == []
    calls = []
    assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate), calls),
                                     **_auth_kwargs(approval_ref=None)) == 'approval_required'
    assert calls and all(role == 'review' for role, _ in calls)
    # Review missing but approval supplied mirrors publication_readiness: held.
    assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate)),
                                     **_auth_kwargs(review_ref=None)) == 'held'
    # An invalid review with approval missing is held, not approval_required.
    records = _auth_valid_records(candidate)
    records['review']['accepted'] = False
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs(approval_ref=None)) == 'held'


def test_authenticated_publication_unavailable_and_malformed():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()

    def raising_review(role, ref):
        if role == 'review':
            raise RuntimeError('unavailable')
        return _auth_record('owner', candidate, 950, 1100)

    def raising_approval(role, ref):
        if role == 'approval':
            raise RuntimeError('unavailable')
        return _auth_record('reviewer', candidate, 900, 1100)

    assert authenticated_publication(candidate, resolve=raising_review, **_auth_kwargs()) == 'held'
    assert authenticated_publication(candidate, resolve=raising_approval, **_auth_kwargs()) == 'held'
    assert authenticated_publication(candidate, resolve=lambda role, ref: None, **_auth_kwargs()) == 'held'
    assert authenticated_publication(candidate, resolve=lambda role, ref: [], **_auth_kwargs()) == 'held'
    assert authenticated_publication(candidate, resolve=lambda role, ref: 'record', **_auth_kwargs()) == 'held'
    for role in ('review', 'approval'):
        for changes in (dict(accepted=1), dict(accepted='true'), dict(actor=''), dict(actor=None),
                        dict(actor=123), dict(issued=True), dict(issued=900.0), dict(expires='1100'),
                        dict(expires=None), dict(extra=True)):
            records = _auth_valid_records(candidate)
            records[role].update(changes)
            assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                             **_auth_kwargs()) == 'held'
        for missing in ('actor', 'candidate', 'accepted', 'issued', 'expires'):
            records = _auth_valid_records(candidate)
            records[role].pop(missing)
            assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                             **_auth_kwargs()) == 'held'
        records = _auth_valid_records(candidate)
        records[role]['candidate'] = dict(candidate, tree='e' * 40)
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
        records = _auth_valid_records(candidate)
        records[role]['candidate'] = None
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
    for bad_now in (True, 1000.0, '1000', -1):
        assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate)),
                                         **_auth_kwargs(now=bad_now)) == 'held'


def test_authenticated_publication_changed_on_reresolve():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()

    def make_record(role):
        return _auth_record('reviewer' if role == 'review' else 'owner', candidate,
                            900 if role == 'review' else 950, 1100)

    counts = {}

    def resolve_accepted(role, ref):
        counts[role] = counts.get(role, 0) + 1
        record = make_record(role)
        if counts[role] > 1:
            record['accepted'] = False
        return record

    assert authenticated_publication(candidate, resolve=resolve_accepted, **_auth_kwargs()) == 'held'

    counts = {}

    def resolve_candidate(role, ref):
        counts[role] = counts.get(role, 0) + 1
        record = make_record(role)
        if counts[role] > 1:
            record['candidate'] = dict(candidate, tree='e' * 40)
        return record

    assert authenticated_publication(candidate, resolve=resolve_candidate, **_auth_kwargs()) == 'held'

    # In-place mutation of the same returned object must be caught by a deepcopy snapshot.
    shared = {}

    def resolve_shared(role, ref):
        if role not in shared:
            shared[role] = make_record(role)
        else:
            shared[role]['accepted'] = False
        return shared[role]

    assert authenticated_publication(candidate, resolve=resolve_shared, **_auth_kwargs()) == 'held'


def test_authenticated_publication_expired_and_out_of_order():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    for expires in (1000, 999, 900):
        records = _auth_valid_records(candidate, expires=expires)
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
    for review_issued, approval_issued in ((1001, 1001), (-1, 950), (900, -1)):
        records = _auth_valid_records(candidate, review_issued=review_issued,
                                      approval_issued=approval_issued)
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
    records = _auth_valid_records(candidate, review_issued=900, approval_issued=899)
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs()) == 'held'
    records = _auth_valid_records(candidate, review_issued=900, approval_issued=900)
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs()) == 'ready'


def test_authenticated_publication_self_approved_and_authority_rules():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    records = _auth_valid_records(candidate)
    records['approval']['actor'] = 'reviewer'
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs(approvers={'owner', 'reviewer'})) == 'held'
    records = _auth_valid_records(candidate)
    records['review']['actor'] = 'worker'
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs(reviewers={'reviewer', 'worker'})) == 'held'
    records = _auth_valid_records(candidate)
    records['approval']['actor'] = 'worker'
    assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                     **_auth_kwargs(approvers={'owner', 'worker'})) == 'held'
    for role in ('review', 'approval'):
        records = _auth_valid_records(candidate)
        records[role]['actor'] = 'stranger'
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
        records = _auth_valid_records(candidate)
        records[role]['accepted'] = False
        assert authenticated_publication(candidate, resolve=_auth_resolve(records),
                                         **_auth_kwargs()) == 'held'
    bad = _pub_candidate(tree='short')
    assert authenticated_publication(bad, resolve=_auth_resolve(_auth_valid_records(bad)),
                                     **_auth_kwargs()) == 'held'


def test_authenticated_publication_distinct_and_invalid_refs():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate)),
                                     **_auth_kwargs(review_ref='same-ref', approval_ref='same-ref')) == 'held'
    for bad_ref in ('', '   ', 123, 1.5, True, b'review-ref', ['review-ref']):
        assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate)),
                                         **_auth_kwargs(review_ref=bad_ref)) == 'held'
        assert authenticated_publication(candidate, resolve=_auth_resolve(_auth_valid_records(candidate)),
                                         **_auth_kwargs(approval_ref=bad_ref)) == 'held'


def test_authenticated_publication_does_not_mutate_host_records():
    from ozagia.integrations.ozma.project_assurance import authenticated_publication

    candidate = _pub_candidate()
    records = _auth_valid_records(candidate)
    reviewers = {'reviewer'}
    approvers = {'owner'}

    def resolve(role, ref):
        return records[role]

    assert authenticated_publication(candidate, worker='worker', reviewers=reviewers,
                                     approvers=approvers, review_ref='review-ref',
                                     approval_ref='approval-ref', resolve=resolve, now=1000) == 'ready'
    assert candidate == _pub_candidate()
    assert records == _auth_valid_records(candidate)
    assert reviewers == {'reviewer'} and approvers == {'owner'}
