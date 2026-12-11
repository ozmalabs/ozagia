from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import shutil
from types import SimpleNamespace
import zipfile

import pytest

from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes import records as outcome_records
from ozagia.core.outcomes import state as outcome_state
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
)
from ozagia.eval import resumption
from ozagia.harness import native


@pytest.fixture(autouse=True)
def _native_endpoint_for_v4_binding(monkeypatch):
    monkeypatch.setenv("OZAGIA_NATIVE_BASE_URL", "http://127.0.0.1:18020/v1")


class _TextDriver:
    last_allow_proxies = None
    preflight_local_only = None
    last_temperature = None

    def describe(self):
        return {"model": "qwen3.8-27b",
                "base_url": "http://127.0.0.1:18020/v1"}

    def preflight(self, *, local_only=False):
        _TextDriver.preflight_local_only = local_only
        return None

    def run_text(self, prompt, *, timeout_s, log_dir, temperature,
                 max_tokens,
                 allow_proxies=True):
        _TextDriver.last_allow_proxies = allow_proxies
        _TextDriver.last_temperature = temperature
        Path(log_dir).mkdir(parents=True, exist_ok=False)
        return {
            "exit_code": 0, "stopped": "done", "transcript": "continuation bytes\n",
            "tokens_in": 12, "tokens_out": 4, "model_wall_s": 0.25,
            "cost_usd": None, "artifact_sha256": {"transcript.jsonl": "a" * 64},
        }


class _TTY:
    def __init__(self, line: str):
        self.line = line
        self.output = ""

    def isatty(self):
        return True

    def readline(self):
        return self.line

    def write(self, text):
        self.output += text

    def flush(self):
        return None


def _setup_intent(store, intent_id, requested, prompt_file, work_id, *, details=None):
    prompt = prompt_file.read_bytes()
    digest = hashlib.sha256(prompt).hexdigest()
    if details and details.get("role"):
        details = {**details, "frozen_prompt_sha256": digest}
    submitted = store.submit_intent(
        requested, intent_id=intent_id, context_refs=[prompt_file.as_posix()],
        actor="test", idempotency_key=f"{intent_id}-submit")
    store.add_work(intent_id, requested, work_id=work_id,
                   context_refs=[prompt_file.as_posix()], details=details,
                   actor="test",
                   idempotency_key=f"{work_id}-add")
    return submitted["revision_hash"], digest


def _copy_v4_static_assets(root: Path, *, protocol_version: int = 4) -> None:
    package_relative = Path(f"docs/results/intent_to_outcomes_stage3_v{protocol_version}")
    package_target = root / package_relative
    package_target.parent.mkdir(parents=True, exist_ok=True)
    source = (resumption.V4_PACKAGE_DIR if protocol_version == 4
              else Path(__file__).resolve().parents[1] / package_relative)
    shutil.copytree(source, package_target)
    procedure_source = root.parent.parent / "docs/results/intent_to_outcomes_resume_expertise_v3.txt"
    if not procedure_source.is_file():
        procedure_source = Path(__file__).resolve().parents[1] / "docs/results/intent_to_outcomes_resume_expertise_v3.txt"
    procedure_target = root / "docs/results/intent_to_outcomes_resume_expertise_v3.txt"
    procedure_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(procedure_source, procedure_target)


def test_return_to_work_card_is_arm_neutral_and_bounded():
    baseline_card = resumption._return_to_work_card("pair-B")
    expertise_card = resumption._return_to_work_card("pair-B")
    assert baseline_card == expertise_card
    assert "source_case=pair-B" in baseline_card
    assert "phase1_review=passed" in baseline_card
    assert "worker_access=tools and canonical journal are unavailable" in baseline_card
    assert "Do not claim to inspect or update any other journal state." in baseline_card
    assert "intent_id=" not in baseline_card
    assert "or-" not in baseline_card
    assert "sha256=" not in baseline_card


def test_v3_protocol_spec_and_return_cards_keep_the_frozen_digests():
    spec = resumption.protocol_spec(3)
    assert spec is resumption.V3_PROTOCOL_SPEC
    assert set(resumption.PROTOCOL_SPECS) == {3}
    assert spec.version == 3
    assert spec.preregistration_sha256 == resumption.RESUMPTION_PREREGISTRATION_SHA256
    assert spec.expertise_version == 3
    assert spec.expertise_sha256 == resumption.RESUMPTION_EXPERTISE_SHA256
    assert spec.expertise_review_sha256 == resumption.RESUMPTION_EXPERTISE_REVIEW_SHA256
    assert spec.cases is resumption.STUDY_CASES
    assert hashlib.sha256(resumption._return_to_work_card("pair-A").encode()).hexdigest() == (
        "88efdcaf6a9247b6418ab43296593795f7bba4522ae12e00411d4e00315e1ed7")
    assert hashlib.sha256(resumption._return_to_work_card("pair-B").encode()).hexdigest() == (
        "605c0a8883a7813fcc8a44b15d413780b649ac358da23266a506dd566a93c846")


def test_unconfigured_v4_protocol_fails_closed_before_io_or_dispatch(
        tmp_path, monkeypatch):
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    with pytest.raises(ValueError, match="protocol v4 is not configured"):
        resumption.run_source(
            root=tmp_path / "not-created", intent_id="missing",
            work_id="missing", prompt_file=tmp_path / "missing-prompt",
            expected_sha256="0" * 64, log_dir=tmp_path / "source-log",
            protocol_version=4, live=True)
    with pytest.raises(ValueError, match="protocol v4 is not configured"):
        resumption.run_arm(
            root=tmp_path / "not-created", intent_id="missing",
            work_id="missing", source_intent_id="missing-source",
            acceptance_ref="missing-review", prompt_file=tmp_path / "missing-prompt",
            expected_sha256="0" * 64, condition="baseline",
            log_dir=tmp_path / "arm-log", protocol_version=4, live=True)
    assert not (tmp_path / "not-created").exists()
    assert not (tmp_path / "source-log").exists()
    assert not (tmp_path / "arm-log").exists()


def test_v4_reviewed_package_raw_assembly_and_canonical_revision_digest():
    package = resumption.validate_v4_package()
    assert package["manifest_sha256"] == resumption.V4_PACKAGE_MANIFEST_SHA256
    assert package["artifact_count"] == 29
    continuation = b"partial answer\n\n"
    built = resumption.build_v4_phase2_user_messages(
        package, "CASE_A", continuation)
    expected = (built["return_card"] + b"\n" + built["phase2_prompt"]
                + b"\n" + continuation)
    assert built["baseline_user_message"] == expected
    assert built["expertise_user_message"].startswith(expected + b"\n")
    assert resumption.canonical_source_revision_sha256("a" * 64) == "a" * 64
    draws = resumption.v4_randomization_draws("0" * 64)
    assert sorted(draws["case_order"]) == ["CASE_A", "CASE_B"]
    assert draws["condition_order_by_case"]["CASE_A"] != draws[
        "condition_order_by_case"]["CASE_B"]
    with pytest.raises(ValueError, match="revision digest"):
        resumption.canonical_source_revision_sha256("not-a-digest")


def test_v4_execution_package_never_opens_phase2_scoring_material(monkeypatch):
    original = Path.read_bytes
    forbidden = {"case-a-phase2-rubric.json", "case-b-phase2-rubric.json",
                 "derivations.md"}
    observed = []

    def guarded_read(path):
        if path.name in forbidden:
            observed.append(path.name)
            raise AssertionError(f"scoring material opened early: {path.name}")
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read)
    package = resumption.validate_v4_execution_package()
    assert package["manifest_sha256"] == resumption.V4_PACKAGE_MANIFEST_SHA256
    assert observed == []


def test_v4_request_envelope_fails_closed_on_non_loopback():
    package = resumption.validate_v4_package()
    with pytest.raises(ValueError, match="loopback"):
        resumption.build_v4_request_envelope(
            package, endpoint="https://example.org/v1/chat/completions",
            user_message=b"prompt")


