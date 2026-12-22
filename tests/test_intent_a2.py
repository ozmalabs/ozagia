import json
from pathlib import Path

from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment, resolve_shadow
from ozagia.intent_preview import preview


def policy(*rules):
    return resolve_policy(tuple(IntentRule(key, value, kind,
        Provenance("explicit", source), scope) for key, value, kind, source, scope in rules))


def fixture():
    raw = json.loads((Path(__file__).parent / "fixtures/intent_a0.json").read_text())
    c = raw["catalog"]
    catalog = CatalogSnapshot(c["revision"], tuple(Deployment(
        row["id"], row["local"], row["available"], tuple(row["capabilities"]),
        row["latency_ms"]) for row in c["deployments"]))
    p = policy(("locality", "host_only", "mandatory", "user", "project"),
               ("question_route", "prefer_low_latency", "preference", "user", "project"),
               ("independent_review", "required", "mandatory", "user", "project"))
    return raw, catalog, p


def test_a0_replay_semantics():
    _, catalog, p = fixture()
    evidence = resolve_shadow(task="question", policy=p, catalog=catalog,
                              evidence={"fresh": True, "sufficient": True})
    assert (evidence.route, evidence.model_calls, evidence.deployment) == ("reuse_evidence", 0, None)
    change = resolve_shadow(task="change", policy=p, catalog=catalog,
                            required_capability="code")
    assert change.route == "local_inference_candidate"
    assert change.deployment == "local/change"
    assert change.model_calls == 1
    blocked = resolve_shadow(task="change_review", policy=p, catalog=catalog,
                             required_capability="independent_review")
    assert blocked.route == "blocked" and blocked.deployment is None
    pinned = resolve_shadow(task="question", policy=p, catalog=catalog,
                            pin="local/quick", required_capability="answer")
    assert pinned.route == "pinned" and pinned.deployment == "local/quick"


def test_pin_is_exact_and_locality_is_fail_closed():
    _, catalog, p = fixture()
    assert resolve_shadow(task="question", policy=p, catalog=catalog,
                          pin="remote/team").route == "blocked"
    unknown = CatalogSnapshot("rev", (Deployment("maybe/model", None, None),))
    assert resolve_shadow(task="question", policy=p, catalog=unknown).route == "blocked"


def test_task_requirements_survive_reuse_and_weaker_caller_hints():
    _, catalog, p = fixture()
    evidence = {"fresh": True, "sufficient": True}
    assert resolve_shadow(task="change_review", policy=p, catalog=catalog,
                          evidence=evidence, required_capability="answer").route == "blocked"
    assert resolve_shadow(task="question", policy=p, catalog=catalog,
                          evidence=evidence, pin="absent").route == "blocked"
    remote = CatalogSnapshot("r", (Deployment("remote", False, True, ("code",)),))
    assert resolve_shadow(task="change", policy=policy(), catalog=remote).route == "inference_candidate"


def test_conflict_and_missing_catalog_block_deterministically():
    conflict = policy(("locality", "host_only", "mandatory", "user", "project"),
                      ("locality", "remote_allowed", "mandatory", "owner", "project"))
    assert resolve_shadow(task="change", policy=conflict, catalog=None).reason == "effective policy has unresolved conflicts"
    _, _, p = fixture()
    first = resolve_shadow(task="question", policy=p, catalog=None)
    second = resolve_shadow(task="question", policy=p, catalog=None)
    assert first == second and first.route == "blocked"


def test_preview_is_read_only_and_does_not_leak_rejected_ids():
    result = preview({"task": "question", "rules": [{"key": "locality", "value": "host_only", "kind": "mandatory"}],
        "catalog": {"revision": "r", "deployments": [
            {"id": "remote/secret", "local": False, "available": True, "capabilities": ["answer"]},
            {"id": "local/good", "local": True, "available": True, "capabilities": ["answer"]}]},
        "required_capability": "answer"})
    assert result["deployment"] == "local/good"
    assert "remote/secret" not in json.dumps(result)
    assert result["dispatch"] is False and result["model_calls"] == 1
