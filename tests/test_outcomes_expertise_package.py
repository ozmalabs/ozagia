from __future__ import annotations

import json
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.expertise import (
    activate_expertise,
    define_expertise,
    project_expertise,
    revoke_expertise,
    worker_context,
)
from ozagia.core.outcomes.expertise_eval import score_held_out_comparison
from ozagia.core.outcomes.expertise_package import (
    _check_applicability,
    export_expertise_package,
    import_expertise_package,
    parse_expertise_package,
    serialize_expertise_package,
)
from ozagia.core.outcomes.store import OutcomeStore


def _source_package(root: Path) -> dict:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Prepare scoped review expertise", intent_id="source-intent")[
            "intent_id"]
    define_expertise(
        store, intent, "python-review", 1,
        "Inspect changed code and callers.\n"
        "Check current verification evidence.\n",
        scope_ref=intent,
        provenance_refs=["paper:review-method", "evidence:source-case-1"],
        applicability={"languages": ["python"]},
    )
    return export_expertise_package(store, intent, "python-review", 1)


def _recipient(root: Path) -> tuple[OutcomeStore, str, str]:
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Review the selected Python changes", intent_id="recipient-intent")[
            "intent_id"]
    work = store.add_work(intent, "Review the Python change",
                          work_id="recipient-work")
    return store, intent, work["work_id"]


def _recipient_capabilities() -> dict[str, list[str]]:
    return {"languages": ["python", "rust"]}


def test_package_roundtrip_import_evaluate_activate_revoke_and_replay(
        tmp_path: Path) -> None:
    package = _source_package(tmp_path / "source")
    encoded = serialize_expertise_package(package)
    parsed = parse_expertise_package(encoded)
    assert parsed["expertise"]["content"] == (
        "Inspect changed code and callers.\n"
        "Check current verification evidence.\n")
    assert parsed == package
    assert serialize_expertise_package(parsed) == encoded

    store, intent, work_id = _recipient(tmp_path / "recipient")
    imported = import_expertise_package(
        store, intent, parsed, scope_ref=intent,
        consumer_applicability=_recipient_capabilities())
    assert imported["expertise_id"] == "python-review"
    assert imported["version"] == 1
    assert imported["active"] is False
    assert imported["duplicate"] is False
    assert "paper:review-method" in imported["provenance_refs"]
    assert any(ref.startswith("expertise-package-sha256:")
               for ref in imported["provenance_refs"])
    assert ("expertise-source-revision:"
            + package["source"]["revision_hash"]
            in imported["provenance_refs"])

    repeated = import_expertise_package(
        store, intent, parsed, scope_ref=intent,
        consumer_applicability=_recipient_capabilities())
    assert repeated["duplicate"] is True
    assert repeated["definition_ref"] == imported["definition_ref"]
    assert len(project_expertise(store, intent)) == 1

    # The imported version can be scored as an explicit offline comparison.
    report = score_held_out_comparison([{
        "case_id": "heldout-python-1",
        "held_out": True,
        "expected": "verified",
        "expected_evidence_ref": "label:expected-outcome",
        "arms": {
            "baseline": {
                "observed": "verified", "duration_ms": 100,
                "cost_microusd": 10, "evidence_ref": "evidence:baseline",
            },
            "with_expertise": {
                "observed": "verified", "duration_ms": 90,
                "cost_microusd": 8, "evidence_ref": "evidence:expertise",
            },
        },
    }], expertise_authoring_ms=25, expertise_review_ms=5)
    assert report["arms"]["with_expertise"][
        "total_duration_per_verified_outcome_ms"] == 120
    assert report["arms"]["with_expertise"][
        "execution_cost_microusd"] == 8
    assert report["arms"]["with_expertise"][
        "total_cost_including_expertise_overhead_microusd"] is None
    assert report["arms"]["with_expertise"][
        "total_cost_per_verified_outcome_microusd"] is None

    activate_expertise(store, intent, "python-review", 1, scope_ref=intent)
    started = store.start_attempt(
        intent, work_id, attempt_id="recipient-attempt",
        expertise_ids=["python-review"])
    assert started["expertise_pins"][0]["content_sha256"] == (
        package["expertise"]["content_sha256"])
    revoke_expertise(store, intent, "python-review", 1, scope_ref=intent)

    reopened = OutcomeStore(tmp_path / "recipient")
    state = reopened.materialize()
    assert state.attempts["recipient-attempt"].expertise_pins == (
        started["expertise_pins"])
    assert state.attempts["recipient-attempt"].outcome == "cancelled"
    assert project_expertise(reopened, intent)[0]["active"] is False
    with pytest.raises(OutcomeStaleError, match="not running"):
        worker_context(reopened, intent, "recipient-attempt")