def test_v4_phase1_review_requires_exact_bindings_and_complete_criteria():
    package = resumption.validate_v4_package()
    case = "CASE_A"
    rubric_path = package["package_dir"] / "case-a-phase1-rubric.json"
    prompt_path = package["package_dir"] / "case-a-phase1-prompt.txt"
    rubric_bytes = rubric_path.read_bytes()
    output = b"phase one response\n"
    report = b"Independent review report.\n"
    rubric = json.loads(rubric_bytes)
    review = {
        "schema_version": "1.0", "case_token": case,
        "prompt_sha256": hashlib.sha256(prompt_path.read_bytes()).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "output_sha256": hashlib.sha256(output).hexdigest(),
        "source_revision_id_sha256": "a" * 64,
        "reviewer": "reviewer-1", "reviewer_type": "independent_human",
        "verdict": "passed",
        "criteria": [{"criterion_id": item["criterion_id"], "verdict": "pass",
                       "evidence": "Observed in answer."}
                      for item in rubric["criteria"]],
        "report_sha256": hashlib.sha256(report).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    result = resumption.validate_v4_phase1_review(
        package, case_token=case, output_bytes=output,
        source_revision_hash="a" * 64, review=review, report_bytes=report)
    assert result["accepted"] is True
    review["criteria"].pop()
    with pytest.raises(ValueError, match="every criterion exactly once"):
        resumption.validate_v4_phase1_review(
            package, case_token=case, output_bytes=output,
            source_revision_hash="a" * 64, review=review, report_bytes=report)


def test_v4_runtime_binding_freezes_exact_inputs_and_envelopes():
    package = resumption.validate_v4_package()
    continuation = b"accepted raw output\n\n"
    draws = resumption.v4_randomization_draws("2" * 64)
    planned = []
    for case in resumption.V4_CASE_TOKENS:
        for phase, condition in (("phase1", "source"),
                                 ("phase2", "baseline"),
                                 ("phase2", "expertise")):
            planned.append({
                "case_token": case, "phase": phase, "condition": condition,
                "intent_id": f"intent-{case}-{phase}-{condition}",
                "work_id": f"work-{case}-{phase}-{condition}",
                "revision_hash": "b" * 64,
                "prompt_sha256": package["case_prompts"][case][
                    f"{phase}_prompt_sha256"],
            })
    settings_digest = hashlib.sha256(json.dumps(
        package["settings"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()
    registration = {
        "schema_version": "1.0", "protocol_version": 4,
        "study_id": "study-v4-test",
        "registration_intent_id": "study-owner",
        "registration_intent_revision_hash": "b" * 64,
        "static_manifest_sha256": package["manifest_sha256"],
        "worker_settings_sha256": settings_digest,
        "treatment_procedure_sha256": package["procedure_sha256"],
        "seed_hex": "2" * 64, "case_order": draws["case_order"],
        "condition_order_by_case": draws["condition_order_by_case"],
        "neutral_label_by_case": draws["neutral_label_by_case"],
        "endpoint": "http://127.0.0.1:18020/v1/chat/completions",
        "model_id": package["settings"]["model_id"], "planned_works": planned,
        "registration_created_utc": "2026-12-04T00:00:00Z",
        "call_ceiling": package["settings"]["call_ceiling"],
    }
    prompt1 = (Path(package["package_dir"])
               / "case-b-phase1-prompt.txt").read_bytes()
    rubric1 = (Path(package["package_dir"])
               / "case-b-phase1-rubric.json").read_bytes()
    rubric_data = json.loads(rubric1)
    report_bytes = b"Independent reviewer checked every Phase 1 criterion.\n"
    review_data = {
        "schema_version": "1.0", "case_token": "CASE_B",
        "prompt_sha256": hashlib.sha256(prompt1).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric1).hexdigest(),
        "output_sha256": hashlib.sha256(continuation).hexdigest(),
        "source_revision_id_sha256": "b" * 64,
        "reviewer": "independent reviewer",
        "reviewer_type": "independent_human", "verdict": "passed",
        "criteria": [{"criterion_id": row["criterion_id"], "verdict": "pass",
                       "evidence": "Concrete finding."}
                      for row in rubric_data["criteria"]],
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    review_bytes = json.dumps(review_data, sort_keys=True,
                              separators=(",", ":")).encode()
    binding = resumption.build_v4_runtime_binding(
        package, case_token="CASE_B", registration=registration,
        source_revision="current",
        source_revision_hash="b" * 64, phase1_output=continuation,
        phase1_review_record=review_bytes, continuation=continuation,
        endpoint="http://127.0.0.1:18020/v1/chat/completions",
        arm_order=registration["condition_order_by_case"]["CASE_B"],
        binding_recorded_utc="2026-12-04T00:00:00Z")
    assert binding["source_revision_id_sha256"] == "b" * 64
    assert binding["accepted_continuation_raw_sha256"] == hashlib.sha256(
        continuation).hexdigest()
    assert binding["before_any_phase2_dispatch"] is True
    assert binding["expertise_canonical_request_envelope_sha256"] != binding[
        "baseline_canonical_request_envelope_sha256"]
    from ozagia.core.outcomes.study_protocol_v4 import validate_runtime_binding
    assert validate_runtime_binding(
        registration, binding, Path(package["package_dir"]), continuation,
        review_bytes, report_bytes)
    remote_binding = {**binding, "endpoint": "https://example.invalid/api"}
    with pytest.raises(ValueError, match="endpoint differs"):
        validate_runtime_binding(
            registration, remote_binding, Path(package["package_dir"]),
            continuation, review_bytes, report_bytes)
    with pytest.raises(ValueError, match="equal raw Phase 1"):
        resumption.build_v4_runtime_binding(
            package, case_token="CASE_B", registration=registration,
            source_revision="current",
            source_revision_hash="b" * 64, phase1_output=continuation,
            phase1_review_record=b"review", continuation=b"changed",
            endpoint="http://127.0.0.1:18020/v1/chat/completions",
            arm_order=registration["condition_order_by_case"]["CASE_B"],
            binding_recorded_utc="2026-12-04T00:00:00Z")


def test_v4_expertise_task_fit_requires_exact_current_review_and_activation():
    from ozagia.core.outcomes.study_protocol_v4 import (
        V4_PROCEDURE_SHA256, validate_expertise_task_fit)

    revision = "b" * 64
    intent_id = "expert-arm"
    definition_ref = "or-definition"
    activation_ref = "or-activation"
    report_sha = "c" * 64
    refs = [definition_ref, f"study/sha256/{V4_PROCEDURE_SHA256}",
            f"study/sha256/{report_sha}"]
    detail = {
        "study_id": "study-v4", "case_token": "CASE_A", "verdict": "pass",
        "reviewer_type": "independent_agent", "reviewer": "fresh reviewer",
        "expertise_id": "resume-canonical-state", "version": 3,
        "scope_ref": intent_id, "expertise_content_sha256": V4_PROCEDURE_SHA256,
        "review_report_sha256": report_sha,
        "phase2_prompt_sha256": {"CASE_A": "a" * 64, "CASE_B": "d" * 64},
    }
    definition = SimpleNamespace(
        record_id=definition_ref,
        payload={"content_sha256": V4_PROCEDURE_SHA256,
                 "scope_ref": intent_id, "revision_hash": revision})
    activation = SimpleNamespace(
        record_id=activation_ref, seq=12,
        payload={"action": "activate", "revision_hash": revision,
                 "definition_ref": definition_ref})
    review = SimpleNamespace(
        intent_id=intent_id, seq=10,
        payload={"source": "study_v4_expertise_task_fit_review",
                 "revision_hash": revision, "detail": json.dumps(detail),
                 "artifact_digest": report_sha, "refs": refs})
    state = SimpleNamespace(
        expertise_definitions={(intent_id, "resume-canonical-state", 3): definition},
        expertise_activation_latest={(intent_id, "resume-canonical-state", 3): activation},
        evidence={"review": review})
    registration = {"study_id": "study-v4", "planned_works": [
        {"case_token": case, "phase": "phase2", "condition": condition,
         "prompt_sha256": digest}
        for case, condition, digest in (
            ("CASE_A", "baseline", "a" * 64),
            ("CASE_A", "expertise", "a" * 64),
            ("CASE_B", "baseline", "d" * 64),
            ("CASE_B", "expertise", "d" * 64))]}
    pin = {"expertise_id": "resume-canonical-state", "version": 3,
           "content_sha256": V4_PROCEDURE_SHA256,
           "definition_ref": definition_ref, "activation_ref": activation_ref}
    assert validate_expertise_task_fit(
        state, intent_id=intent_id, revision_hash=revision,
        registration=registration, case_token="CASE_A", pins=[pin])["review"] is review
    activation.seq = 9
    with pytest.raises(ValueError, match="activated after"):
        validate_expertise_task_fit(
            state, intent_id=intent_id, revision_hash=revision,
            registration=registration, case_token="CASE_A", pins=[pin])


@pytest.mark.parametrize("acceptance, dispositions", [
    ("rejected", ["skipped_no_attempt", "skipped_no_attempt"]),
    ("terminal_failed", ["skipped_no_attempt", "skipped_no_attempt"]),
    ("accepted", ["terminal_failed", "skipped_no_attempt"]),
    ("accepted", ["terminal_succeeded", "terminal_succeeded"]),
    ("accepted", ["terminal_succeeded", "terminal_failed"]),
])
def test_v4_controller_outcome_sequence_semantics(acceptance, dispositions):
    order = ["expertise", "baseline"]
    rows = []
    for ix, (condition, disposition) in enumerate(zip(order, dispositions, strict=True)):
        rows.append({
            "condition": condition, "disposition": disposition,
            "work_id": f"work-{ix}", "evidence_refs": [f"evidence-{ix}"],
            "answer_sha256": ("c" * 64 if disposition == "terminal_succeeded"
                              else None),
            "reason": ("" if disposition == "terminal_succeeded"
                       else "phase1_not_accepted" if acceptance == "rejected"
                       else "phase1_terminal_failed" if acceptance == "terminal_failed"
                       else "predecessor_terminal_failed" if disposition == "skipped_no_attempt"
                       else "transport failure"),
        })
    outcomes = {"schema_version": "1.0", "case_token": "CASE_A",
                "phase1_status": acceptance,
                "phase1_failure_attempt_id": "phase1-failure" if acceptance == "terminal_failed" else None,
                "phase1_failure_evidence_ref": "failure-evidence" if acceptance == "terminal_failed" else None,
                "arm_outcomes": rows,
                "recorded_before_scoring": True}
    assert resumption.validate_v4_controller_outcomes(
        outcomes, expected_case_token="CASE_A",
        expected_arm_order=order) == outcomes
    if acceptance == "rejected":
        rows[1]["reason"] = "predecessor_terminal_failed"
        with pytest.raises(ValueError, match="reason does not match"):
            resumption.validate_v4_controller_outcomes(
                outcomes, expected_case_token="CASE_A",
                expected_arm_order=order)


@pytest.mark.parametrize("phase1_outcome,skip_reason,corrupt_cause", [
    ("succeeded", "phase1_not_accepted", False),
    ("failed", "phase1_terminal_failed", False),
    ("failed", "phase1_terminal_failed", True),
])
def test_atomic_study_skip_requires_exact_phase1_cause(
        tmp_path, phase1_outcome, skip_reason, corrupt_cause):
    state_root = tmp_path / "state"
    state_root.mkdir()
    _copy_v4_static_assets(state_root)
    store = OutcomeStore(state_root, actor="test")
    package = resumption.validate_v4_execution_package()
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("frozen", encoding="utf-8")
    submitted = store.submit_intent(
        "Run a frozen study", intent_id="study-skip", actor="test",
        idempotency_key="study-skip-submit")
    planned = []
    for case, phase, condition in (
            ("CASE_A", "phase1", "source"),
            ("CASE_A", "phase2", "baseline"),
            ("CASE_A", "phase2", "expertise"),
            ("CASE_B", "phase1", "source"),
            ("CASE_B", "phase2", "baseline"),
            ("CASE_B", "phase2", "expertise")):
        work_id = f"work-{case}-{phase}-{condition}"
        prompt_sha = package["case_prompts"][case][f"{phase}_prompt_sha256"]
        store.add_work(
            "study-skip", "Run study arm", work_id=work_id,
            details={"study_id": "study-v4", "case_token": case,
                     "phase": phase, "condition": condition,
                     "study_protocol_version": 4,
                         "frozen_prompt_sha256": prompt_sha}, actor="test",
            idempotency_key=f"add-{work_id}")
        planned.append({"intent_id": "study-skip", "work_id": work_id,
                        "revision_hash": submitted["revision_hash"],
                        "case_token": case, "phase": phase,
                            "condition": condition, "prompt_sha256": prompt_sha})
    revision = submitted["revision_hash"]
    draws = resumption.v4_randomization_draws("1" * 64)
    settings_digest = hashlib.sha256(json.dumps(
        package["settings"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()
    registration_data = {
        "schema_version": "1.0",
        "protocol_version": 4,
        "study_id": "study-v4", "registration_intent_id": "study-skip",
        "registration_intent_revision_hash": revision,
        "static_manifest_sha256": package["manifest_sha256"],
        "worker_settings_sha256": settings_digest,
        "treatment_procedure_sha256": package["procedure_sha256"],
        "seed_hex": "1" * 64,
        "planned_works": planned,
        "case_order": draws["case_order"],
        "condition_order_by_case": draws["condition_order_by_case"],
        "neutral_label_by_case": draws["neutral_label_by_case"],
        "endpoint": "http://127.0.0.1:18020/v1/chat/completions",
        "model_id": "qwen3.8-27b",
        "registration_created_utc": "2026-12-04T00:00:00Z",
        "call_ceiling": package["settings"]["call_ceiling"],
    }
    registration = store.commit_study_registration(
        registration_data, approval_reference="test-fixture",
        idempotency_key="registration-evidence")
    phase1_row = next(row for row in planned
                      if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    started = store.start_attempt(
        "study-skip", phase1_row["work_id"],
        study_claim={"registration_evidence_ref": registration["registration_evidence_ref"],
                     "phase": "phase1", "case_token": "CASE_A",
                     "condition": "source", "runtime_binding_evidence_ref": None},
        idempotency_key="phase1-start")
    if phase1_outcome == "succeeded":
        phase1_output = b"source answer"
        digest, ref = resumption._put_artifact(store, phase1_output)
        output_evidence = store.record_evidence(
            "study-skip", source="model_output", evidence_id="phase1-output",
            artifact_digest=digest, refs=[ref],
            detail=json.dumps({"attempt_id": started["attempt_id"]}),
            revision_hash=revision, require_current_revision=True,
            idempotency_key="phase1-output-evidence")
        evidence_ref = output_evidence["evidence_ref"]
    else:
        failure = store.record_evidence(
            "study-skip", source="model_session_failure",
            evidence_id="phase1-failure", detail=json.dumps({
                "attempt_id": ("different-attempt" if corrupt_cause
                               else started["attempt_id"]), "stopped": "error",
                "failure_class": "transport_error"}),
            revision_hash=revision, require_current_revision=True,
            idempotency_key="phase1-failure-evidence")
        evidence_ref = failure["evidence_ref"]
    store.finish_attempt(
        "study-skip", started["attempt_id"], phase1_outcome,
        evidence_refs=[evidence_ref],
        idempotency_key="phase1-finish")
    review_ref = None
    if phase1_outcome == "succeeded":
        package_dir = package["package_dir"]
        prompt_bytes = (package_dir / "case-a-phase1-prompt.txt").read_bytes()
        rubric_bytes = (package_dir / "case-a-phase1-rubric.json").read_bytes()
        rubric = json.loads(rubric_bytes)
        report_bytes = b"Independent rejection: reserved stopping-time criterion omitted.\n"
        review_object = {
            "schema_version": "1.0", "case_token": "CASE_A",
            "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
            "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
            "output_sha256": hashlib.sha256(phase1_output).hexdigest(),
            "source_revision_id_sha256": revision,
            "reviewer": "independent test reviewer",
            "reviewer_type": "independent_human", "verdict": "rejected",
            "criteria": [{"criterion_id": row["criterion_id"],
                           "verdict": "fail" if index == 0 else "pass",
                           "evidence": "Concrete criterion evidence."}
                          for index, row in enumerate(rubric["criteria"])],
            "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
            "phase2_material_seen": False, "phase2_outputs_seen": False,
        }
        review_bytes = json.dumps(review_object, sort_keys=True,
                                  separators=(",", ":")).encode()
        review_digest, review_artifact_ref = resumption._put_artifact(
            store, review_bytes)
        report_digest, report_artifact_ref = resumption._put_artifact(
            store, report_bytes)
        review = store.record_evidence(
            "study-skip", source="study_phase1_review", evidence_id="review",
            artifact_digest=review_digest,
            refs=[review_artifact_ref, report_artifact_ref,
                  output_evidence["evidence_ref"]],
            detail=json.dumps({"study_id": "study-v4", "case_token": "CASE_A",
                               "verdict": "rejected",
                               "phase1_attempt_id": started["attempt_id"],
                               "source_revision_id_sha256": revision,
                               "output_sha256": review_object["output_sha256"],
                               "report_sha256": report_digest,
                               "review_record_sha256": review_digest,
                               "rubric_sha256": review_object["rubric_sha256"],
                               "prompt_sha256": review_object["prompt_sha256"]}), revision_hash=revision,
            require_current_revision=True, idempotency_key="review-evidence")
        review_ref = review["evidence_ref"]
    arm_order = draws["condition_order_by_case"]["CASE_A"]
    rows = [{"intent_id": "study-skip", "work_id": f"work-CASE_A-phase2-{condition}",
             "revision_hash": revision, "case_token": "CASE_A",
             "condition": condition, "reason": skip_reason,
             "gate_evidence_ref": review_ref,
             "predecessor_attempt_id": (started["attempt_id"]
                                        if phase1_outcome == "failed" else None),
             "predecessor_evidence_ref": (evidence_ref
                                          if phase1_outcome == "failed" else None),
             "runtime_binding_evidence_ref": None}
            for condition in arm_order]
    if phase1_outcome == "succeeded":
        forged_review = store.record_evidence(
            "study-skip", source="study_phase1_review",
            evidence_id="forged-review",
            detail=json.dumps({"study_id": "study-v4", "case_token": "CASE_A",
                               "verdict": "rejected",
                               "phase1_attempt_id": started["attempt_id"]}),
            revision_hash=revision, require_current_revision=True,
            idempotency_key="forged-review-evidence")
        forged_rows = [dict(row, gate_evidence_ref=forged_review["evidence_ref"])
                       for row in rows]
        with pytest.raises(OutcomeTransitionError,
                           match="Phase 1 rejection artifacts are invalid"):
            store.skip_study_works(
                forged_rows, study_id="study-v4",
                static_manifest_sha256=package["manifest_sha256"],
                registration_evidence_ref=registration["registration_evidence_ref"],
                registration_intent_id="study-skip",
                idempotency_key="forged-skip")
    if corrupt_cause:
        with pytest.raises(OutcomeTransitionError,
                           match="exact failed attempt and class"):
            store.skip_study_works(
                rows, study_id="study-v4",
                static_manifest_sha256=package["manifest_sha256"],
                registration_evidence_ref=registration["registration_evidence_ref"],
                registration_intent_id="study-skip",
                idempotency_key="corrupt-cause-skip")
        assert all(row["state"] == "queued"
                   for row in store.inspect("study-skip")["work"]
                   if row["work_id"].startswith("work-CASE_A-phase2-"))
        return
    partial = [dict(rows[0])]
    with pytest.raises(OutcomeTransitionError, match="exactly its same-case arm pair"):
        store.skip_study_works(
            partial, study_id="study-v4", static_manifest_sha256=package["manifest_sha256"],
            registration_evidence_ref=registration["registration_evidence_ref"],
            registration_intent_id="study-skip", idempotency_key="partial-skip")
    wrong_revision = [dict(row) for row in rows]
    wrong_revision[1]["revision_hash"] = "f" * 64
    with pytest.raises(OutcomeStaleError):
        store.skip_study_works(
            wrong_revision, study_id="study-v4", static_manifest_sha256=package["manifest_sha256"],
            registration_evidence_ref=registration["registration_evidence_ref"],
            registration_intent_id="study-skip", idempotency_key="stale-skip")
    if phase1_outcome == "failed":
        with pytest.raises(OutcomeTransitionError, match="cannot be retried"):
            store.retry_work("study-skip", phase1_row["work_id"],
                             idempotency_key="forbidden-retry")
    result = store.skip_study_works(
        rows, study_id="study-v4", static_manifest_sha256=package["manifest_sha256"],
        registration_evidence_ref=registration["registration_evidence_ref"],
        registration_intent_id="study-skip",
        idempotency_key="skip-both")
    duplicate = store.skip_study_works(
        rows, study_id="study-v4", static_manifest_sha256=package["manifest_sha256"],
        registration_evidence_ref=registration["registration_evidence_ref"],
        registration_intent_id="study-skip", idempotency_key="skip-both")
    assert duplicate["duplicate"] is True
    assert result["skipped_work_ids"] == [f"work-CASE_A-phase2-{condition}"
                                          for condition in arm_order]
    states = {row["work_id"]: row["state"]
              for row in store.inspect("study-skip")["work"]}
    assert all(states[f"work-CASE_A-phase2-{condition}"] == "skipped"
               for condition in arm_order)
    with pytest.raises(OutcomeTransitionError, match="atomic start claim"):
        store.queue_attempt("study-skip", f"work-CASE_A-phase2-{arm_order[0]}",
                            expected_revision_hash=revision,
                            idempotency_key="must-not-claim")


def test_v4_registration_commits_only_after_all_six_current_works_exist(tmp_path):
    package = resumption.validate_v4_package()
    state_root = tmp_path / "registration-state"
    state_root.mkdir()
    _copy_v4_static_assets(state_root)
    store = OutcomeStore(state_root, actor="test")
    submitted = store.submit_intent(
        "Coordinate the v4 study", intent_id="v4-coordinator", actor="test",
        idempotency_key="v4-coordinator-submit")
    revision = submitted["revision_hash"]
    planned = []
    for case in ("CASE_A", "CASE_B"):
        for phase, condition in (("phase1", "source"),
                                 ("phase2", "baseline"),
                                 ("phase2", "expertise")):
            prompt_key = f"{phase}_prompt_sha256"
            work_id = f"{case.lower()}-{phase}-{condition}"
            prompt_sha = package["case_prompts"][case][prompt_key]
            store.add_work(
                "v4-coordinator", "Study work", work_id=work_id,
                details={"study_id": "v4-test", "case_token": case,
                         "phase": phase, "condition": condition,
                         "study_protocol_version": 4,
                         "frozen_prompt_sha256": prompt_sha},
                actor="test", idempotency_key=f"add-{work_id}")
            planned.append({"case_token": case, "phase": phase,
                            "condition": condition, "intent_id": "v4-coordinator",
                            "work_id": work_id, "revision_hash": revision,
                            "prompt_sha256": prompt_sha})
    settings_digest = hashlib.sha256(json.dumps(
        package["settings"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()
    draws = resumption.v4_randomization_draws("1" * 64)
    registration = {
        "schema_version": "1.0", "protocol_version": 4,
        "study_id": "v4-test",
        "registration_intent_id": "v4-coordinator",
        "registration_intent_revision_hash": revision,
        "static_manifest_sha256": package["manifest_sha256"],
        "worker_settings_sha256": settings_digest,
        "treatment_procedure_sha256": package["procedure_sha256"],
        "seed_hex": "1" * 64, "case_order": draws["case_order"],
        "condition_order_by_case": draws["condition_order_by_case"],
        "neutral_label_by_case": draws["neutral_label_by_case"],
        "endpoint": "http://127.0.0.1:18020/v1/chat/completions",
        "model_id": package["settings"]["model_id"], "planned_works": planned,
        "registration_created_utc": "2026-12-04T00:00:00Z",
        "call_ceiling": package["settings"]["call_ceiling"],
    }
    assert resumption.validate_v4_registration(registration, package=package)
    invalid = json.loads(json.dumps(registration))
    invalid["worker_settings_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="runtime settings"):
        store.commit_study_registration(invalid, approval_reference="test-fixture",
                                        idempotency_key="bad-settings")
    invalid = json.loads(json.dumps(registration))
    invalid["planned_works"][0]["prompt_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="role, or digest"):
        store.commit_study_registration(invalid, approval_reference="test-fixture",
                                        idempotency_key="bad-prompt")
    fake_digest = "0" * 64
    fake = store.record_evidence(
        "v4-coordinator", source="study_registration_committed",
        evidence_id="forged-registration", artifact_digest=fake_digest,
        refs=[f"study/sha256/{fake_digest}"],
        detail=json.dumps({"study_id": "v4-test",
                           "static_manifest_sha256": package["manifest_sha256"],
                           "registration_artifact_sha256": fake_digest,
                           "status": "committed"}),
        revision_hash=revision, require_current_revision=True,
        idempotency_key="forged-registration-evidence")
    source_row = next(row for row in planned
                      if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    with pytest.raises(OutcomeTransitionError, match="dedicated commit event"):
        store.start_attempt(
            "v4-coordinator", source_row["work_id"],
            study_claim={"registration_evidence_ref": fake["evidence_ref"],
                         "phase": "phase1", "case_token": "CASE_A",
                         "condition": "source",
                         "runtime_binding_evidence_ref": None},
            idempotency_key="forged-registration-claim")
    committed = store.commit_study_registration(
        registration, approval_reference="test-fixture",
        idempotency_key="commit-v4-test")
    assert committed["registration_evidence_ref"]
    evidence = store.materialize().evidence[committed["registration_evidence_ref"]]
    detail = json.loads(evidence.payload["detail"])
    assert detail["study_id"] == "v4-test"
    assert len(detail["planned_works"]) == 6
    alternate = json.loads(json.dumps(registration))
    alternate_seed = "3" * 64
    alternate_draws = resumption.v4_randomization_draws(alternate_seed)
    alternate.update({"seed_hex": alternate_seed,
                      "case_order": alternate_draws["case_order"],
                      "condition_order_by_case": alternate_draws["condition_order_by_case"],
                      "neutral_label_by_case": alternate_draws["neutral_label_by_case"]})
    with pytest.raises(OutcomeConflictError, match="already exists"):
        store.commit_study_registration(
            alternate, approval_reference="test-fixture",
            idempotency_key="alternate-registration")
    with pytest.raises(OutcomeTransitionError, match="atomic study claim"):
        store.start_attempt(
            "v4-coordinator", planned[0]["work_id"],
            revision_hash=revision, idempotency_key="unclaimed-study-start")


def _prepare_separate_v4_registration(root: Path, *, seed_hex: str, protocol_version: int = 4):
    package = resumption.validate_v4_package(protocol_version=protocol_version)
    root.mkdir()
    _copy_v4_static_assets(root, protocol_version=protocol_version)
    store = OutcomeStore(root, actor="test")
    owner = "study-owner"
    owner_revision = store.submit_intent(
        "Coordinate matched v4 study", intent_id=owner, actor="test",
        idempotency_key="owner-submit")["revision_hash"]
    planned = []
    for case in ("CASE_A", "CASE_B"):
        for phase, condition in (("phase1", "source"),
                                 ("phase2", "baseline"),
                                 ("phase2", "expertise")):
            intent_id = f"intent-{case}-{phase}-{condition}"
            revision = store.submit_intent(
                f"Study {case} {phase} {condition}", intent_id=intent_id,
                actor="test", idempotency_key=f"submit-{intent_id}")["revision_hash"]
            prompt_sha = package["case_prompts"][case][f"{phase}_prompt_sha256"]
            work_id = f"work-{case}-{phase}-{condition}"
            store.add_work(
                intent_id, "Frozen v4 study work", work_id=work_id,
                details={"study_id": "e2e-study", "study_protocol_version": protocol_version,
                         "case_token": case, "phase": phase,
                         "condition": condition,
                         "frozen_prompt_sha256": prompt_sha},
                actor="test", idempotency_key=f"add-{work_id}")
            planned.append({"case_token": case, "phase": phase,
                            "condition": condition, "intent_id": intent_id,
                            "work_id": work_id, "revision_hash": revision,
                            "prompt_sha256": prompt_sha})
    if protocol_version == 5:
        from ozagia.core.outcomes.store import stage3_v5_exact_review_hashes
        from ozagia.core.outcomes.study_protocol_v4 import (
            STAGE3_V5_EXACT_REVIEW_FILES,
            STAGE3_V5_EXACT_REVIEW_REQUEST,
        )

        _require_review_inventory(STAGE3_V5_EXACT_REVIEW_FILES)

        registration = resumption.prepare_v4_registration(
            root=root, study_id="e2e-study", registration_intent_id=owner,
            seed_hex=seed_hex,
            endpoint="http://127.0.0.1:18020/v1/chat/completions",
            work_roles=[{k: v for k, v in row.items()
                         if k not in {"revision_hash", "prompt_sha256"}} for row in planned],
            protocol_version=protocol_version)
        reviewed_hashes = stage3_v5_exact_review_hashes()
        review = {
            "schema": "ozagia.stage3_v5_exact_hash_review.v1",
            "reviewer": "synthetic independent test reviewer",
            "reviewer_type": "independent_agent", "verdict": "pass",
            "review_request_sha256": reviewed_hashes[
            STAGE3_V5_EXACT_REVIEW_REQUEST],
            "reviewed_hashes": reviewed_hashes, "findings": [],
        }
        review_evidence = store.record_evidence(
            owner, source="stage3_v5_exact_hash_review",
            method="independent_exact_hash_review", coverage="exact_hashes",
            detail=json.dumps(review, sort_keys=True, separators=(",", ":")),
            revision_hash=owner_revision, require_current_revision=True,
            actor=review["reviewer"], idempotency_key="fixture-v5-exact-review")
        committed = resumption.commit_v4_registration(
            root=root, registration=registration, approval_reference="test-fixture",
            protocol_version=protocol_version,
            review_evidence_ref=review_evidence["evidence_ref"])
        return package, store, registration, committed
    draws = resumption.v4_randomization_draws(seed_hex)
    settings_digest = hashlib.sha256(json.dumps(
        package["settings"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()).hexdigest()
    registration = {
        "schema_version": "1.0", "protocol_version": 4,
        "study_id": "e2e-study", "registration_intent_id": owner,
        "registration_intent_revision_hash": owner_revision,
        "static_manifest_sha256": package["manifest_sha256"],
        "worker_settings_sha256": settings_digest,
        "treatment_procedure_sha256": package["procedure_sha256"],
        "seed_hex": seed_hex, "case_order": draws["case_order"],
        "condition_order_by_case": draws["condition_order_by_case"],
        "neutral_label_by_case": draws["neutral_label_by_case"],
        "endpoint": "http://127.0.0.1:18020/v1/chat/completions",
        "model_id": package["settings"]["model_id"], "planned_works": planned,
        "registration_created_utc": "2026-12-04T00:00:00Z",
        "call_ceiling": package["settings"]["call_ceiling"],
    }
    committed = store.commit_study_registration(
        registration, approval_reference="test-fixture",
        idempotency_key="e2e-registration")
    return package, store, registration, committed


def _accept_v4_case_a_phase1(root: Path, store: OutcomeStore,
                             package: dict, registration: dict,
                             registration_ref: str):
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    attempt = store.start_attempt(
        source["intent_id"], source["work_id"],
        study_claim={"registration_evidence_ref": registration_ref,
                     "phase": "phase1", "case_token": "CASE_A",
                     "condition": "source", "runtime_binding_evidence_ref": None},
        idempotency_key="e2e-phase1-start")
    output_bytes = b"A frozen Phase 1 output that passes the independent rubric.\n"
    digest, artifact_ref = resumption._put_artifact(store, output_bytes)
    output = store.record_evidence(
        source["intent_id"], source="model_output", evidence_id="e2e-phase1-output",
        artifact_digest=digest, refs=[artifact_ref],
        detail=json.dumps({"attempt_id": attempt["attempt_id"]}),
        revision_hash=source["revision_hash"], require_current_revision=True,
        idempotency_key="e2e-phase1-output")
    store.finish_attempt(source["intent_id"], attempt["attempt_id"], "succeeded",
                         evidence_refs=[output["evidence_ref"]],
                         idempotency_key="e2e-phase1-finish")
    prompt_bytes = (package["package_dir"] / "case-a-phase1-prompt.txt").read_bytes()
    rubric_bytes = (package["package_dir"] / "case-a-phase1-rubric.json").read_bytes()
    rubric = json.loads(rubric_bytes)
    report_bytes = b"Independent reviewer verified every required criterion.\n"
    review = {
        "schema_version": "1.0", "case_token": "CASE_A",
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "output_sha256": digest,
        "source_revision_id_sha256": source["revision_hash"],
        "reviewer": "independent test reviewer",
        "reviewer_type": "independent_human", "verdict": "passed",
        "criteria": [{"criterion_id": row["criterion_id"], "verdict": "pass",
                       "evidence": "Checked against the supplied task."}
                      for row in rubric["criteria"]],
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    review_file = root / "review.json"
    report_file = root / "review.txt"
    review_file.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
    report_file.write_bytes(report_bytes)
    reviewed = resumption.record_v4_phase1_review(
        root=root, registration_evidence_ref=registration_ref,
        case_token="CASE_A", phase1_attempt_id=attempt["attempt_id"],
        output_evidence_ref=output["evidence_ref"], review_file=review_file,
        report_file=report_file, actor="independent test reviewer",
        idempotency_key="e2e-review")
    binding = resumption.commit_v4_runtime_binding(
        root=root, registration_evidence_ref=registration_ref,
        phase1_attempt_id=attempt["attempt_id"],
        output_evidence_ref=output["evidence_ref"],
        review_evidence_ref=reviewed["evidence_ref"], case_token="CASE_A",
        idempotency_key="e2e-binding")
    return source, attempt, output, reviewed, binding


def _activate_v4_case_a_expertise(store: OutcomeStore, registration: dict, *,
                                  case_token: str = "CASE_A",
                                  review_version: int | None = None):
    from ozagia.core.outcomes.expertise import activate_expertise, define_expertise

    row = next(item for item in registration["planned_works"]
               if item["case_token"] == case_token
               and item["phase"] == "phase2" and item["condition"] == "expertise")
    intent_id = row["intent_id"]
    for version in (1, 2):
        define_expertise(
            store, intent_id, "resume-canonical-state", version,
            f"historical v{version}", scope_ref=intent_id,
            provenance_refs=["test:historical"])
    procedure_path = Path("docs/results/intent_to_outcomes_resume_expertise_v3.txt")
    procedure = procedure_path.read_text(encoding="utf-8")
    define_expertise(
        store, intent_id, "resume-canonical-state", 3, procedure,
        scope_ref=intent_id, provenance_refs=[procedure_path.as_posix()],
        applicability={"requires_expertise": []})
    state = store.materialize()
    definition_record = state.expertise_definitions[(
        intent_id, "resume-canonical-state", 3)]
    report = {
        "verdict": "pass", "reviewer": "independent v4 task-fit reviewer",
        "reviewer_type": "independent_agent",
        "expertise_id": "resume-canonical-state", "version": 3,
        "scope_ref": intent_id, "expertise_content_sha256": hashlib.sha256(
            procedure.encode()).hexdigest(),
        "phase2_prompt_sha256": {
            case: next(item["prompt_sha256"] for item in registration["planned_works"]
                       if item["case_token"] == case
                       and item["phase"] == "phase2"
                       and item["condition"] == "baseline")
            for case in ("CASE_A", "CASE_B")},
        "criteria": [{"criterion_id": "resume_from_card_and_continuation",
                       "verdict": "pass",
                       "evidence": "Reviewed both exact frozen Phase 2 prompts."}],
    }
    review_version = review_version or registration["protocol_version"]
    protocol_pins = ({"protocol_version": 5,
                      "static_manifest_sha256": registration["static_manifest_sha256"]}
                     if review_version == 5 else {})
    report.update(protocol_pins)
    report_bytes = json.dumps(report, sort_keys=True,
                              separators=(",", ":")).encode()
    report_digest, report_ref = resumption._put_artifact(store, report_bytes)
    procedure_digest, procedure_ref = resumption._put_artifact(
        store, procedure.encode())
    assert procedure_digest == report["expertise_content_sha256"]
    store.record_evidence(
        intent_id, source=f"study_v{review_version}_expertise_task_fit_review",
        evidence_id="e2e-v4-task-fit-review", artifact_digest=report_digest,
        method="independent_v4_task_fit_review", coverage="expertise_task_fit",
        freshness="current",
        refs=[definition_record.record_id, procedure_ref, report_ref],
        detail=json.dumps({
            "study_id": registration["study_id"], "case_token": case_token,
            "verdict": "pass", "reviewer_type": report["reviewer_type"],
            "reviewer": report["reviewer"],
            "expertise_id": report["expertise_id"], "version": 3,
            "scope_ref": intent_id,
            "expertise_content_sha256": report["expertise_content_sha256"],
            "review_report_sha256": report_digest,
            "phase2_prompt_sha256": report["phase2_prompt_sha256"], **protocol_pins},
            sort_keys=True),
        revision_hash=state.intent(intent_id).revision_hash,
        require_current_revision=True, idempotency_key=f"e2e-task-fit-{case_token}")
    activated = activate_expertise(
        store, intent_id, "resume-canonical-state", 3,
        scope_ref=intent_id, actor="v4-e2e-activator")
    assert activated["record"]["record_id"]


def test_v4_expertise_attempt_survives_complete_journal_replay(tmp_path,
                                                               monkeypatch):
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail(
                            "offline runtime binding must not construct a driver"))
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == "expertise")
    root = tmp_path / "v4-expertise-replay"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    _, _, _, _, binding = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    _activate_v4_case_a_expertise(store, registration)
    expertise_row = next(row for row in registration["planned_works"]
                         if row["case_token"] == "CASE_A"
                         and row["phase"] == "phase2"
                         and row["condition"] == "expertise")
    attempt = store.start_attempt(
        expertise_row["intent_id"], expertise_row["work_id"],
        expertise_ids=["resume-canonical-state"],
        study_claim={
            "registration_evidence_ref": committed["registration_evidence_ref"],
            "phase": "phase2", "case_token": "CASE_A",
            "condition": "expertise",
            "runtime_binding_evidence_ref": binding[
                "runtime_binding_evidence_ref"],
        }, idempotency_key="e2e-expertise-start")
    replayed = OutcomeStore(root, actor="replay-check").materialize()
    stored = replayed.attempts[attempt["attempt_id"]]
    assert stored.study_claim["condition"] == "expertise"
    assert len(stored.expertise_pins) == 1
    assert stored.expertise_pins[0]["expertise_id"] == "resume-canonical-state"
    assert stored.expertise_pins[0]["version"] == 3


def test_v4_failed_successor_skip_binds_predecessor_runtime_artifact(
        tmp_path, monkeypatch):
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == "baseline")
    root = tmp_path / "v4-failed-successor"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    _, _, _, _, runtime = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    predecessor_row = next(row for row in registration["planned_works"]
                           if row["case_token"] == "CASE_A"
                           and row["phase"] == "phase2"
                           and row["condition"] == "baseline")
    successor_row = next(row for row in registration["planned_works"]
                         if row["case_token"] == "CASE_A"
                         and row["phase"] == "phase2"
                         and row["condition"] == "expertise")
    claim = {
        "registration_evidence_ref": committed["registration_evidence_ref"],
        "phase": "phase2", "case_token": "CASE_A",
        "condition": "baseline",
        "runtime_binding_evidence_ref": runtime["runtime_binding_evidence_ref"],
    }
    predecessor = store.start_attempt(
        predecessor_row["intent_id"], predecessor_row["work_id"],
        study_claim=claim, idempotency_key="failed-pred-start")
    failure = store.record_evidence(
        predecessor_row["intent_id"], source="model_session_failure",
        evidence_id="failed-pred-evidence",
        detail=json.dumps({"attempt_id": predecessor["attempt_id"],
                           "failure_class": "transport_error", "stopped": "error"}),
        revision_hash=predecessor_row["revision_hash"],
        require_current_revision=True, idempotency_key="failed-pred-evidence")
    store.finish_attempt(
        predecessor_row["intent_id"], predecessor["attempt_id"], "failed",
        evidence_refs=[failure["evidence_ref"]],
        idempotency_key="failed-pred-finish")
    target = {
        "intent_id": successor_row["intent_id"],
        "work_id": successor_row["work_id"],
        "revision_hash": successor_row["revision_hash"],
        "case_token": "CASE_A", "condition": "expertise",
        "reason": "predecessor_terminal_failed", "gate_evidence_ref": None,
        "predecessor_attempt_id": predecessor["attempt_id"],
        "predecessor_evidence_ref": failure["evidence_ref"],
        "runtime_binding_evidence_ref": runtime["runtime_binding_evidence_ref"],
    }
    def skip(target_row, key):
        return store.skip_study_works(
            [target_row], study_id="e2e-study",
            static_manifest_sha256=package["manifest_sha256"],
            registration_evidence_ref=committed["registration_evidence_ref"],
            registration_intent_id=registration["registration_intent_id"],
            idempotency_key=key)

    with pytest.raises(OutcomeTransitionError, match="durable study claim"):
        skip({**target, "runtime_binding_evidence_ref": None}, "missing-binding")
    fake_digest = "f" * 64
    fake_binding = store.record_evidence(
        registration["registration_intent_id"],
        source="study_runtime_binding_committed", evidence_id="fake-binding",
        artifact_digest=fake_digest, refs=[f"study/sha256/{fake_digest}"],
        detail=json.dumps({"study_id": "e2e-study", "case_token": "CASE_A",
                           "static_manifest_sha256": package["manifest_sha256"],
                           "runtime_binding_sha256": fake_digest,
                           "runtime_binding_ref": f"study/sha256/{fake_digest}"}),
        revision_hash=registration["registration_intent_revision_hash"],
        require_current_revision=True, idempotency_key="fake-binding")
    with pytest.raises(OutcomeTransitionError, match="durable study claim"):
        skip({**target, "runtime_binding_evidence_ref": fake_binding["evidence_ref"]},
             "substituted-binding")
    binding_path = store.directory / f"study/sha256/{runtime['runtime_binding_sha256']}"
    original_binding = binding_path.read_bytes()
    binding_path.write_bytes(b"corrupt")
    with pytest.raises(OutcomeIntegrityError, match="missing or corrupt"):
        skip(target, "corrupt-binding")
    binding_path.write_bytes(original_binding)
    skipped = skip(target, "valid-bound-skip")
    assert skipped["skipped_work_ids"] == [successor_row["work_id"]]
    assert store.inspect(successor_row["intent_id"])["work"][0]["state"] == "skipped"


def test_run_text_forwards_selected_temperature(tmp_path):
    driver = _TextDriver()
    resumption._run_text(
        driver, "frozen prompt", tmp_path / "temperature-log",
        timeout_s=1, max_tokens=1, temperature=0.375)
    assert _TextDriver.last_temperature == 0.375


def test_resumption_controller_records_output_and_requires_exact_human_acceptance(
        tmp_path, monkeypatch):
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver", lambda *args, **kwargs: _TextDriver())
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root, actor="test")
    phase1 = tmp_path / "phase1.txt"
    phase1.write_text("derive and save a continuation\n", encoding="utf-8")
    _, phase1_digest = _setup_intent(
        store, "source-case", "common phase 1", phase1, "source-work",
        details={"role": "common-phase1-source"})

    run = resumption.run_source(
        root=root, intent_id="source-case", work_id="source-work",
        prompt_file=phase1, expected_sha256=phase1_digest,
        log_dir=tmp_path / "source-run", live=True)
    state = store.materialize()
    evidence = state.evidence[run["evidence_ref"]]
    assert evidence.payload["artifact_digest"] == run["artifact_sha256"]
    assert (store.directory / run["artifact_ref"]).read_text() == "continuation bytes\n"
    assert state.attempts[run["attempt_id"]].state == "terminal"
    rubric = tmp_path / "rubric.md"
    rubric.write_text("frozen review rubric\n", encoding="utf-8")
    rubric_hash = hashlib.sha256(rubric.read_bytes()).hexdigest()

    monkeypatch.setattr(resumption.sys, "stdin", _TTY("wrong\n"))
    monkeypatch.setattr(resumption.sys, "stderr", _TTY(""))
    with pytest.raises(ValueError, match="acceptance phrase did not match"):
        resumption.accept_source(root=root, intent_id="source-case",
                                 evidence_ref=run["evidence_ref"], rubric_file=rubric)

    monkeypatch.setattr(
        resumption.sys, "stdin",
        _TTY(f"ACCEPT PHASE1 source-case {run['artifact_sha256']} {rubric_hash}\n"))
    accepted = resumption.accept_source(
        root=root, intent_id="source-case", evidence_ref=run["evidence_ref"],
        rubric_file=rubric)
    assert store.materialize().evidence[accepted["evidence_ref"]].payload["source"] == "human_phase1_review"


def _protocol_work_details(case, condition, review_ref):
    return {
        "study": "stage3-resumption", "role": "paired-phase2-arm",
        "condition": condition,
        "frozen_prompt_sha256": case["prompt_sha256"],
        "study_protocol_version": case["protocol_version"],
        "preregistration_sha256": resumption.RESUMPTION_PREREGISTRATION_SHA256,
        "case_token": case["case_token"],
        "source_review_ref": review_ref,
        "source_revision_sha256": case["source_revision_sha256"],
        "source_output_sha256": case["source_output_sha256"],
        "source_review_sha256": case["source_review_sha256"],
        "phase2_prompt_sha256": case["prompt_sha256"],
        "return_card_sha256": case["return_card_sha256"],
        "expertise_candidate_sha256": case["expertise_sha256"],
        "expertise_version": resumption.RESUMPTION_EXPERTISE_VERSION,
        "expertise_content_sha256": case["expertise_sha256"],
        "model_alias": case["model_alias"], "base_url": case["base_url"],
        "timeout_s": case["timeout_s"], "max_tokens": case["max_tokens"],
        "temperature": resumption.STUDY_TEMPERATURE,
    }


def _prepare_cart_study(root, tmp_path, monkeypatch, prompts):
    monkeypatch.setenv(resumption.LIVE_ENV, "1")

    class CaptureDriver(_TextDriver):
        def run_text(self, prompt, **kwargs):
            prompts.append(prompt)
            return super().run_text(prompt, **kwargs)

    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: CaptureDriver())
    root.mkdir()
    store = OutcomeStore(root, actor="test")
    source_id = "stage3-mit-cart-common-phase1-20261203"
    phase1 = tmp_path / "phase1.txt"
    phase1.write_text("phase one\n", encoding="utf-8")
    source_revision, p1_hash = _setup_intent(
        store, source_id, "source", phase1, f"{source_id}-phase1",
        details={"role": "common-phase1-source"})
    source = resumption.run_source(
        root=root, intent_id=source_id, work_id=f"{source_id}-phase1",
        prompt_file=phase1, expected_sha256=p1_hash,
        log_dir=tmp_path / "source", live=True)
    rubric = tmp_path / "rubric.md"
    rubric.write_text("frozen review rubric\n", encoding="utf-8")
    review_file = tmp_path / "phase1-review.json"
    review_file.write_text(json.dumps({
        "reviewer": "independent-sol-review",
        "reviewer_type": "independent agent", "verdict": "pass",
        "criteria": [{"criterion": "complete",
                      "finding": "all required work present"}],
    }, sort_keys=True), encoding="utf-8")
    accepted = resumption.record_agent_source_review(
        root=root, intent_id=source_id, evidence_ref=source["evidence_ref"],
        rubric_file=rubric, review_file=review_file,
        reviewer="independent-sol-review")
    phase2 = tmp_path / "phase2.txt"
    phase2.write_text("solve using saved work\n", encoding="utf-8")
    prompt_sha = hashlib.sha256(phase2.read_bytes()).hexdigest()
    case = dict(resumption.STUDY_CASES[source_id])
    case.update({"acceptance_ref": accepted["evidence_ref"],
                 "source_revision_sha256": source_revision,
                 "source_output_sha256": source["artifact_sha256"],
                 "source_review_sha256": hashlib.sha256(review_file.read_bytes()).hexdigest(),
                 "prompt_sha256": prompt_sha,
                 "prompt_file": phase2.as_posix()})
    monkeypatch.setitem(resumption.STUDY_CASES, source_id, case)
    for condition in ("baseline", "expertise"):
        arm_intent = case["arms"][condition]
        _setup_intent(
            store, arm_intent, f"Phase 2 {condition}", phase2,
            case["work_ids"][condition],
            details=_protocol_work_details(case, condition, accepted["evidence_ref"]))
    return store, case, source, accepted, phase2, prompt_sha, review_file


def _define_and_activate_v3(store, case):
    from ozagia.core.outcomes.expertise import define_expertise

    arm_intent = case["arms"]["expertise"]
    for version in (1, 2):
        define_expertise(
            store, arm_intent, "resume-canonical-state", version,
            f"inactive predecessor version {version}", scope_ref=arm_intent,
            provenance_refs=["test:legacy-v2"])
    procedure_path = Path("docs/results/intent_to_outcomes_resume_expertise_v3.txt")
    procedure = procedure_path.read_text(encoding="utf-8")
    define_expertise(
        store, arm_intent, "resume-canonical-state", 3, procedure,
        scope_ref=arm_intent, provenance_refs=[procedure_path.as_posix()],
        applicability={"requires_expertise": []})
    review = resumption.record_agent_expertise_review(
        root=store.root, intent_id=arm_intent,
        expertise_id="resume-canonical-state", version=3,
        scope_ref=arm_intent,
        review_file=Path("docs/results/intent_to_outcomes_resume_expertise_v3_sol_review.json"),
        reviewer="/root/sol_review_v3")
    with pytest.raises(ValueError, match="activator identity must differ"):
        resumption.activate_agent_reviewed_expertise(
            root=store.root, intent_id=arm_intent,
            expertise_id="resume-canonical-state", version=3,
            scope_ref=arm_intent, review_ref=review["record_id"],
            agent="/root/sol_review_v3")
    activated = resumption.activate_agent_reviewed_expertise(
        root=store.root, intent_id=arm_intent,
        expertise_id="resume-canonical-state", version=3,
        scope_ref=arm_intent, review_ref=review["record_id"],
        agent="resumption-controller-test-agent")
    activation_records = [
        json.loads(line) for line in (store.directory / "journal.jsonl").read_text(
            encoding="utf-8").splitlines()
        if json.loads(line).get("record_id") == activated["activation_ref"]]
    assert len(activation_records) == 1
    assert activation_records[0]["actor"] == "agent-activator:resumption-controller-test-agent"
    journal_records = [json.loads(line) for line in
                       (store.directory / "journal.jsonl").read_text(
                           encoding="utf-8").splitlines()]
    review_records = [record for record in journal_records
                      if record.get("intent_id") == arm_intent
                      and record.get("payload", {}).get("source")
                      == "agent_expertise_task_fit_review"]
    assert len(review_records) == 1
    assert review_records[0]["actor"] == "agent-reviewer:/root/sol_review_v3"


def test_paired_arms_share_canonical_card_and_continuation_prefix(
        tmp_path, monkeypatch):
    prompts = []
    root = tmp_path / "project"
    store, case, source, accepted, phase2, prompt_sha, _ = (
        _prepare_cart_study(root, tmp_path, monkeypatch, prompts))
    _define_and_activate_v3(store, case)
    baseline_id = case["arms"]["baseline"]
    expertise_id = case["arms"]["expertise"]
    baseline = resumption.run_arm(
        root=root, intent_id=baseline_id, work_id=case["work_ids"]["baseline"],
        source_intent_id="stage3-mit-cart-common-phase1-20261203",
        acceptance_ref=accepted["record_id"], prompt_file=phase2,
        expected_sha256=prompt_sha, condition="baseline",
        log_dir=tmp_path / "baseline", timeout_s=case["timeout_s"],
        max_tokens=case["max_tokens"], live=True)
    expertise = resumption.run_arm(
        root=root, intent_id=expertise_id, work_id=case["work_ids"]["expertise"],
        source_intent_id="stage3-mit-cart-common-phase1-20261203",
        acceptance_ref=accepted["record_id"], prompt_file=phase2,
        expected_sha256=prompt_sha, condition="expertise",
        log_dir=tmp_path / "expertise", timeout_s=case["timeout_s"],
        max_tokens=case["max_tokens"], live=True)
    assert _TextDriver.preflight_local_only is True
    assert baseline["return_card_sha256"] == expertise["return_card_sha256"] == case["return_card_sha256"]
    assert baseline["return_card_ref"] == expertise["return_card_ref"]
    assert prompts[2].startswith(prompts[1])
    assert "Saved continuation from Phase 1 (verbatim):\ncontinuation bytes\n" in prompts[1]
    procedure = Path("docs/results/intent_to_outcomes_resume_expertise_v3.txt").read_text(encoding="utf-8")
    expected_baseline = resumption._return_to_work_card(case["case_token"])
    expected_baseline += (
        "\n\nPhase 2 task prompt:\n" + phase2.read_text(encoding="utf-8")
        + "\n\nSaved continuation from Phase 1 (verbatim):\ncontinuation bytes\n")
    expected_expertise = expected_baseline + "\n\nResume procedure:\n" + procedure
    assert prompts[1] == expected_baseline
    assert prompts[2] == expected_expertise
    assert hashlib.sha256(prompts[1].encode("utf-8")).hexdigest() == baseline["model_input_sha256"]
    assert hashlib.sha256(prompts[2].encode("utf-8")).hexdigest() == expertise["model_input_sha256"]
    assert _TextDriver.last_allow_proxies is False
    assert baseline["model_input_sha256"] != expertise["model_input_sha256"]
    for result in (baseline, expertise):
        card_bytes = (store.directory / result["return_card_ref"]).read_bytes()
        assert hashlib.sha256(card_bytes).hexdigest() == case["return_card_sha256"]
    assert baseline["continuation_sha256"] == expertise["continuation_sha256"] == source["artifact_sha256"]
    assert store.materialize().attempts[baseline["attempt_id"]].state == "terminal"
    assert store.materialize().attempts[expertise["attempt_id"]].state == "terminal"
    with pytest.raises(ValueError, match="duplicate dispatch"):
        resumption.run_arm(
            root=root, intent_id=baseline_id, work_id=case["work_ids"]["baseline"],
            source_intent_id="stage3-mit-cart-common-phase1-20261203",
            acceptance_ref=accepted["record_id"], prompt_file=phase2,
            expected_sha256=prompt_sha, condition="baseline",
            log_dir=tmp_path / "baseline-duplicate", timeout_s=case["timeout_s"],
            max_tokens=case["max_tokens"], live=True)


def test_resumption_controller_refuses_dispatch_without_live_env(tmp_path, monkeypatch):
    monkeypatch.delenv(resumption.LIVE_ENV, raising=False)
    with pytest.raises(resumption.LiveRunNotApproved):
        resumption.run_source(
            root=tmp_path, intent_id="missing", work_id="missing",
            prompt_file=tmp_path / "missing", expected_sha256="0" * 64,
            log_dir=tmp_path / "run", live=True)


def test_paired_controller_refuses_changed_card_before_model_request(
        tmp_path, monkeypatch):
    prompts = []
    root = tmp_path / "project"
    store, case, _, accepted, phase2, prompt_sha, _ = (
        _prepare_cart_study(root, tmp_path, monkeypatch, prompts))
    _define_and_activate_v3(store, case)
    monkeypatch.setattr(resumption, "_return_to_work_card",
                        lambda case_token, **kwargs: "altered card")
    with pytest.raises(ValueError, match="return card differs"):
        resumption.run_arm(
            root=root, intent_id=case["arms"]["baseline"],
            work_id=case["work_ids"]["baseline"],
            source_intent_id="stage3-mit-cart-common-phase1-20261203",
            acceptance_ref=accepted["record_id"], prompt_file=phase2,
            expected_sha256=prompt_sha, condition="baseline",
            log_dir=tmp_path / "baseline", timeout_s=case["timeout_s"],
            max_tokens=case["max_tokens"], live=True)
    assert len(prompts) == 1  # only the Phase 1 fixture request ran


def test_v4_blind_zip_zero_one_two_answers_and_frozen_bytes(tmp_path):
    manifest = b'{"packet_status":"ready_to_score"}\n'
    rubric = b'{"case_token":"CASE_A"}\n'
    zero_path = tmp_path / "zero.zip"
    assert not resumption._v4_write_blind_zip(
        zero_path, manifest_bytes=b'{"packet_status":"no_answers"}\n',
        answers=[], rubric_name="case-a-phase2-rubric.json", rubric_bytes=rubric)
    assert not zero_path.exists()

    y_answer = {"blinded_label": "Y", "answer_file": "answer-Y.txt",
                "bytes": b"sole Y answer\n"}
    one_path = tmp_path / "one.zip"
    assert resumption._v4_write_blind_zip(
        one_path, manifest_bytes=manifest, answers=[y_answer],
        rubric_name="case-a-phase2-rubric.json", rubric_bytes=rubric)
    with zipfile.ZipFile(one_path) as archive:
        assert archive.namelist() == [
            "manifest.json", "answer-Y.txt", "case-a-phase2-rubric.json"]
        assert archive.read("answer-Y.txt") == b"sole Y answer\n"
        assert archive.comment == b""
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.create_system == 3
            assert info.external_attr >> 16 == 0o100644
            assert info.comment == b"" and info.extra == b""

    x_answer = {"blinded_label": "X", "answer_file": "answer-X.txt",
                "bytes": b"X answer\n"}
    two_path = tmp_path / "two.zip"
    assert resumption._v4_write_blind_zip(
        two_path, manifest_bytes=manifest, answers=[x_answer, y_answer],
        rubric_name="case-a-phase2-rubric.json", rubric_bytes=rubric)
    with zipfile.ZipFile(two_path) as archive:
        assert archive.namelist() == [
            "manifest.json", "answer-X.txt", "answer-Y.txt",
            "case-a-phase2-rubric.json"]
        assert archive.read("manifest.json") == manifest
        assert archive.read("case-a-phase2-rubric.json") == rubric
    with pytest.raises(ValueError, match="ordered X then Y"):
        resumption._v4_write_blind_zip(
            tmp_path / "wrong-order.zip", manifest_bytes=manifest,
            answers=[y_answer, x_answer],
            rubric_name="case-a-phase2-rubric.json", rubric_bytes=rubric)


def test_v4_packet_release_refuses_before_all_six_work_items_are_terminal(tmp_path):
    _, store, _, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="6" * 64)
    manifest = json.dumps({
        "schema_version": "1.0", "case_token": "CASE_A",
        "packet_status": "no_answers",
        "rubric_file": "case-a-phase2-rubric.json",
        "rubric_sha256": "a" * 64, "answers": [],
        "condition_key_included": False,
        "controller_dispositions_included": False,
        "blinding_caveat": "labels are neutral",
    }, sort_keys=True, indent=2).encode() + b"\n"
    with pytest.raises(OutcomeTransitionError, match="all six works terminal"):
        store.commit_study_packet_release(
            registration_ref=committed["registration_evidence_ref"],
            case_token="CASE_A", manifest_bytes=manifest, archive_bytes=None,
            controller_outcomes={},
            idempotency_key="premature-packet-release")
    assert not store.materialize().study_packet_releases


def test_v4_forged_packet_release_event_cannot_bypass_global_terminality(tmp_path):
    _, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="7" * 64)
    state = store.materialize()
    payload = {
        "schema": "ozagia.outcomes.study_packet_released.v1",
        "study_id": registration["study_id"], "case_token": "CASE_A",
        "registration_ref": committed["registration_evidence_ref"],
        "manifest_sha256": "a" * 64, "manifest_ref": f"study/sha256/{'a' * 64}",
        "archive_sha256": None, "archive_ref": None,
        "rubric_sha256": "b" * 64, "answers": [],
        "controller_outcomes": {}, "request_hash": "c" * 64,
    }
    last = state.records[-1]
    forged = outcome_records.make_record(
        seq=state.cursor + 1, event=outcome_records.STUDY_PACKET_RELEASED,
        intent_id=registration["registration_intent_id"], actor="forged-test",
        timestamp=last.timestamp + 1, payload=payload,
        idempotency_key="forged-packet-release", prev_hash=last.record_hash)
    with pytest.raises(OutcomeIntegrityError, match="global six-work terminality"):
        outcome_state.replay_records([*state.records, forged])


def test_v4_shared_score_validator_enforces_rubric_arithmetic_and_case_b_gate():
    package = resumption.validate_v4_package()
    package_dir = package["package_dir"]
    answer = b"returned answer\n"
    report = b"independent scoring report\n"
    for case, prefix in (("CASE_A", "a"), ("CASE_B", "b")):
        rubric_bytes = (package_dir / f"case-{prefix}-phase2-rubric.json").read_bytes()
        rubric = json.loads(rubric_bytes)
        points = [1] * len(rubric["criteria"])
        score = {
            "schema_version": "1.0", "case_token": case,
            "blinded_label": "X",
            "answer_sha256": hashlib.sha256(answer).hexdigest(),
            "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
            "criteria": [{"criterion_id": item["criterion_id"],
                          "points_awarded": point, "finding": "supported"}
                         for item, point in zip(rubric["criteria"], points, strict=True)],
            "continuation_use": {"finding": "supported", "evidence": "used saved inputs",
                                 "excluded_from_numeric_total": True},
            "total_awarded": len(points), "max_points": len(points),
            "passed": True, "mandatory_completeness_gate_passed": True,
            "treatment_inference_limits": "single task result only",
            "scorer": "reviewer", "report_sha256": hashlib.sha256(report).hexdigest(),
        }
        assert resumption.validate_v4_score(
            score, answer_bytes=answer, rubric_bytes=rubric_bytes,
            report_bytes=report)
        boolean_score = json.loads(json.dumps(score))
        boolean_score["criteria"][0]["points_awarded"] = True
        with pytest.raises(ValueError, match="criterion row is malformed"):
            resumption.validate_v4_score(
                boolean_score, answer_bytes=answer, rubric_bytes=rubric_bytes,
                report_bytes=report)
        if case == "CASE_B":
            score["criteria"][-1]["points_awarded"] = 0
            with pytest.raises(ValueError, match="Case B cannot pass"):
                resumption.validate_v4_score(
                    score, answer_bytes=answer, rubric_bytes=rubric_bytes,
                    report_bytes=report)


def test_v4_generic_score_evidence_cannot_create_canonical_score(tmp_path):
    _, store, _, _ = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="8" * 64)
    store.record_evidence(
        "study-owner", source="study_phase2_score", evidence_id="spoofed-score",
        method="test-forgery", coverage="phase2_score", freshness="current",
        detail="untrusted generic score label", revision_hash=
        store.materialize().intent("study-owner").revision_hash,
        idempotency_key="generic-score-label")
    assert not store.materialize().study_scores
    with pytest.raises(OutcomeNotFoundError, match="packet release does not exist"):
        store.commit_study_score(
            release_ref="not-a-release",
            score_bytes=b'{"case_token":"CASE_A","blinded_label":"X"}',
            report_bytes=b"{}",
            idempotency_key="score-without-release")
    assert not store.materialize().study_scores


def test_v4_live_phase_dispatch_requires_explicit_env_and_reference(tmp_path, monkeypatch):
    monkeypatch.delenv(resumption.LIVE_ENV, raising=False)
    with pytest.raises(resumption.LiveRunNotApproved, match="--live"):
        resumption.run_v4_phase1(
            root=tmp_path / "does-not-exist", registration_ref="missing",
            case_token="CASE_A", log_dir=tmp_path / "logs", live=True,
            approval_reference="session-user-authorization")


def test_v4_post_transport_persistence_failure_is_terminal_and_never_retried(
        tmp_path, monkeypatch):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    package, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex=seed)
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    prompt = (package["package_dir"] / "case-a-phase1-prompt.txt").read_bytes()
    envelope = resumption.build_v4_request_envelope(
        package, endpoint=registration["endpoint"], user_message=prompt)

    class Driver(_TextDriver):
        calls = 0

        def run_text(self, prompt, *, timeout_s, log_dir, temperature,
                     max_tokens, allow_proxies=True, system_prompt=None):
            Driver.calls += 1
            return {"exit_code": 0, "stopped": "done",
                    "raw_transcript": "complete answer\n",
                    "request_body_sha256": envelope["transport_body_sha256"],
                    "tokens_in": 9, "tokens_out": 3, "model_wall_s": 0.1}

    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver", lambda *args, **kwargs: Driver())
    monkeypatch.setattr(resumption, "_put_artifact",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(
                            OSError("injected artifact write failure")))
    result = resumption.run_v4_phase1(
        root=tmp_path / "project",
        registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "logs", live=True,
        approval_reference="authorized test fixture")
    assert result["outcome"] == "failed"
    assert result["failure_class"] == "persistence_failure"
    assert Driver.calls == 1
    state = store.materialize()
    attempt = state.attempts[result["attempt_id"]]
    assert attempt.state == "terminal" and attempt.outcome == "failed"
    assert len([item for item in state.attempts.values()
                if item.work_id == source["work_id"]]) == 1
    assert all(state.work[row["work_id"]].state == "skipped"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")


def test_v4_terminal_failure_recovers_missing_skip_without_second_driver_call(
        tmp_path, monkeypatch):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    root = tmp_path / "project"
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    original_skip = OutcomeStore.skip_study_works
    skip_calls = 0

    def fail_twice(self, *args, **kwargs):
        nonlocal skip_calls
        skip_calls += 1
        if skip_calls <= 2:
            raise OSError("injected stop after failed attempt finish")
        return original_skip(self, *args, **kwargs)

    class Driver(_TextDriver):
        calls = 0

        def run_text(self, prompt, *, timeout_s, log_dir, temperature,
                     max_tokens, allow_proxies=True, system_prompt=None):
            Driver.calls += 1
            return {"exit_code": 0, "stopped": "done",
                    "raw_transcript": "response not persisted\n",
                    "request_body_sha256": "0" * 64}

    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver", lambda *args, **kwargs: Driver())
    monkeypatch.setattr(OutcomeStore, "skip_study_works", fail_twice)
    uncertain = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "first-logs", live=True,
        approval_reference="authorized test fixture")
    assert uncertain["outcome"] == "uncertain"
    assert uncertain["redispatch_allowed"] is False
    receipt = Path(uncertain["uncertain_receipt"])
    assert receipt.is_file()
    receipt_text = receipt.read_text()
    assert "response not persisted" not in receipt_text
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    state = store.materialize()
    failed_attempts = [attempt for attempt in state.attempts.values()
                       if attempt.work_id == source["work_id"]]
    assert len(failed_attempts) == 1 and failed_attempts[0].outcome == "failed"
    assert all(state.work[row["work_id"]].state == "queued"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")
    monkeypatch.setattr(OutcomeStore, "skip_study_works", original_skip)
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail("recovery must not create a driver"))
    recovered = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "second-logs", live=True,
        approval_reference="authorized test fixture")
    assert recovered["outcome"] == "failed"
    state = store.materialize()
    skips = [record for record in state.records
             if record.event == outcome_records.STUDY_WORK_SKIPPED
             and any(target.get("case_token") == "CASE_A"
                     for target in record.payload.get("targets", []))]
    assert len(skips) == 1
    assert Driver.calls == 1
    # A further duplicate sees the committed skip and remains idempotent.
    again = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "third-logs", live=True,
        approval_reference="authorized test fixture")
    assert again["outcome"] == "failed"
    assert len([record for record in store.materialize().records
                if record.event == outcome_records.STUDY_WORK_SKIPPED
                and any(target.get("case_token") == "CASE_A"
                        for target in record.payload.get("targets", []))]) == 1


def test_v4_uncertain_receipt_uses_safe_private_paths(tmp_path):
    root = tmp_path / "private-state"
    root.mkdir()
    store = OutcomeStore(root)
    registration = {"study_id": "study-safe-path"}
    row = {"case_token": "CASE_A", "condition": "source",
           "work_id": "work-safe", "intent_id": "intent-safe",
           "revision_hash": "a" * 64}
    outside = tmp_path / "outside.txt"
    outside.write_text("preserve me")
    parent = store.directory / "study" / "uncertain"
    parent.mkdir(parents=True)
    (parent / "attempt-safe.json.tmp").symlink_to(outside)
    receipt = resumption._write_v4_uncertain_receipt(
        store=store, registration=registration, registration_ref="or-registration",
        row=row, attempt_id="attempt-safe", phase="phase1",
        runtime_binding_ref=None, error=OSError("injected"))
    assert Path(receipt["uncertain_receipt"]).is_file()
    assert outside.read_text() == "preserve me"


def test_v4_uncertain_receipt_rejects_symlink_parent(tmp_path):
    root = tmp_path / "private-state"
    root.mkdir()
    store = OutcomeStore(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    (store.directory / "study").parent.mkdir(parents=True, exist_ok=True)
    (store.directory / "study").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="must not be a symlink"):
        resumption._write_v4_uncertain_receipt(
            store=store, registration={"study_id": "study"},
            registration_ref="or-registration",
            row={"case_token": "CASE_A", "condition": "source",
                 "work_id": "work", "intent_id": "intent",
                 "revision_hash": "b" * 64},
            attempt_id="attempt-parent", phase="phase1",
            runtime_binding_ref=None, error=OSError("injected"))
    assert list(outside.iterdir()) == []


def test_v4_revision_during_transport_terminalizes_historical_attempt(tmp_path, monkeypatch):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    prompt = (package["package_dir"] / "case-a-phase1-prompt.txt").read_bytes()
    envelope = resumption.build_v4_request_envelope(
        package, endpoint=registration["endpoint"], user_message=prompt)

    class RevisingDriver(_TextDriver):
        calls = 0

        def run_text(self, prompt, *, timeout_s, log_dir, temperature,
                     max_tokens, allow_proxies=True, system_prompt=None):
            RevisingDriver.calls += 1
            OutcomeStore(root, actor="concurrent-user").revise_intent(
                source["intent_id"], "User revision during transport",
                reason="concurrent revision", idempotency_key="revise-during-call")
            return {"exit_code": 0, "stopped": "done",
                    "raw_transcript": "complete but stale answer\n",
                    "request_body_sha256": envelope["transport_body_sha256"]}

    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: RevisingDriver())
    result = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "logs", live=True,
        approval_reference="authorized test fixture")
    assert result["outcome"] == "failed"
    assert result["failure_class"] == "persistence_failure"
    assert RevisingDriver.calls == 1
    state = store.materialize()
    attempt = state.attempts[result["attempt_id"]]
    assert attempt.state == "terminal" and attempt.outcome == "failed"
    failure = state.evidence[result["failure_evidence_ref"]]
    assert failure.payload["revision_hash"] == source["revision_hash"]
    assert state.intent(source["intent_id"]).revision_hash != source["revision_hash"]
    assert all(state.work[row["work_id"]].state == "skipped"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")
    retry = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "retry-logs", live=True,
        approval_reference="authorized test fixture")
    assert retry["outcome"] == "failed"
    assert RevisingDriver.calls == 1


def test_v4_preclaim_stale_source_revision_atomically_closes_pair(tmp_path):
    _, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="6" * 64)
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    with pytest.raises(OutcomeTransitionError, match="still current"):
        store.record_study_preclaim_failure(
            study_id="e2e-study", case_token="CASE_A", phase="phase1",
            condition="source", reason_code="stale_source_revision",
            registration_evidence_ref=committed["registration_evidence_ref"],
            idempotency_key="stale-source-not-stale")
    store.revise_intent(source["intent_id"], "Revised source task",
                        reason="stale source test", idempotency_key="revise-source")
    closed = store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase1",
        condition="source", reason_code="stale_source_revision",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key="close-stale-source")
    duplicate = store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase1",
        condition="source", reason_code="stale_source_revision",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key="close-stale-source")
    assert duplicate["duplicate"] is True
    assert duplicate["preclaim_failure_ref"] == closed["preclaim_failure_ref"]
    state = OutcomeStore(tmp_path / "project").materialize()
    assert state.work[source["work_id"]].state == "failed"
    assert state.study_preclaim_failures[
        ("e2e-study", "CASE_A", "phase1", "source")].record_id == closed[
            "preclaim_failure_ref"]
    assert all(state.work[row["work_id"]].state == "skipped"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")


@pytest.mark.parametrize("first_condition", ["baseline", "expertise"])
def test_v4_accepted_phase1_stale_source_closes_only_due_arm_and_successor(
        tmp_path, monkeypatch, first_condition):
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    seed = next(f"{value:064x}" for value in range(10000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == first_condition)
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    _, attempt, _, review, _ = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    store.revise_intent(source["intent_id"], "Revised accepted source",
                        reason="stale accepted source test",
                        idempotency_key="revise-accepted-source")
    closure = store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase2",
        condition=first_condition, reason_code="stale_source_revision",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key=f"close-stale-phase2-{first_condition}")
    state = OutcomeStore(root).materialize()
    first = next(row for row in registration["planned_works"]
                 if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                 and row["condition"] == first_condition)
    successor_condition = registration["condition_order_by_case"]["CASE_A"][1]
    successor = next(row for row in registration["planned_works"]
                     if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                     and row["condition"] == successor_condition)
    assert state.attempts[attempt["attempt_id"]].outcome == "succeeded"
    assert review["evidence_ref"] in state.evidence
    assert state.work[first["work_id"]].state == "failed"
    assert state.work[successor["work_id"]].state == "skipped"
    assert not [item for item in state.attempts.values()
                if item.work_id in {first["work_id"], successor["work_id"]}]
    event = state.study_preclaim_failures[("e2e-study", "CASE_A", "phase2", first_condition)]
    assert event.record_id == closure["preclaim_failure_ref"]
    assert event.payload["failure_proof"]["observed_sha256"] == state.intent(
        source["intent_id"]).revision_hash


@pytest.mark.parametrize("first_condition", ["baseline", "expertise"])
def test_v4_phase2_dispatch_closes_on_stale_source_without_model_call(
        tmp_path, monkeypatch, first_condition):
    seed = next(f"{value:064x}" for value in range(10000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == first_condition)
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    _, attempt, _, _, binding = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail("preclaim must not build driver"))
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    store.revise_intent(source["intent_id"], "Revised accepted source",
                        reason="stale source dispatch test",
                        idempotency_key="revise-before-phase2")
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    result = resumption.run_v4_phase2_condition(
        root=root, registration_ref=committed["registration_evidence_ref"],
        runtime_binding_ref=binding["runtime_binding_evidence_ref"],
        case_token="CASE_A", condition=first_condition,
        log_dir=tmp_path / "logs", live=True,
        approval_reference="authorized test fixture")
    state = OutcomeStore(root).materialize()
    assert result["outcome"] == "preclaim_failed_no_attempt"
    assert state.attempts[attempt["attempt_id"]].outcome == "succeeded"
    first = next(row for row in registration["planned_works"]
                 if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                 and row["condition"] == first_condition)
    assert state.work[first["work_id"]].state == "failed"
    assert not [item for item in state.attempts.values() if item.work_id == first["work_id"]]


def test_v4_phase2_dispatch_closes_corrupt_binding_before_driver(tmp_path, monkeypatch):
    seed = next(f"{value:064x}" for value in range(10000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == "baseline")
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    _, _, _, _, binding = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    binding_evidence = store.materialize().evidence[
        binding["runtime_binding_evidence_ref"]]
    digest = binding_evidence.payload["artifact_digest"]
    artifact = store.directory / f"study/sha256/{digest}"
    artifact.write_bytes(artifact.read_bytes() + b"corrupt")
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail("binding corruption must not build driver"))
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    result = resumption.run_v4_phase2_condition(
        root=root, registration_ref=committed["registration_evidence_ref"],
        runtime_binding_ref=binding["runtime_binding_evidence_ref"],
        case_token="CASE_A", condition="baseline", log_dir=tmp_path / "logs",
        live=True, approval_reference="authorized test fixture")
    state = store.materialize()
    assert result["outcome"] == "preclaim_failed_no_attempt"
    assert not [attempt for attempt in state.attempts.values()
                if attempt.work_id.startswith("work-CASE_A-phase2-")]
    assert state.study_preclaim_failures[
        ("e2e-study", "CASE_A", "phase2", "baseline")]


def test_v4_preclaim_registered_prompt_mismatch_is_pinned_and_replayable(tmp_path):
    root = tmp_path / "project"
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    prompt = root / "docs/results/intent_to_outcomes_stage3_v4/case-a-phase1-prompt.txt"
    prompt.write_bytes(prompt.read_bytes() + b"tamper")
    result = store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase1",
        condition="source", reason_code="registered_request_pin_invalid",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key="close-prompt-mismatch")
    state = OutcomeStore(root).materialize()
    event = state.study_preclaim_failures[("e2e-study", "CASE_A", "phase1", "source")]
    assert event.record_id == result["preclaim_failure_ref"]
    assert event.payload["failure_proof"]["kind"] == "request_pin"
    assert event.payload["failure_proof"]["expected_sha256"] != event.payload[
        "failure_proof"]["observed_sha256"]
    assert all(state.work[row["work_id"]].state == "skipped"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")


def test_v4_dispatch_closes_registered_prompt_mismatch_before_driver(tmp_path, monkeypatch):
    root = tmp_path / "project"
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="3" * 64)
    package_dir = root / "docs/results/intent_to_outcomes_stage3_v4"
    monkeypatch.setattr(resumption, "V4_PACKAGE_DIR", package_dir)
    prompt = package_dir / "case-a-phase1-prompt.txt"
    prompt.write_bytes(prompt.read_bytes() + b"tampered")
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail("prompt mismatch must not build driver"))
    result = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_A", log_dir=tmp_path / "logs", live=True,
        approval_reference="authorized test fixture")
    assert result["outcome"] == "preclaim_failed_no_attempt"
    state = store.materialize()
    assert not state.attempts
    assert state.work[next(row["work_id"] for row in registration["planned_works"]
                           if row["case_token"] == "CASE_A"
                           and row["phase"] == "phase1")].state == "failed"
    assert all(state.work[row["work_id"]].state == "skipped"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_A" and row["phase"] == "phase2")


def test_v4_preclaim_phase2_refuses_before_phase1_acceptance_without_mutation(tmp_path):
    root = tmp_path / "project"
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    condition = registration["condition_order_by_case"]["CASE_A"][0]
    prompt = root / "docs/results/intent_to_outcomes_stage3_v4/case-a-phase2-prompt.txt"
    prompt.write_bytes(prompt.read_bytes() + b"tamper")
    with pytest.raises(OutcomeTransitionError, match="accepted successful Phase 1"):
        store.record_study_preclaim_failure(
            study_id="e2e-study", case_token="CASE_A", phase="phase2",
            condition=condition, reason_code="registered_request_pin_invalid",
            registration_evidence_ref=committed["registration_evidence_ref"],
            idempotency_key="phase2-pin-before-phase1")
    state = store.materialize()
    assert not state.study_preclaim_failures
    assert all(row["phase"] != "phase2"
               or state.work[row["work_id"]].state == "queued"
               for row in registration["planned_works"])


def test_v4_later_case_preclaim_refuses_until_earlier_case_terminal(tmp_path):
    root = tmp_path / "project"
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=next(f"{value:064x}" for value in range(1000)
                            if resumption.v4_randomization_draws(f"{value:064x}")[
                                "case_order"][0] == "CASE_A"))
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_B" and row["phase"] == "phase1")
    store.revise_intent(source["intent_id"], "Revised later case source",
                        reason="global order gate test", idempotency_key="revise-case-b")
    with pytest.raises(OutcomeTransitionError, match="earlier registered case"):
        store.record_study_preclaim_failure(
            study_id="e2e-study", case_token="CASE_B", phase="phase1",
            condition="source", reason_code="stale_source_revision",
            registration_evidence_ref=committed["registration_evidence_ref"],
            idempotency_key="case-b-before-case-a")
    state = store.materialize()
    assert not state.study_preclaim_failures
    assert state.work[source["work_id"]].state == "stale"
    assert all(state.work[row["work_id"]].state == "queued"
               for row in registration["planned_works"]
               if row["case_token"] == "CASE_B" and row["phase"] == "phase2")


def test_v4_closed_stale_first_case_does_not_block_next_case_dispatch(tmp_path,
                                                                     monkeypatch):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"]
                == ["CASE_A", "CASE_B"])
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    source_a = next(row for row in registration["planned_works"]
                    if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    store.revise_intent(source_a["intent_id"], "Revised CASE_A source",
                        reason="closed stale case progress test",
                        idempotency_key="revise-closed-case-a")
    store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase1",
        condition="source", reason_code="stale_source_revision",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key="close-case-a-before-case-b")
    prompt = (package["package_dir"] / "case-b-phase1-prompt.txt").read_bytes()
    envelope = resumption.build_v4_request_envelope(
        package, endpoint=registration["endpoint"], user_message=prompt)

    class Driver(_TextDriver):
        calls = 0

        def run_text(self, prompt, *, timeout_s, log_dir, temperature,
                     max_tokens, allow_proxies=True, system_prompt=None):
            Driver.calls += 1
            return {"exit_code": 0, "stopped": "done",
                    "raw_transcript": "CASE_B source answer\n",
                    "request_body_sha256": envelope["transport_body_sha256"]}

    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver", lambda *args, **kwargs: Driver())
    result = resumption.run_v4_phase1(
        root=root, registration_ref=committed["registration_evidence_ref"],
        case_token="CASE_B", log_dir=tmp_path / "logs", live=True,
        approval_reference="authorized test fixture")
    assert result["case_token"] == "CASE_B"
    assert result["outcome"] == "succeeded"
    assert Driver.calls == 1
    state = store.materialize()
    assert state.work[next(row["work_id"] for row in registration["planned_works"]
                           if row["case_token"] == "CASE_A"
                           and row["phase"] == "phase1")].state == "failed"
    assert state.work[next(row["work_id"] for row in registration["planned_works"]
                           if row["case_token"] == "CASE_B"
                           and row["phase"] == "phase1")].state == "completed"
    source_b = next(row for row in registration["planned_works"]
                    if row["case_token"] == "CASE_B" and row["phase"] == "phase1")
    attempt_b = next(item for item in state.attempts.values()
                     if item.work_id == source_b["work_id"])
    output_b = next(record for record in state.evidence.values()
                    if record.intent_id == source_b["intent_id"]
                    and record.payload.get("source") == "model_output")
    prompt_b = (root / "docs/results/intent_to_outcomes_stage3_v4"
                / "case-b-phase1-prompt.txt").read_bytes()
    rubric_bytes = (root / "docs/results/intent_to_outcomes_stage3_v4"
                    / "case-b-phase1-rubric.json").read_bytes()
    rubric = json.loads(rubric_bytes)
    report_bytes = b"Independent reviewer checked every Case B criterion.\n"
    review = {
        "schema_version": "1.0", "case_token": "CASE_B",
        "prompt_sha256": hashlib.sha256(prompt_b).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "output_sha256": output_b.payload["artifact_digest"],
        "source_revision_id_sha256": source_b["revision_hash"],
        "reviewer": "independent test reviewer",
        "reviewer_type": "independent_human", "verdict": "passed",
        "criteria": [{"criterion_id": item["criterion_id"], "verdict": "pass",
                       "evidence": "Checked against the supplied task."}
                      for item in rubric["criteria"]],
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    review_file, report_file = root / "review-b.json", root / "review-b.txt"
    review_file.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
    report_file.write_bytes(report_bytes)
    reviewed = resumption.record_v4_phase1_review(
        root=root, registration_evidence_ref=committed["registration_evidence_ref"],
        case_token="CASE_B", phase1_attempt_id=attempt_b.attempt_id,
        output_evidence_ref=output_b.record_id, review_file=review_file,
        report_file=report_file, actor="independent test reviewer",
        idempotency_key="case-b-review-after-stale-case")
    binding = resumption.commit_v4_runtime_binding(
        root=root, registration_evidence_ref=committed["registration_evidence_ref"],
        phase1_attempt_id=attempt_b.attempt_id, output_evidence_ref=output_b.record_id,
        review_evidence_ref=reviewed["evidence_ref"], case_token="CASE_B",
        idempotency_key="case-b-binding-after-stale-case")
    assert binding["runtime_binding_evidence_ref"]


@pytest.mark.parametrize(("filename", "read_number", "message"), [
    ("case-a-phase1-prompt.txt", 4, "changed after preflight"),
    ("worker-system.txt", 2, "worker system prompt changed"),
])
def test_v4_phase1_dispatch_rejects_transient_input_read_swap(
        tmp_path, monkeypatch, filename, read_number, message):
    root = tmp_path / "project"
    _, store, _, committed = _prepare_separate_v4_registration(
        root, seed_hex="e" * 64)
    package_dir = root / "docs/results/intent_to_outcomes_stage3_v4"
    target = package_dir / filename
    original_read = Path.read_bytes
    reads = 0

    def swapped_read(path):
        nonlocal reads
        data = original_read(path)
        if path == target:
            reads += 1
            if reads == read_number:
                return data + b"\ntransient changed bytes\n"
        return data

    monkeypatch.setattr(Path, "read_bytes", swapped_read)
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: pytest.fail("driver must not be created"))
    with pytest.raises(ValueError, match=message):
        resumption.run_v4_phase1(
            root=root, registration_ref=committed["registration_evidence_ref"],
            case_token="CASE_A", log_dir=tmp_path / "logs", live=True,
            approval_reference="authorized test fixture")
    assert not store.materialize().attempts