def test_package_detects_content_and_package_tampering(tmp_path: Path) -> None:
    package = _source_package(tmp_path / "source")

    content_tampered = json.loads(serialize_expertise_package(package))
    content_tampered["expertise"]["content"] = "silently changed"
    with pytest.raises(OutcomeValidationError, match="content digest"):
        serialize_expertise_package(content_tampered)

    envelope_tampered = dict(package)
    envelope_tampered["source"] = {
        **package["source"], "intent_id": "different-source",
    }
    with pytest.raises(OutcomeValidationError, match="package digest"):
        serialize_expertise_package(envelope_tampered)

    with pytest.raises(OutcomeValidationError, match="duplicate JSON keys"):
        parse_expertise_package(b'{"schema":"a","schema":"b"}')


def test_package_text_rejects_unpaired_surrogate_as_validation_error() -> None:
    with pytest.raises(OutcomeValidationError, match="valid Unicode"):
        parse_expertise_package("\ud800")


def test_import_refuses_incompatible_context_features_and_scope(
        tmp_path: Path) -> None:
    package = _source_package(tmp_path / "source")
    store, intent, _work_id = _recipient(tmp_path / "recipient")

    with pytest.raises(OutcomeStaleError, match="incompatible"):
        import_expertise_package(
            store, intent, package, scope_ref=intent,
            consumer_applicability={"languages": ["rust"]})
    with pytest.raises(OutcomeStaleError, match="context is required"):
        import_expertise_package(store, intent, package, scope_ref=intent)
    with pytest.raises(OutcomeStaleError, match="scope"):
        import_expertise_package(
            store, intent, package, scope_ref="unlinked-project",
            consumer_applicability=_recipient_capabilities())

    unsupported = json.loads(serialize_expertise_package(package))
    unsupported["compatibility"]["required_features"].append("remote-execution")
    # Feature compatibility is checked before the envelope digest, so an
    # attacker cannot turn a well-formed package into a supported feature set.
    with pytest.raises(OutcomeValidationError, match="unsupported features"):
        import_expertise_package(
            store, intent, unsupported, scope_ref=intent,
            consumer_applicability=_recipient_capabilities())


@pytest.mark.parametrize(
    ("required", "supported"),
    [([True], [1]), (1, True), ([1], [True])],
)
def test_applicability_requires_json_primitive_type_match(
        required, supported) -> None:
    with pytest.raises(OutcomeStaleError, match="incompatible"):
        _check_applicability(
            {"capability": required}, {"capability": supported})


def test_imported_package_does_not_auto_activate_or_rebind_old_revision(
        tmp_path: Path) -> None:
    package = _source_package(tmp_path / "source")
    store, intent, work_id = _recipient(tmp_path / "recipient")
    result = import_expertise_package(
        store, intent, package, scope_ref=intent,
        consumer_applicability=_recipient_capabilities())
    assert result["active"] is False
    with pytest.raises(OutcomeStaleError, match="not active"):
        store.start_attempt(intent, work_id, expertise_ids=["python-review"])

    activate_expertise(store, intent, "python-review", 1, scope_ref=intent)
    started = store.start_attempt(
        intent, work_id, attempt_id="attempt-before-revision",
        expertise_ids=["python-review"])
    store.finish_attempt(intent, started["attempt_id"], "succeeded")
    store.revise_intent(intent, "Review the selected Python changes carefully")
    revised_work = store.add_work(
        intent, "Review the next Python change", work_id="recipient-work-v2")
    reopened = OutcomeStore(tmp_path / "recipient")
    assert reopened.materialize().attempts[
        "attempt-before-revision"].expertise_pins == started["expertise_pins"]
    with pytest.raises(OutcomeStaleError, match="not active"):
        reopened.start_attempt(
            intent,
            revised_work["work_id"],
            expertise_ids=["python-review"],
        )