def test_v4_forged_preclaim_event_replay_rejects_wrong_proof(tmp_path):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"]
                == ["CASE_A", "CASE_B"])
    _, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex=seed)
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    store.revise_intent(source["intent_id"], "Revised source",
                        reason="test stale source",
                        idempotency_key="tamper-revise-source")
    store.record_study_preclaim_failure(
        study_id=registration["study_id"], case_token="CASE_A",
        phase="phase1", condition="source",
        reason_code="stale_source_revision",
        registration_evidence_ref=committed["registration_evidence_ref"],
        idempotency_key="valid-stale-preclaim")
    state = store.materialize()
    closure = next(record for record in state.records
                   if record.event == outcome_records.STUDY_PRECLAIM_FAILED)
    prefix = [record for record in state.records if record.seq < closure.seq]
    payload = json.loads(json.dumps(closure.payload))
    payload["failure_proof"]["observed_sha256"] = "0" * 64
    last = prefix[-1]
    forged = outcome_records.make_record(
        seq=len(prefix) + 1, event=outcome_records.STUDY_PRECLAIM_FAILED,
        intent_id=closure.intent_id, actor="forged-test",
        timestamp=last.timestamp + 1, payload=payload,
        idempotency_key="forged-preclaim-proof", prev_hash=last.record_hash)
    with pytest.raises((OutcomeIntegrityError, OutcomeTransitionError)):
        outcome_state.replay_records([*prefix, forged])


def test_v4_phase2_failed_packet_rejects_generic_failure_evidence():
    from types import SimpleNamespace

    planned = {"intent_id": "intent-phase2", "revision_hash": "a" * 64}
    attempt = SimpleNamespace(attempt_id="attempt-phase2",
                              evidence_refs=["generic-note"])
    generic = SimpleNamespace(
        intent_id=planned["intent_id"],
        payload={"source": "manual_note", "revision_hash": planned["revision_hash"],
                 "detail": json.dumps({"attempt_id": attempt.attempt_id,
                                       "failure_class": "transport_error"})})
    state = SimpleNamespace(evidence={"generic-note": generic})
    assert outcome_state._phase2_dispatch_failure_evidence(
        state, planned, attempt) == []

    technical = SimpleNamespace(
        intent_id=planned["intent_id"],
        payload={"source": "study_phase2_dispatch_failure",
                 "revision_hash": planned["revision_hash"],
                 "detail": json.dumps({"attempt_id": attempt.attempt_id,
                                       "failure_class": "transport_error"})})
    state.evidence["technical-failure"] = technical
    attempt.evidence_refs.append("technical-failure")
    assert outcome_state._phase2_dispatch_failure_evidence(
        state, planned, attempt) == [technical]


@pytest.mark.parametrize("version", [4, 5])
def test_paired_study_preclaim_pair_closures_release_zero_answer_packets_and_key(tmp_path, version):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(
                    f"{value:064x}", protocol_version=version)["case_order"]
                == ["CASE_A", "CASE_B"])
    root = tmp_path / "project"
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed, protocol_version=version)
    for case in registration["case_order"]:
        source = next(row for row in registration["planned_works"]
                      if row["case_token"] == case and row["phase"] == "phase1")
        store.revise_intent(source["intent_id"], f"Revised source for {case}",
                            reason="zero-answer closure fixture",
                            idempotency_key=f"revise-{case}-source")
        store.record_study_preclaim_failure(
            study_id="e2e-study", case_token=case, phase="phase1",
            condition="source", reason_code="stale_source_revision",
            registration_evidence_ref=committed["registration_evidence_ref"],
            idempotency_key=f"close-{case}-source")
    output_dir = tmp_path / "packets"
    released = resumption.make_v4_blind_packets(
        root=root, registration_ref=committed["registration_evidence_ref"],
        output_dir=output_dir, protocol_version=version)
    assert [case["answer_count"] for case in released["cases"]] == [0, 0]
    for case in released["cases"]:
        assert case["packet_status"] == "no_answers"
        assert case["scorer_zip"] is None
        assert not (output_dir / case["case_token"].lower()
                    / f"{case['case_token'].lower()}-blind-scoring.zip").exists()
    key_path = tmp_path / "condition-key.json"
    key = resumption.make_v4_condition_key(
        root=root, registration_ref=committed["registration_evidence_ref"],
        output_file=key_path, protocol_version=version)
    assert key["entries"] == 0
    assert json.loads(key_path.read_text())["entries"] == []


@pytest.mark.parametrize("prompt_state", ["changed", "missing", "symlink"])
def test_v4_phase2_preclaim_partial_packet_waits_for_score_before_key(
        tmp_path, monkeypatch, prompt_state):
    seed = next(f"{value:064x}" for value in range(10000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"]
                == ["CASE_A", "CASE_B"]
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == "baseline")
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    registration_ref = committed["registration_evidence_ref"]
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    _accept_v4_case_a_phase1(root, store, package, registration, registration_ref)
    binding = next(item for item in store.materialize().evidence.values()
                   if item.payload.get("source") == "study_runtime_binding_committed"
                   and json.loads(item.payload["detail"]).get("case_token") == "CASE_A")
    baseline = next(row for row in registration["planned_works"]
                    if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                    and row["condition"] == "baseline")
    attempt = store.start_attempt(
        baseline["intent_id"], baseline["work_id"],
        study_claim={"registration_evidence_ref": registration_ref,
                     "phase": "phase2", "case_token": "CASE_A",
                     "condition": "baseline",
                     "runtime_binding_evidence_ref": binding.record_id},
        idempotency_key="partial-baseline-start")
    answer = b"one returned candidate\n"
    answer_digest, answer_ref = resumption._put_artifact(store, answer)
    output = store.record_evidence(
        baseline["intent_id"], source="model_output",
        evidence_id="partial-baseline-output", artifact_digest=answer_digest,
        refs=[answer_ref], method="offline-fixture", coverage="phase2_raw_assistant_content",
        freshness="current", detail=json.dumps({"attempt_id": attempt["attempt_id"]}),
        revision_hash=baseline["revision_hash"], require_current_revision=True,
        idempotency_key="partial-baseline-output")
    store.finish_attempt(baseline["intent_id"], attempt["attempt_id"], "succeeded",
                         evidence_refs=[output["evidence_ref"]],
                         idempotency_key="partial-baseline-finish")
    phase2_prompt = root / "docs/results/intent_to_outcomes_stage3_v4/case-a-phase2-prompt.txt"
    if prompt_state == "changed":
        phase2_prompt.write_bytes(phase2_prompt.read_bytes() + b"registered prompt changed")
    else:
        original_prompt = phase2_prompt.read_bytes()
        phase2_prompt.unlink()
        if prompt_state == "symlink":
            held_prompt = tmp_path / "held-frozen-prompt.txt"
            held_prompt.write_bytes(original_prompt)
            phase2_prompt.symlink_to(held_prompt)
    expertise = next(row for row in registration["planned_works"]
                     if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                     and row["condition"] == "expertise")
    store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase2",
        condition="expertise", reason_code="registered_request_pin_invalid",
        registration_evidence_ref=registration_ref,
        idempotency_key="close-expertise-prompt-change")
    case_b_source = next(row for row in registration["planned_works"]
                         if row["case_token"] == "CASE_B" and row["phase"] == "phase1")
    store.revise_intent(case_b_source["intent_id"], "Revised CASE_B source",
                        reason="finish global preclaim fixture",
                        idempotency_key="revise-case-b-for-partial")
    store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_B", phase="phase1",
        condition="source", reason_code="stale_source_revision",
        registration_evidence_ref=registration_ref,
        idempotency_key="close-case-b-for-partial")
    output_dir = tmp_path / "partial-packets"
    released = resumption.make_v4_blind_packets(
        root=root, registration_ref=registration_ref, output_dir=output_dir)
    cases = {item["case_token"]: item for item in released["cases"]}
    assert cases["CASE_A"]["answer_count"] == 1
    assert cases["CASE_A"]["packet_status"] == "ready_to_score"
    assert cases["CASE_B"]["answer_count"] == 0
    assert cases["CASE_B"]["scorer_zip"] is None
    assert expertise["work_id"] and store.materialize().work[expertise["work_id"]].state == "failed"
    key_path = tmp_path / "partial-condition-key.json"
    with pytest.raises(ValueError, match="held until every answer has a score"):
        resumption.make_v4_condition_key(
            root=root, registration_ref=registration_ref, output_file=key_path)
    assert not key_path.exists()
    manifest = json.loads(Path(cases["CASE_A"]["packet_manifest"]).read_bytes())
    answer_row = manifest["answers"][0]
    case_dir = Path(cases["CASE_A"]["packet_manifest"]).parent
    rubric_path = package["package_dir"] / "case-a-phase2-rubric.json"
    rubric_bytes = rubric_path.read_bytes()
    rubric = json.loads(rubric_bytes)
    with zipfile.ZipFile(cases["CASE_A"]["scorer_zip"]) as archive:
        answer_path = case_dir / answer_row["answer_file"]
        answer_path.write_bytes(archive.read(answer_row["answer_file"]))
    report_bytes = b"Scored the only returned answer under the frozen rubric.\n"
    score = {
        "schema_version": "1.0", "case_token": "CASE_A",
        "blinded_label": answer_row["blinded_label"],
        "answer_sha256": answer_row["answer_sha256"],
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "criteria": [{"criterion_id": row["criterion_id"],
                      "points_awarded": 1, "finding": "criterion satisfied"}
                     for row in rubric["criteria"]],
        "continuation_use": {"finding": "supported",
                             "evidence": "Used the saved Phase 1 continuation.",
                             "excluded_from_numeric_total": True},
        "total_awarded": rubric["total_points"],
        "max_points": rubric["total_points"], "passed": True,
        "mandatory_completeness_gate_passed": True,
        "treatment_inference_limits": "Two-case pilot only.",
        "scorer": "independent test scorer",
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
    }
    score_file = case_dir / f"score-{answer_row['blinded_label']}.json"
    report_file = case_dir / f"report-{answer_row['blinded_label']}.txt"
    score_file.write_text(json.dumps(score), encoding="utf-8")
    report_file.write_bytes(report_bytes)
    resumption.record_v4_score(
        root=root, score_file=score_file, answer_file=answer_path,
        rubric_file=rubric_path, report_file=report_file,
        packet_manifest_file=Path(cases["CASE_A"]["packet_manifest"]),
        packet_release_ref=cases["CASE_A"]["packet_release_ref"],
        idempotency_key="partial-case-a-score")
    key = resumption.make_v4_condition_key(
        root=root, registration_ref=registration_ref, output_file=key_path)
    assert key["entries"] == 1
    assert json.loads(key_path.read_text())["entries"][0]["condition"] == "baseline"


def test_v4_preclaim_binding_corruption_requires_exact_case_binding(tmp_path, monkeypatch):
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="4" * 64)
    # Binding construction is tools-off and uses a local deterministic stub.
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    _accept_v4_case_a_phase1(root, store, package, registration,
                             committed["registration_evidence_ref"])
    state = store.materialize()
    binding = next(item for item in state.evidence.values()
                   if item.payload.get("source") == "study_runtime_binding_committed"
                   and json.loads(item.payload["detail"]).get("case_token") == "CASE_A")
    digest = binding.payload["artifact_digest"]
    binding_path = store.directory / f"study/sha256/{digest}"
    binding_path.write_bytes(binding_path.read_bytes() + b"corrupt")
    condition = registration["condition_order_by_case"]["CASE_A"][0]
    failed = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase2"
                  and row["condition"] == condition)
    with pytest.raises(OutcomeTransitionError, match="another case"):
        store.record_study_preclaim_failure(
            study_id="e2e-study", case_token="CASE_B", phase="phase2",
            condition=registration["condition_order_by_case"]["CASE_B"][0],
            reason_code="runtime_binding_invalid",
            registration_evidence_ref=committed["registration_evidence_ref"],
            runtime_binding_evidence_ref=binding.record_id,
            idempotency_key="wrong-case-binding")
    result = store.record_study_preclaim_failure(
        study_id="e2e-study", case_token="CASE_A", phase="phase2",
        condition=condition, reason_code="runtime_binding_invalid",
        registration_evidence_ref=committed["registration_evidence_ref"],
        runtime_binding_evidence_ref=binding.record_id,
        idempotency_key="close-corrupt-binding")
    replayed = OutcomeStore(root).materialize()
    closure = replayed.study_preclaim_failures[
        ("e2e-study", "CASE_A", "phase2", condition)]
    assert closure.record_id == result["preclaim_failure_ref"]
    assert closure.payload["failure_proof"]["expected_sha256"] == digest
    assert replayed.work[failed["work_id"]].state == "failed"


def test_v4_packet_release_score_and_condition_key_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    package, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex=seed)
    root = tmp_path / "project"
    registration_ref = committed["registration_evidence_ref"]
    _accept_v4_case_a_phase1(root, store, package, registration, registration_ref)
    _activate_v4_case_a_expertise(store, registration)
    binding_ref = next(record.record_id for record in store.materialize().evidence.values()
                       if record.payload.get("source") == "study_runtime_binding_committed"
                       and json.loads(record.payload["detail"]).get("case_token") == "CASE_A")
    for condition in registration["condition_order_by_case"]["CASE_A"]:
        row = next(item for item in registration["planned_works"]
                   if item["case_token"] == "CASE_A" and item["phase"] == "phase2"
                   and item["condition"] == condition)
        claim = {"registration_evidence_ref": registration_ref,
                 "phase": "phase2", "case_token": "CASE_A",
                 "condition": condition,
                 "runtime_binding_evidence_ref": binding_ref}
        attempt = store.start_attempt(
            row["intent_id"], row["work_id"],
            expertise_ids=["resume-canonical-state"] if condition == "expertise" else [],
            study_claim=claim, idempotency_key=f"packet-{condition}-start")
        answer = f"synthetic blinded candidate for {condition}\n".encode()
        digest, artifact_ref = resumption._put_artifact(store, answer)
        evidence = store.record_evidence(
            row["intent_id"], source="model_output",
            evidence_id=f"packet-{condition}-output", artifact_digest=digest,
            refs=[artifact_ref], method="offline-fixture", coverage="phase2_raw_assistant_content",
            freshness="current", detail=json.dumps({
                "attempt_id": attempt["attempt_id"], "case_token": "CASE_A",
                "condition": condition}), revision_hash=row["revision_hash"],
            require_current_revision=True,
            idempotency_key=f"packet-{condition}-output")
        store.finish_attempt(row["intent_id"], attempt["attempt_id"], "succeeded",
                             evidence_refs=[evidence["evidence_ref"]],
                             idempotency_key=f"packet-{condition}-finish")

    failed_row = next(item for item in registration["planned_works"]
                      if item["case_token"] == "CASE_B" and item["phase"] == "phase1")
    failed = store.start_attempt(
        failed_row["intent_id"], failed_row["work_id"],
        study_claim={"registration_evidence_ref": registration_ref,
                     "phase": "phase1", "case_token": "CASE_B",
                     "condition": "source", "runtime_binding_evidence_ref": None},
        idempotency_key="case-b-phase1-start")
    failure = store.record_evidence(
        failed_row["intent_id"], source="study_phase1_dispatch_failure",
        evidence_id="case-b-phase1-failure", method="offline-fixture",
        coverage="technical_failure", freshness="current",
        detail=json.dumps({"attempt_id": failed["attempt_id"],
                           "failure_class": "preflight_failure"}),
        revision_hash=failed_row["revision_hash"], require_current_revision=True,
        idempotency_key="case-b-phase1-failure")
    store.finish_attempt(failed_row["intent_id"], failed["attempt_id"], "failed",
                         evidence_refs=[failure["evidence_ref"]],
                         idempotency_key="case-b-phase1-finish")
    targets = []
    for condition in registration["condition_order_by_case"]["CASE_B"]:
        row = next(item for item in registration["planned_works"]
                   if item["case_token"] == "CASE_B" and item["phase"] == "phase2"
                   and item["condition"] == condition)
        targets.append({"intent_id": row["intent_id"], "work_id": row["work_id"],
                        "revision_hash": row["revision_hash"], "case_token": "CASE_B",
                        "condition": condition, "reason": "phase1_terminal_failed",
                        "gate_evidence_ref": None,
                        "predecessor_attempt_id": failed["attempt_id"],
                        "predecessor_evidence_ref": failure["evidence_ref"],
                        "runtime_binding_evidence_ref": None})
    store.skip_study_works(
        targets, study_id=registration["study_id"],
        static_manifest_sha256=registration["static_manifest_sha256"],
        registration_evidence_ref=registration_ref,
        registration_intent_id=registration["registration_intent_id"],
        idempotency_key="case-b-phase1-pair-skip")

    released = resumption.make_v4_blind_packets(
        root=root, registration_ref=registration_ref,
        output_dir=tmp_path / "released-packets")
    cases = {item["case_token"]: item for item in released["cases"]}
    assert cases["CASE_A"]["answer_count"] == 2
    assert cases["CASE_B"]["answer_count"] == 0
    assert cases["CASE_B"]["scorer_zip"] is None
    assert not Path(cases["CASE_B"]["packet_manifest"]).with_name(
        "case_b-blind-scoring.zip").exists()
    replayed = store.materialize()
    assert len(replayed.study_packet_releases) == 2
    assert replayed.study_packet_releases[(registration["study_id"], "CASE_B")].payload[
        "controller_outcomes"]["phase1_status"] == "terminal_failed"

    for case in ("CASE_A",):
        release = replayed.study_packet_releases[(registration["study_id"], case)]
        case_dir = Path(cases[case]["packet_manifest"]).parent
        manifest = json.loads(Path(cases[case]["packet_manifest"]).read_bytes())
        prefix = "a" if case == "CASE_A" else "b"
        rubric_path = package["package_dir"] / f"case-{prefix}-phase2-rubric.json"
        rubric_bytes = rubric_path.read_bytes()
        rubric = json.loads(rubric_bytes)
        for answer_row in manifest["answers"]:
            answer_path = case_dir / answer_row["answer_file"]
            with zipfile.ZipFile(cases[case]["scorer_zip"]) as archive:
                answer_path.write_bytes(archive.read(answer_row["answer_file"]))
            report_bytes = b"Independent scorer applied all rubric criteria.\n"
            score = {
                "schema_version": "1.0", "case_token": case,
                "blinded_label": answer_row["blinded_label"],
                "answer_sha256": answer_row["answer_sha256"],
                "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
                "criteria": [{"criterion_id": row["criterion_id"],
                              "points_awarded": 1, "finding": "criterion satisfied"}
                             for row in rubric["criteria"]],
                "continuation_use": {"finding": "supported",
                                     "evidence": "Used the saved Phase 1 continuation.",
                                     "excluded_from_numeric_total": True},
                "total_awarded": rubric["total_points"],
                "max_points": rubric["total_points"], "passed": True,
                "mandatory_completeness_gate_passed": True,
                "treatment_inference_limits": "Two-case pilot only.",
                "scorer": "independent test scorer",
                "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
            }
            score_file = case_dir / f"score-{answer_row['blinded_label']}.json"
            report_file = case_dir / f"report-{answer_row['blinded_label']}.txt"
            score_file.write_text(json.dumps(score), encoding="utf-8")
            report_file.write_bytes(report_bytes)
            recorded = resumption.record_v4_score(
                root=root, score_file=score_file, answer_file=answer_path,
                rubric_file=rubric_path, report_file=report_file,
                packet_manifest_file=Path(cases[case]["packet_manifest"]),
                packet_release_ref=release.record_id,
                idempotency_key=f"score-{answer_row['blinded_label']}")
            assert recorded["study_id"] == registration["study_id"]
    key_path = tmp_path / "condition-key.json"
    key = resumption.make_v4_condition_key(
        root=root, registration_ref=registration_ref, output_file=key_path)
    assert key["entries"] == 2
    assert len(store.materialize().study_scores) == 2


@pytest.mark.parametrize("version", [4, 5])
def test_paired_study_rejected_phase1_review_atomically_skips_both_arms(tmp_path, version):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(
                    f"{value:064x}", protocol_version=version)["case_order"][0]
                == "CASE_A")
    package, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex=seed, protocol_version=version)
    root = tmp_path / "project"
    registration_ref = committed["registration_evidence_ref"]
    source = next(row for row in registration["planned_works"]
                  if row["case_token"] == "CASE_A" and row["phase"] == "phase1")
    attempt = store.start_attempt(
        source["intent_id"], source["work_id"],
        study_claim={"registration_evidence_ref": registration_ref,
                     "phase": "phase1", "case_token": "CASE_A",
                     "condition": "source", "runtime_binding_evidence_ref": None},
        idempotency_key="reject-phase1-start")
    output = b"incorrect but complete Phase 1 output\n"
    digest, artifact_ref = resumption._put_artifact(store, output)
    start_record = next(record for record in store.materialize().records
                        if record.event == "attempt.started"
                        and record.payload.get("attempt_id") == attempt["attempt_id"])
    study_request = start_record.payload.get("study_request", {})
    if version == 5:
        with pytest.raises(OutcomeTransitionError, match="study controller"):
            store.interrupt_work(
                source["intent_id"], source["work_id"], "operator_stop",
                reason="fixture interruption", expected_revision_hash=source["revision_hash"])
    output_detail = {"attempt_id": attempt["attempt_id"]}
    if version == 5:
        output_detail.update({"protocol_version": 5, **study_request})
    output_record = store.record_evidence(
        source["intent_id"], source="model_output", evidence_id="reject-phase1-output",
        artifact_digest=digest, refs=[artifact_ref],
        method=("stage3_v5_tools_off_transport" if version == 5 else "offline-fixture"),
        coverage="phase1_continuation", freshness="current",
        detail=json.dumps(output_detail, sort_keys=True),
        revision_hash=source["revision_hash"], require_current_revision=True,
        idempotency_key="reject-phase1-output")
    if version == 5:
        with pytest.raises(OutcomeTransitionError, match="native dispatch receipt"):
            store.finish_attempt(
                source["intent_id"], attempt["attempt_id"], "succeeded",
                evidence_refs=[output_record["evidence_ref"]],
                idempotency_key="reject-phase1-generic-finish")
    resumption._finish_study_attempt(
        store, source["intent_id"], attempt["attempt_id"], "succeeded",
        output_record["evidence_ref"], digest, idempotency_key="reject-phase1-finish")
    prompt_bytes = (package["package_dir"] / "case-a-phase1-prompt.txt").read_bytes()
    rubric_bytes = (package["package_dir"] / "case-a-phase1-rubric.json").read_bytes()
    rubric = json.loads(rubric_bytes)
    report_bytes = b"Reviewer found required Phase 1 work missing.\n"
    review = {
        "schema_version": "1.0", "case_token": "CASE_A",
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "output_sha256": digest,
        "source_revision_id_sha256": source["revision_hash"],
        "reviewer": "independent fixture reviewer",
        "reviewer_type": "independent_human", "verdict": "rejected",
        "criteria": [{"criterion_id": row["criterion_id"], "verdict": "fail",
                       "evidence": "required work is absent"}
                      for row in rubric["criteria"]],
        "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    review_file = root / "rejected-review.json"
    report_file = root / "rejected-review.txt"
    review_file.write_text(json.dumps(review), encoding="utf-8")
    report_file.write_bytes(report_bytes)
    result = resumption.record_v4_phase1_review(
        root=root, registration_evidence_ref=registration_ref,
        case_token="CASE_A", phase1_attempt_id=attempt["attempt_id"],
        output_evidence_ref=output_record["evidence_ref"],
        review_file=review_file, report_file=report_file,
        actor="independent fixture reviewer", idempotency_key="reject-review",
        protocol_version=version)
    assert result["pair_skip"]
    state = store.materialize()
    arms = [row for row in registration["planned_works"]
            if row["case_token"] == "CASE_A" and row["phase"] == "phase2"]
    assert all(state.work[row["work_id"]].state == "skipped" for row in arms)
    assert not any(attempt.work_id in {row["work_id"] for row in arms}
                   for attempt in state.attempts.values())


def test_v4_phase1_duplicate_start_never_constructs_or_dispatches_driver(
        tmp_path, monkeypatch):
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A")
    _, _, _, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex=seed)
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    driver_calls = []
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: driver_calls.append((args, kwargs)))
    monkeypatch.setattr(OutcomeStore, "start_attempt",
                        lambda self, *args, **kwargs: {
                            "duplicate": True, "attempt_id": "prior-attempt"})
    with pytest.raises(ValueError, match="duplicate v4 Phase 1 invocation"):
        resumption.run_v4_phase1(
            root=tmp_path / "project",
            registration_ref=committed["registration_evidence_ref"],
            case_token="CASE_A", log_dir=tmp_path / "unused-logs", live=True,
            approval_reference="session-user-authorization")
    assert not driver_calls


def test_v4_phase2_duplicate_start_never_constructs_or_dispatches_driver(
        tmp_path, monkeypatch):
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: _TextDriver())
    seed = next(f"{value:064x}" for value in range(1000)
                if resumption.v4_randomization_draws(f"{value:064x}")["case_order"][0]
                == "CASE_A"
                and resumption.v4_randomization_draws(f"{value:064x}")[
                    "condition_order_by_case"]["CASE_A"][0] == "baseline")
    root = tmp_path / "project"
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex=seed)
    _, _, _, _, binding = _accept_v4_case_a_phase1(
        root, store, package, registration, committed["registration_evidence_ref"])
    binding_ref = binding["runtime_binding_evidence_ref"]
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    driver_calls = []
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *args, **kwargs: driver_calls.append((args, kwargs)))
    monkeypatch.setattr(OutcomeStore, "start_attempt",
                        lambda self, *args, **kwargs: {
                            "duplicate": True, "attempt_id": "prior-attempt"})
    with pytest.raises(ValueError, match="duplicate v4 Phase 2 invocation"):
        resumption.run_v4_phase2_condition(
            root=root, registration_ref=committed["registration_evidence_ref"],
            runtime_binding_ref=binding_ref, case_token="CASE_A",
            condition="baseline", log_dir=tmp_path / "unused-phase2-logs",
            live=True, approval_reference="session-user-authorization")
    assert not driver_calls


def test_v5_package_and_cli_preview_have_separate_pins(capsys):
    from ozagia.core.outcomes.study_protocol_v4 import study_protocol

    old = resumption.validate_v4_package()
    new = resumption.validate_v4_package(protocol_version=5)
    assert old["manifest_sha256"] == resumption.V4_PACKAGE_MANIFEST_SHA256
    assert new["manifest_sha256"] == study_protocol(5).manifest_sha256
    assert old["artifact_count"] == 29
    # v5 adds the shared derivations.md that its rubrics pin.
    assert new["artifact_count"] == 30
    assert old["settings"]["call_ceiling"]["completion_tokens"] == 12288
    assert new["settings"]["call_ceiling"]["completion_tokens"] == 49152
    old_prompt = (old["package_dir"] / "case-b-phase1-prompt.txt").read_bytes()
    new_prompt = (new["package_dir"] / "case-b-phase1-prompt.txt").read_bytes()
    assert b"PLATEAU (velocity and interval)" in old_prompt
    assert b"velocity, time interval, and duration as three explicit fields" in new_prompt
    rubric = json.loads((new["package_dir"] / "case-b-phase1-rubric.json").read_bytes())
    assert rubric["prompt_sha256"] == hashlib.sha256(new_prompt).hexdigest()
    plateau = next(row for row in rubric["criteria"] if row["criterion_id"] == "b3_plateau")
    assert plateau["required_fields"] == ["velocity aT", "time interval [T,5T]", "duration 4T"]
    assert "explicitly stated" in plateau["pass_rule"]
    for version, maximum, prompt in ((4, 2048, old_prompt), (5, 8192, new_prompt)):
        assert resumption.main([
            f"preview-v{version}-request", "--case", "CASE_B", "--phase", "phase1",
            "--endpoint", "http://127.0.0.1:18020/v1/chat/completions",
        ]) == 0
        preview = json.loads(capsys.readouterr().out)
        assert preview["envelope"]["max_completion_tokens"] == maximum
        assert preview["envelope"]["messages"][1]["content"].encode() == prompt


def test_v5_registration_replay_binds_phase1_request_hashes_to_artifact(tmp_path):
    from ozagia.core.outcomes import records
    from ozagia.core.outcomes.errors import OutcomeIntegrityError
    from ozagia.core.outcomes.state import replay_records

    _, store, registration, _ = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="b" * 64, protocol_version=5)
    valid = store.materialize()
    assert valid.study_registrations[registration["study_id"]].payload[
        "registration"]["protocol_version"] == 5

    rows = list(valid.records)
    commit_index = next(index for index, item in enumerate(rows)
                        if item.event == records.STUDY_REGISTRATION_COMMITTED)
    commit = rows[commit_index]
    payload = dict(commit.payload)
    altered = json.loads(json.dumps(payload["registration"]))
    altered["phase1_request_hashes"]["CASE_A"]["request_body_sha256"] = "f" * 64
    payload["registration"] = altered
    forged = records.make_record(
        seq=commit.seq, event=commit.event, intent_id=commit.intent_id,
        actor=commit.actor, timestamp=commit.timestamp, payload=payload,
        prev_hash=commit.prev_hash, idempotency_key=commit.idempotency_key,
        correlation_id=commit.correlation_id, causation_id=commit.causation_id)
    with pytest.raises(OutcomeIntegrityError, match="identity or artifact pin differs"):
        replay_records([*rows[:commit_index], forged])


def test_v5_live_dispatch_requires_explicit_authority_and_generic_claims_cannot_bypass(tmp_path, monkeypatch, capsys):
    root = tmp_path / "project"
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="6" * 64, protocol_version=5)
    registration_ref = committed["registration_evidence_ref"]
    first = registration["case_order"][0]
    row = next(row for row in registration["planned_works"]
               if row["case_token"] == first and row["phase"] == "phase1")
    cursor = store.materialize().records[-1].seq
    args = ["--root", str(root), "--registration-ref", registration_ref,
            "--case", first, "--log-dir", str(tmp_path / "forbidden"),
            "--approval-reference", "synthetic approval", "--live"]
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.setattr(resumption, "make_driver",
                        lambda *a, **k: pytest.fail("driver must not be created"))
    with pytest.raises(resumption.LiveRunNotApproved, match="--live"):
        resumption._require_v4_live_authority(
            live=False, approval_reference="synthetic approval", protocol_version=5)
    monkeypatch.delenv(resumption.LIVE_ENV)
    with pytest.raises(resumption.LiveRunNotApproved, match="OZAGIA_EVAL_LIVE=1"):
        resumption._require_v4_live_authority(
            live=True, approval_reference="synthetic approval", protocol_version=5)
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    with pytest.raises(resumption.LiveRunNotApproved, match="approving person's recorded reference"):
        resumption._require_v4_live_authority(
            live=True, approval_reference="", protocol_version=5)
    resumption._require_v4_live_authority(
        live=True, approval_reference="synthetic approval", protocol_version=5)
    assert resumption.main(["dispatch-v4-phase1", *args]) == 2
    assert "different protocol version" in capsys.readouterr().err
    intent, work = row["intent_id"], row["work_id"]
    with pytest.raises(OutcomeTransitionError, match="atomic study claim"):
        store.start_attempt(intent, work)
    with pytest.raises(OutcomeTransitionError, match="atomic start claim"):
        store.queue_attempt(intent, work)
    with pytest.raises(OutcomeTransitionError, match="versioned lifecycle"):
        store.transition_work(intent, work, "running")
    bad_registration = {**registration, "call_ceiling": {
        **registration["call_ceiling"], "completion_tokens": 49153}}
    with pytest.raises(ValueError, match="runtime settings differ"):
        store.commit_study_registration(bad_registration, approval_reference="synthetic approval")
    state = store.materialize()
    assert state.records[-1].seq == cursor
    assert not state.attempts
    assert not (tmp_path / "forbidden").exists()


def test_v5_registration_cli_bounds_input_before_json_parse(tmp_path, capsys):
    registration_file = tmp_path / "oversized-registration.json"
    registration_file.write_bytes(b" " * (resumption.MAX_OUTPUT_BYTES + 1))
    result = resumption.main([
        "commit-v5-registration", "--root", str(tmp_path / "project"),
        "--registration-file", str(registration_file),
        "--approval-reference", "fixture approval"])
    assert result == 2
    assert "not a bounded regular file" in capsys.readouterr().err


@pytest.mark.parametrize("input_kind", ["continuation", "work_roles"])
def test_v5_cli_bounds_preview_and_registration_inputs(tmp_path, capsys, input_kind):
    source = tmp_path / f"oversized-{input_kind}.json"
    source.write_bytes(b" " * (resumption.MAX_OUTPUT_BYTES + 1))
    if input_kind == "continuation":
        args = ["preview-v5-request", "--case", "CASE_A",
                "--phase", "phase2-baseline", "--continuation-file", str(source),
                "--endpoint", "http://127.0.0.1:18020/v1/chat/completions"]
    else:
        root = tmp_path / "project"
        root.mkdir()
        args = ["prepare-v5-registration", "--root", str(root),
                "--study-id", "study", "--registration-intent", "owner",
                "--seed-hex", "a" * 64, "--endpoint",
                "http://127.0.0.1:18020/v1/chat/completions",
                "--work-roles-json", str(source)]
    assert resumption.main(args) == 2
    assert "not a bounded regular file" in capsys.readouterr().err


def test_v5_failed_session_skips_symlink_and_oversized_logs(tmp_path, monkeypatch):
    store = OutcomeStore(tmp_path)
    fake_state = SimpleNamespace(
        attempts={"attempt": SimpleNamespace(work_id="work")},
        work={"work": SimpleNamespace(details={"study_protocol_version": 5})})
    monkeypatch.setattr(store, "materialize", lambda: fake_state)
    recorded = {}

    def record_evidence(_intent, **kwargs):
        recorded.update(kwargs)
        return {"evidence_ref": "failure-evidence"}

    monkeypatch.setattr(store, "record_evidence", record_evidence)
    monkeypatch.setattr(store, "finish_attempt", lambda *args, **kwargs: None)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    target = tmp_path / "transcript-target"
    target.write_text("private transcript", encoding="utf-8")
    (log_dir / "transcript.jsonl").symlink_to(target)
    (log_dir / "summary.json").write_bytes(
        b"x" * (resumption.MAX_OUTPUT_BYTES + 1))
    resumption._failed_session(
        store, "intent", "attempt", "work", log_dir,
        {"stopped": "error", "driver_error": "fixture"}, "a" * 64)
    assert recorded["refs"] == []


def test_v5_package_artifact_reader_caps_static_files(tmp_path):
    package = tmp_path / "package"
    package.mkdir()
    (package / "worker-system.txt").write_bytes(
        b"x" * (resumption.MAX_V5_PACKAGE_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="not a bounded regular file"):
        resumption._read_package_artifact(package, "worker-system.txt", 5)


def test_v5_protocol_package_reader_rejects_symlink_and_oversize(tmp_path):
    from ozagia.core.outcomes import study_protocol_v4

    package = tmp_path / "package"
    package.mkdir()
    target = tmp_path / "target.txt"
    target.write_text("prompt", encoding="utf-8")
    link = package / "worker-system.txt"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="missing or unsafe"):
        study_protocol_v4._protocol_read(link, 5)
    oversized = package / "oversized.bin"
    oversized.write_bytes(b"x" * (study_protocol_v4.V5_PACKAGE_FILE_MAX_BYTES + 1))
    with pytest.raises(ValueError, match="bounded regular file"):
        study_protocol_v4._protocol_read(oversized, 5)
    assert study_protocol_v4._protocol_read(link, 4) == b"prompt"


@pytest.mark.parametrize("claim_change", [
    "claim_removed", "fake_commit", "foreign_binding", "request_hash_mismatch"])
def test_v5_replay_rejects_unbound_or_generic_claim(tmp_path, claim_change):
    _, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="9" * 64, protocol_version=5)
    case = registration["case_order"][0]
    row = next(row for row in registration["planned_works"]
               if row["case_token"] == case and row["phase"] == "phase1")
    claim = {"registration_evidence_ref": committed["registration_evidence_ref"],
             "phase": "phase1", "case_token": case,
             "condition": "source", "runtime_binding_evidence_ref": None}
    store.start_attempt(row["intent_id"], row["work_id"], study_claim=claim,
                        idempotency_key="canonical-v5-claim")
    *prefix, attempt_start = store.materialize().records
    payload = json.loads(json.dumps(attempt_start.payload))
    if claim_change == "claim_removed":
        del payload["study_claim"]
    elif claim_change == "fake_commit":
        payload["study_claim"]["registration_evidence_ref"] = "forged-commit"
    elif claim_change == "foreign_binding":
        payload["study_claim"]["runtime_binding_evidence_ref"] = "foreign-binding"
    else:
        payload["study_request"]["request_body_sha256"] = "f" * 64
    forged = outcome_records.make_record(
        seq=attempt_start.seq, event=attempt_start.event,
        intent_id=attempt_start.intent_id, actor=attempt_start.actor,
        timestamp=attempt_start.timestamp, payload=payload,
        idempotency_key=attempt_start.idempotency_key, prev_hash=prefix[-1].record_hash)
    with pytest.raises((OutcomeIntegrityError, OutcomeTransitionError),
                       match="claim|request hash"):
        outcome_state.replay_records([*prefix, forged])


@pytest.mark.parametrize("artifact_state", ["oversized", "symlink"])
def test_v5_registration_load_rejects_unbounded_or_linked_artifact(
        tmp_path, artifact_state):
    package, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="a" * 64, protocol_version=5)
    registration_event = store.materialize().evidence[
        committed["registration_evidence_ref"]]
    artifact_digest = json.loads(registration_event.payload["detail"])[
        "registration_artifact_sha256"]
    artifact = store.directory / f"study/sha256/{artifact_digest}"
    if artifact_state == "oversized":
        artifact.write_bytes(b"x" * (resumption.MAX_OUTPUT_BYTES + 1))
        error = "exceeds its byte limit"
    else:
        target = tmp_path / "linked-registration.json"
        target.write_bytes(artifact.read_bytes())
        artifact.unlink()
        artifact.symlink_to(target)
        error = "artifact is missing"
    with pytest.raises(ValueError, match=error):
        resumption.load_v4_registration(
            store, registration_evidence_ref=committed["registration_evidence_ref"],
            package=package)
    if artifact_state == "oversized":
        with pytest.raises(OutcomeIntegrityError, match="oversized"):
            store.commit_study_registration(
                registration, approval_reference="test-fixture")


def test_v5_runtime_binding_commit_bounds_registration_artifact_read(tmp_path):
    _, store, registration, committed = _prepare_separate_v4_registration(
        tmp_path / "project", seed_hex="b" * 64, protocol_version=5)
    event = store.materialize().evidence[committed["registration_evidence_ref"]]
    digest = json.loads(event.payload["detail"])["registration_artifact_sha256"]
    artifact = store.directory / f"study/sha256/{digest}"
    artifact.write_bytes(b"x" * (resumption.MAX_OUTPUT_BYTES + 1))
    case = registration["case_order"][0]
    binding = {"case_token": case,
               "static_manifest_sha256": registration["static_manifest_sha256"],
               "source_revision_id_sha256": "c" * 64}
    rows = {row["condition"]: {
        "intent_id": row["intent_id"], "work_id": row["work_id"],
        "revision_hash": row["revision_hash"]}
        for row in registration["planned_works"]
        if row["case_token"] == case and row["phase"] == "phase2"}
    with pytest.raises(OutcomeIntegrityError, match="malformed"):
        store.commit_study_runtime_binding(
            binding, phase1_attempt_id="phase1-attempt",
            phase1_output_evidence_ref="phase1-output",
            phase1_review_evidence_ref="phase1-review",
            registration_evidence_ref=committed["registration_evidence_ref"],
            study_id=registration["study_id"],
            registration_intent_id=registration["registration_intent_id"],
            case_work_bindings=rows)


@pytest.mark.parametrize("artifact_kind", ["manifest", "archive"])
def test_packet_release_existing_artifact_read_is_size_bounded(tmp_path, artifact_kind):
    root = tmp_path / artifact_kind
    root.mkdir()
    store = OutcomeStore(root)
    manifest_bytes = b"{}"
    target_bytes = manifest_bytes if artifact_kind == "manifest" else b"zip"
    digest = hashlib.sha256(target_bytes).hexdigest()
    ref = f"study/sha256/{digest}"
    path = store.directory / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * (len(target_bytes) + 1))
    with pytest.raises(OutcomeIntegrityError, match="oversized"):
        store.commit_study_packet_release(
            registration_ref="missing-registration", case_token="CASE_A",
            manifest_bytes=manifest_bytes,
            archive_bytes=(None if artifact_kind == "manifest" else target_bytes),
            controller_outcomes={"schema_version": "1.0"})


def test_runtime_binding_existing_artifact_read_is_size_bounded(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    store = OutcomeStore(root)
    binding = {"case_token": "CASE_A",
               "static_manifest_sha256": "a" * 64,
               "source_revision_id_sha256": "b" * 64}
    binding_bytes = json.dumps(binding, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode()
    digest = hashlib.sha256(binding_bytes).hexdigest()
    artifact = store.directory / f"study/sha256/{digest}"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_bytes(b"x" * (len(binding_bytes) + 1))
    rows = {condition: {"intent_id": f"{condition}-intent",
                        "work_id": f"{condition}-work",
                        "revision_hash": "c" * 64}
            for condition in ("baseline", "expertise")}
    with pytest.raises(OutcomeIntegrityError, match="oversized"):
        store.commit_study_runtime_binding(
            binding, phase1_attempt_id="phase1-attempt",
            phase1_output_evidence_ref="phase1-output",
            phase1_review_evidence_ref="phase1-review",
            registration_evidence_ref="registration-event", study_id="study",
            registration_intent_id="owner", case_work_bindings=rows)


def _v5_intercept_http(monkeypatch):
    """Exercise NativeDriver through its exact HTTP request without a socket."""
    from ozagia.core.outcomes import study_protocol_v4

    v5 = study_protocol_v4.study_protocol(5)
    monkeypatch.setitem(study_protocol_v4._PROTOCOLS, 5,
                        replace(v5, live_dispatch_allowed=True))
    monkeypatch.setenv(resumption.LIVE_ENV, "1")
    monkeypatch.delenv("OZAGIA_NATIVE_API_KEY_FILE", raising=False)
    monkeypatch.delenv("OZAGIA_NATIVE_API_KEY_ENV", raising=False)
    pending = []
    sent = []

    def opener(*handlers):
        assert any(isinstance(h, native._NoRedirects) for h in handlers)
        assert any(isinstance(h, native.urllib.request.ProxyHandler) and not h.proxies
                   for h in handlers)

        def open_request(request, *, timeout):
            url = "http://127.0.0.1:18020/v1"
            assert request.get_header("Authorization") is None
            if request.get_method() == "GET":
                assert request.full_url == url + "/models"
                return BytesIO(b'{"data":[{"id":"qwen4-35b-a3b"}]}')
            assert request.full_url == url + "/chat/completions"
            assert 0 < timeout <= 300
            assert request.get_method() == "POST"
            assert pending, "unexpected completion or retry"
            expected, response = pending.pop(0)
            assert request.data == expected
            sent.append(request.data)
            return BytesIO(json.dumps(response).encode())

        return SimpleNamespace(open=open_request)

    monkeypatch.setattr(native.urllib.request, "build_opener", opener)
    monkeypatch.setattr(native.urllib.request, "urlopen",
                        lambda *a, **k: pytest.fail("unbounded HTTP is forbidden"))
    return pending, sent


def _v5_expected_transport(system: bytes, user: bytes) -> bytes:
    return json.dumps({
        "model": "qwen4-35b-a3b",
        "messages": [{"role": "system", "content": system.decode()},
                     {"role": "user", "content": user.decode()}],
        "max_tokens": 8192, "stream": False, "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()


def _v5_response(raw: bytes, *, finish_reason: str = "stop") -> dict:
    return {"choices": [{"message": {"content": raw.decode()}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 128,
                      "completion_tokens": 8192 if finish_reason == "length" else 28}}


def _v5_review_and_bind(root, registration, ref, case, result, raw):
    case_slug = case[-1].lower()
    package_dir = root / "docs/results/intent_to_outcomes_stage3_v5"
    prompt = (package_dir / f"case-{case_slug}-phase1-prompt.txt").read_bytes()
    rubric_bytes = (package_dir / f"case-{case_slug}-phase1-rubric.json").read_bytes()
    rubric = json.loads(rubric_bytes)
    row = next(row for row in registration["planned_works"]
               if row["case_token"] == case and row["phase"] == "phase1")
    report = b"Synthetic reviewer fixture for testing exact Phase 1 bindings. \n"
    review = {
        "schema_version": "1.0", "case_token": case,
        "prompt_sha256": hashlib.sha256(prompt).hexdigest(),
        "rubric_sha256": hashlib.sha256(rubric_bytes).hexdigest(),
        "output_sha256": hashlib.sha256(raw).hexdigest(),
        "source_revision_id_sha256": row["revision_hash"],
        "reviewer": "synthetic independent reviewer", "reviewer_type": "independent_agent",
        "verdict": "passed",
        "criteria": [{"criterion_id": item["criterion_id"], "verdict": "pass",
                      "evidence": "Synthetic acceptance evidence."} for item in rubric["criteria"]],
        "report_sha256": hashlib.sha256(report).hexdigest(),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    review_file = root / f"review-{case_slug}.json"
    report_file = root / f"review-{case_slug}.txt"
    review_file.write_text(json.dumps(review), encoding="utf-8")
    report_file.write_bytes(report)
    reviewed = resumption.record_v4_phase1_review(
        root=root, registration_evidence_ref=ref, case_token=case,
        phase1_attempt_id=result["attempt_id"], output_evidence_ref=result["output_evidence_ref"],
        review_file=review_file, report_file=report_file, actor=review["reviewer"],
        idempotency_key=f"v5-review-{case}", protocol_version=5)
    binding = resumption.commit_v4_runtime_binding(
        root=root, registration_evidence_ref=ref, case_token=case,
        phase1_attempt_id=result["attempt_id"], output_evidence_ref=result["output_evidence_ref"],
        review_evidence_ref=reviewed["evidence_ref"], idempotency_key=f"v5-binding-{case}",
        protocol_version=5)
    return binding["runtime_binding_evidence_ref"]


def test_v5_phase2_replay_rejects_co_mutated_binding_and_attempt(tmp_path, monkeypatch):
    root = tmp_path / "project"
    pending, sent = _v5_intercept_http(monkeypatch)
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="8" * 64, protocol_version=5)
    ref = committed["registration_evidence_ref"]
    case = registration["case_order"][0]
    condition = registration["condition_order_by_case"][case][0]
    _activate_v4_case_a_expertise(store, registration, case_token=case)
    raw = b"Saved Phase 1 continuation.\n"
    prompt = (package["package_dir"] / f"case-{case[-1].lower()}-phase1-prompt.txt").read_bytes()
    pending.append((_v5_expected_transport(package["system_prompt"], prompt), _v5_response(raw)))
    source = resumption.run_v4_phase1(
        root=root, registration_ref=ref, case_token=case, log_dir=tmp_path / "phase1",
        live=True, approval_reference="synthetic fixture", protocol_version=5)
    binding_ref = _v5_review_and_bind(root, registration, ref, case, source, raw)
    row = next(row for row in registration["planned_works"]
               if row["case_token"] == case and row["condition"] == condition)
    claim = {"registration_evidence_ref": ref, "phase": "phase2", "case_token": case,
             "condition": condition, "runtime_binding_evidence_ref": binding_ref}
    store.start_attempt(
        row["intent_id"], row["work_id"], study_claim=claim,
        expertise_ids=["resume-canonical-state"] if condition == "expertise" else [])
    *prefix, binding, start = store.materialize().records
    assert binding.record_id == binding_ref
    assert binding.event == outcome_records.STUDY_RUNTIME_BINDING_COMMITTED
    assert len(sent) == 1 and not pending
    payload = json.loads(json.dumps(binding.payload))
    detail = json.loads(payload["detail"])
    artifact = store.directory / detail["runtime_binding_ref"]
    assert artifact.read_bytes() == json.dumps(
        payload["runtime_binding"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode()
    artifact.unlink()
    assert store.materialize().records[-1] == start

    for change in ("detail", "embedded_artifact", "generic_evidence"):
        payload = json.loads(json.dumps(binding.payload))
        detail = json.loads(payload["detail"])
        forged_hash = "e" * 64
        detail["phase2_request_hashes"][condition]["request_body_sha256"] = forged_hash
        payload["detail"] = json.dumps(detail, sort_keys=True, separators=(",", ":"))
        event = binding.event
        if change == "embedded_artifact":
            payload["runtime_binding"][f"{condition}_canonical_request_body_sha256"] = forged_hash
        elif change == "generic_evidence":
            event = outcome_records.EVIDENCE_RECORDED
            payload["schema"] = outcome_records.EVIDENCE_SCHEMA
            del payload["runtime_binding"]
        payload["request_hash"] = outcome_records.request_hash(event, binding.intent_id, {
            "intent_id": binding.intent_id, "study_id": registration["study_id"], "case_token": case,
            "runtime_binding_sha256": detail["runtime_binding_sha256"], "detail": payload["detail"]})
        forged_binding = outcome_records.make_record(
            seq=binding.seq, event=event, intent_id=binding.intent_id, actor=binding.actor,
            timestamp=binding.timestamp, payload=payload, idempotency_key=binding.idempotency_key,
            prev_hash=prefix[-1].record_hash)
        start_payload = json.loads(json.dumps(start.payload))
        start_payload["study_claim"]["runtime_binding_evidence_ref"] = forged_binding.record_id
        start_payload["study_request"]["request_body_sha256"] = forged_hash
        start_payload["request_hash"] = outcome_records.request_hash(start.event, start.intent_id, {
            "intent_id": start.intent_id, "work_id": row["work_id"],
            "attempt_id": start_payload["attempt_id"], "worker_ref": None,
            "assignment_ref": None, "baseline_ref": None, "lease_generation": None,
            "lease_ref": None, "expertise_ids": (
                ["resume-canonical-state"] if condition == "expertise" else []),
            "study_claim": start_payload["study_claim"]})
        forged_start = outcome_records.make_record(
            seq=start.seq, event=start.event, intent_id=start.intent_id, actor=start.actor,
            timestamp=start.timestamp, payload=start_payload, idempotency_key=start.idempotency_key,
            prev_hash=forged_binding.record_hash)
        with pytest.raises((OutcomeIntegrityError, OutcomeTransitionError), match={
            "detail": "request hash pins differ from its artifact",
            "embedded_artifact": "artifact digest or reference differs",
            "generic_evidence": "requires the current source and runtime binding",
        }[change]):
            outcome_state.replay_records([*prefix, forged_binding.to_dict(), forged_start.to_dict()])


def _v5_score_packet(root, packet, *, monkeypatch=None):
    manifest_path = Path(packet["packet_manifest"])
    manifest = json.loads(manifest_path.read_bytes())
    with zipfile.ZipFile(packet["scorer_zip"]) as scorer_zip:
        assert all("condition" not in name for name in scorer_zip.namelist())
        scorer_zip.extractall(manifest_path.parent)
    rubric_path = manifest_path.parent / manifest["rubric_file"]
    rubric = json.loads(rubric_path.read_bytes())
    for answer in manifest["answers"]:
        label = answer["blinded_label"]
        report_path = manifest_path.parent / f"score-report-{label}.txt"
        report_bytes = b"Synthetic scoring fixture exercised all rubric criteria.\n"
        report_path.write_bytes(report_bytes)
        score = {
            "schema_version": "1.0", "case_token": packet["case_token"],
            "blinded_label": label, "answer_sha256": answer["answer_sha256"],
            "rubric_sha256": manifest["rubric_sha256"],
            "criteria": [{"criterion_id": criterion["criterion_id"], "points_awarded": 1,
                          "finding": "Synthetic passing finding."} for criterion in rubric["criteria"]],
            "continuation_use": {"finding": "supported", "evidence": "Synthetic working.",
                                 "excluded_from_numeric_total": True},
            "total_awarded": rubric["total_points"], "max_points": rubric["total_points"],
            "passed": True, "mandatory_completeness_gate_passed": True,
            "treatment_inference_limits": "Synthetic fixture.",
            "scorer": "independent fixture scorer",
            "report_sha256": hashlib.sha256(report_bytes).hexdigest(),
        }
        score_path = manifest_path.parent / f"score-{label}.json"
        score_path.write_text(json.dumps(score), encoding="utf-8")
        if monkeypatch is not None:
            original_read_bytes = Path.read_bytes

            def reject_score_reread(path):
                if path == score_path:
                    raise AssertionError("score path must not be reopened after bounded read")
                return original_read_bytes(path)

            monkeypatch.setattr(Path, "read_bytes", reject_score_reread)
        resumption.record_v4_score(
            root=root, score_file=score_path, answer_file=manifest_path.parent / answer["answer_file"],
            rubric_file=rubric_path, report_file=report_path, packet_manifest_file=manifest_path,
            packet_release_ref=packet["packet_release_ref"],
            idempotency_key=f"v5-score-{packet['case_token']}-{label}", protocol_version=5)
        if monkeypatch is not None:
            monkeypatch.setattr(Path, "read_bytes", original_read_bytes)


def test_v5_six_exact_calls_through_native_transport_and_scoring(tmp_path, monkeypatch):
    from ozagia.core.outcomes import store as outcome_store

    original_study_artifact = outcome_store._study_artifact
    original_resumption_artifact = resumption._v4_read_artifact

    def require_bounded_study_artifact(store, ref, digest, *, max_bytes=None):
        assert max_bytes is not None, f"unbounded v5 study artifact read: {ref}"
        return original_study_artifact(store, ref, digest, max_bytes=max_bytes)

    def require_bounded_resumption_artifact(store, digest, refs, *, max_bytes=None):
        assert max_bytes is not None, f"unbounded v5 resumption artifact read: {digest}"
        return original_resumption_artifact(store, digest, refs, max_bytes=max_bytes)

    monkeypatch.setattr(outcome_store, "_study_artifact", require_bounded_study_artifact)
    monkeypatch.setattr(resumption, "_v4_read_artifact", require_bounded_resumption_artifact)
    root = tmp_path / "project"
    pending, sent = _v5_intercept_http(monkeypatch)
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="7" * 64, protocol_version=5)
    ref = committed["registration_evidence_ref"]
    assert {tuple(order) for order in registration["condition_order_by_case"].values()} == {
        ("baseline", "expertise"), ("expertise", "baseline")}
    state = store.materialize()
    assert state.study_registrations[registration["study_id"]].payload["method"] == (
        "stage3_v5_registration_commit")
    package_dir = package["package_dir"]
    system = (package_dir / "worker-system.txt").read_bytes()
    from ozagia.core.outcomes.study_protocol_v4 import build_request
    for case in ("CASE_A", "CASE_B"):
        prompt = (package_dir / f"case-{case[-1].lower()}-phase1-prompt.txt").read_bytes()
        _, envelope, body = build_request(
            5, endpoint=registration["endpoint"], system=system, user=prompt)
        assert registration["phase1_request_hashes"][case] == {
            "request_envelope_sha256": hashlib.sha256(envelope).hexdigest(),
            "request_body_sha256": hashlib.sha256(body).hexdigest(),
        }
    template = (package_dir / "return-card.template.txt").read_bytes()
    expertise = package["procedure_path"].read_bytes()
    packet_dir = tmp_path / "packets"
    with pytest.raises(ValueError, match="embargoed"):
        resumption.make_v4_blind_packets(
            root=root, registration_ref=ref, output_dir=packet_dir, protocol_version=5)
    for case in registration["case_order"]:
        slug = case[-1].lower()
        _activate_v4_case_a_expertise(store, registration, case_token=case)
        raw = f"\n  Saved {case} fixture: a×T\n\n".encode()
        phase1 = (package_dir / f"case-{slug}-phase1-prompt.txt").read_bytes()
        pending.append((_v5_expected_transport(system, phase1), _v5_response(raw)))
        source = resumption.run_v4_phase1(
            root=root, registration_ref=ref, case_token=case, log_dir=tmp_path / f"{slug}-phase1",
            live=True, approval_reference="synthetic fixture", protocol_version=5)
        assert source["outcome"] == "succeeded"
        binding = _v5_review_and_bind(root, registration, ref, case, source, raw)
        binding_evidence = store.materialize().evidence[binding]
        binding_detail = json.loads(binding_evidence.payload["detail"])
        assert set(binding_detail["phase2_request_hashes"]) == {
            "baseline", "expertise"}
        assert all(set(pins) == {
            "request_envelope_sha256", "request_body_sha256"}
                   for pins in binding_detail["phase2_request_hashes"].values())
        order = registration["condition_order_by_case"][case]
        options = dict(root=root, registration_ref=ref, runtime_binding_ref=binding,
                       case_token=case, live=True, approval_reference="synthetic fixture",
                       protocol_version=5)
        with pytest.raises(OutcomeTransitionError, match="successful first arm"):
            resumption.run_v4_phase2_condition(
                condition=order[1], log_dir=tmp_path / "out-of-order", **options)
        phase2 = (package_dir / f"case-{slug}-phase2-prompt.txt").read_bytes()
        card = template.replace(b"{{CASE_TOKEN}}", case.encode("ascii"))
        for condition in order:
            user = card + b"\n" + phase2 + b"\n" + raw
            if condition == "expertise":
                user += b"\n" + expertise
            answer = f" Answer fixture for {case} {condition}. \n".encode()
            expected = _v5_expected_transport(system, user)
            pending.append((expected, _v5_response(answer)))
            arm = resumption.run_v4_phase2_condition(
                condition=condition, log_dir=tmp_path / f"{slug}-{condition}", **options)
            assert arm["outcome"] == "succeeded"
            evidence = store.materialize().evidence[arm["output_evidence_ref"]]
            assert evidence.payload["method"] == "stage3_v5_tools_off_transport"
            assert json.loads(evidence.payload["detail"])["request_body_sha256"] == (
                hashlib.sha256(expected).hexdigest())
    assert not pending and len(sent) == 6
    assert sum(json.loads(body)["max_tokens"] for body in sent) == (
        registration["call_ceiling"]["completion_tokens"])
    original_read_bytes = Path.read_bytes

    def reject_zip_path_read(path):
        if path.suffix == ".zip":
            raise AssertionError("generated scorer ZIP must be read through bounded no-follow I/O")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", reject_zip_path_read)
    packets = resumption.make_v4_blind_packets(
        root=root, registration_ref=ref, output_dir=packet_dir, protocol_version=5)
    monkeypatch.setattr(Path, "read_bytes", original_read_bytes)
    key_path = tmp_path / "held-key.json"
    with pytest.raises(ValueError, match="every answer has a score"):
        resumption.make_v4_condition_key(
            root=root, registration_ref=ref, output_file=key_path, protocol_version=5)
    assert not key_path.exists()
    for packet in packets["cases"]:
        assert packet["answer_count"] == 2
        _v5_score_packet(root, packet, monkeypatch=monkeypatch)
    key = resumption.make_v4_condition_key(
        root=root, registration_ref=ref, output_file=key_path, protocol_version=5)
    assert key["entries"] == 4
    replay = OutcomeStore(root).materialize()
    assert len(replay.study_scores) == 4
    assert len(replay.attempts) == 6
    assert all(item.state == "completed" for item in replay.work.values())


def test_v5_terminal_dispatch_failures_skip_and_never_retry(tmp_path, monkeypatch):
    root = tmp_path / "project"
    pending, sent = _v5_intercept_http(monkeypatch)
    package, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="8" * 64, protocol_version=5)
    ref = committed["registration_evidence_ref"]
    first, second = registration["case_order"]
    options = dict(root=root, registration_ref=ref, live=True,
                   approval_reference="synthetic fixture", protocol_version=5)
    system = package["system_prompt"]
    package_dir = package["package_dir"]
    for case, succeeds in ((first, False), (second, True)):
        slug = case[-1].lower()
        raw = b"saved continuation\n" if succeeds else b""
        prompt = (package_dir / f"case-{slug}-phase1-prompt.txt").read_bytes()
        pending.append((_v5_expected_transport(system, prompt),
                        _v5_response(raw, finish_reason="stop" if succeeds else "length")))
        result = resumption.run_v4_phase1(
            case_token=case, log_dir=tmp_path / f"{slug}-phase1", **options)
        if not succeeds:
            assert result["outcome"] == "failed"
            evidence = store.materialize().evidence[result["failure_evidence_ref"]]
            assert json.loads(evidence.payload["detail"])["finish_reason"] == "length"
            duplicate = resumption.run_v4_phase1(
                case_token=case, log_dir=tmp_path / "phase1-retry", **options)
            assert duplicate["attempt_id"] == result["attempt_id"]
            continue
        binding = _v5_review_and_bind(root, registration, ref, case, result, raw)
        _activate_v4_case_a_expertise(store, registration, case_token=case)
        arm, successor = registration["condition_order_by_case"][case]
        messages = resumption.build_v4_phase2_user_messages(package, case, raw)
        pending.append((_v5_expected_transport(system, messages[f"{arm}_user_message"]),
                        _v5_response(b"", finish_reason="length")))
        failure = resumption.run_v4_phase2_condition(
            case_token=case, condition=arm, runtime_binding_ref=binding,
            log_dir=tmp_path / "phase2-failure", **options)
        assert failure["outcome"] == "failed"
        duplicate = resumption.run_v4_phase2_condition(
            case_token=case, condition=arm, runtime_binding_ref=binding,
            log_dir=tmp_path / "phase2-retry", **options)
        assert duplicate["attempt_id"] == failure["attempt_id"]
        with pytest.raises(OutcomeTransitionError, match="successful first arm"):
            resumption.run_v4_phase2_condition(
                case_token=case, condition=successor, runtime_binding_ref=binding,
                log_dir=tmp_path / "unexpected-successor", **options)
    assert not pending and len(sent) == 3
    assert not (tmp_path / "phase1-retry").exists()
    assert not (tmp_path / "phase2-retry").exists()
    replay = OutcomeStore(root).materialize()
    assert len(replay.attempts) == 3
    assert sorted(item.state for item in replay.work.values()) == [
        "completed", "failed", "failed", "skipped", "skipped", "skipped"]
    for item in replay.work.values():
        if item.state == "failed":
            with pytest.raises(OutcomeTransitionError, match="cannot be retried"):
                store.retry_work(item.intent_id, item.work_id)
    packet = resumption.make_v4_blind_packets(
        root=root, registration_ref=ref, output_dir=tmp_path / "no-answers", protocol_version=5)
    assert all(case["packet_status"] == "no_answers" for case in packet["cases"])


def test_v5_changed_primary_prompt_closes_without_claim_and_other_case_can_fail(tmp_path, monkeypatch):
    from ozagia.core.outcomes import study_protocol_v4

    root = tmp_path / "project"
    pending, sent = _v5_intercept_http(monkeypatch)
    _, store, registration, committed = _prepare_separate_v4_registration(
        root, seed_hex="a" * 64, protocol_version=5)
    # Point replay's immutable manifest lookup at the same temporary project
    # tree as dispatch, as it would be in the real primary checkout.
    monkeypatch.setattr(study_protocol_v4, "__file__",
                        str(root / "src/ozagia/core/outcomes/study_protocol_v4.py"))
    first, second = registration["case_order"]
    ref = committed["registration_evidence_ref"]
    package = root / "docs/results/intent_to_outcomes_stage3_v5"
    first_prompt = package / f"case-{first[-1].lower()}-phase1-prompt.txt"
    first_prompt.write_bytes(first_prompt.read_bytes() + b"modified\n")
    options = dict(root=root, registration_ref=ref, live=True,
                   approval_reference="synthetic fixture", protocol_version=5)
    result = resumption.run_v4_phase1(
        case_token=first, log_dir=tmp_path / "preclaim", **options)
    assert result["outcome"] == "preclaim_failed_no_attempt"
    assert not store.materialize().attempts
    assert not (tmp_path / "preclaim").exists()
    second_prompt = (package / f"case-{second[-1].lower()}-phase1-prompt.txt").read_bytes()
    pending.append((_v5_expected_transport((package / "worker-system.txt").read_bytes(), second_prompt),
                    _v5_response(b"", finish_reason="length")))
    failure = resumption.run_v4_phase1(
        case_token=second, log_dir=tmp_path / "failure", **options)
    assert failure["outcome"] == "failed"
    assert not pending and len(sent) == 1
    packet = resumption.make_v4_blind_packets(
        root=root, registration_ref=ref, output_dir=tmp_path / "no-answers", protocol_version=5)
    assert all(case["packet_status"] == "no_answers" for case in packet["cases"])



def _require_review_inventory(files) -> None:
    """Skip when the exact-review inventory is not in this checkout.

    The Stage 3 v5 review request and its checksums are kept out of the public
    repository with the study material. The v5 registration replays bind to
    their hashes, so these tests can run only where the owner has them.
    """
    source_root = Path(__file__).resolve().parents[1]
    missing = [name for name in files if not (source_root / name).is_file()]
    if missing:
        pytest.skip(f"withheld Stage 3 review material is not in this checkout: {missing[0]}")
