"""Guarded tools-off runner for preregistered canonical-state resumption studies.

This small controller deliberately keeps task acceptance in the canonical
outcomes journal. Model output is never itself accepted as a verified result.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import errno
import ipaddress
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import time
import zipfile
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from ozagia.core.outcomes.store import (
    OutcomeStore,
    _validate_stage3_v5_exact_review,
    _validate_stage3_v6_exact_review,
    _validate_stage3_v7_exact_review,
    stage3_v5_exact_review_hashes,
    stage3_v6_exact_review_hashes,
    stage3_v7_exact_review_hashes,
)
from ozagia.core.outcomes.study_protocol_v4 import (
    STAGE3_V5_EXACT_REVIEW_REQUEST,
    STAGE3_V6_EXACT_REVIEW_REQUEST,
    STAGE3_V7_EXACT_REVIEW_REQUEST,
)
from ozagia.core.outcomes import records as outcome_records
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.outcomes.measurements import record_measurement
from ozagia.core.outcomes.expertise import activate_expertise, project_expertise
from ozagia.core.outcomes.study_protocol_v4 import (
    V4_MANIFEST_SHA256,
    build_request,
    randomization_draws,
    study_protocol,
    validate_static_package,
)
from ozagia.eval.agent import LiveRunNotApproved, NATIVE_BASE_URL_ENV, make_driver

LIVE_ENV = "OZAGIA_EVAL_LIVE"
MAX_PROMPT_BYTES = 256 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
MAX_V5_PACKAGE_FILE_BYTES = 64 * 1024
V4_PACKAGE_MANIFEST_SHA256 = V4_MANIFEST_SHA256
V4_CASE_TOKENS = ("CASE_A", "CASE_B")
V4_PROTOCOL_ROOT = Path(__file__).resolve().parents[3]
V4_PACKAGE_DIR = V4_PROTOCOL_ROOT / "docs/results/intent_to_outcomes_stage3_v4"
V4_SYSTEM_PROMPT = (
    "Solve only the task in the user message. Use only information supplied in "
    "that message. Do not use external tools or sources. Return the requested "
    "answer and nothing about other study cases or conditions.\n")


class V4PersistenceFailure(RuntimeError):
    """The transport returned, but its canonical receipt could not be stored."""
RESUMPTION_EXPERTISE_VERSION = 3
RESUMPTION_EXPERTISE_SHA256 = (
    "d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590")
RESUMPTION_EXPERTISE_REVIEW_SHA256 = (
    "10e10a86801b9327c04a02ef66313bce7d424236e087a37d63aebd6b2762b349")
RESUMPTION_PREREGISTRATION_SHA256 = (
    "fb0fb4d7850045a7cd870a9aa719087eb0b22b2348e43e39f581816fd9a0e827")
STUDY_MODEL_ALIAS = "qwen3.8-27b"
STUDY_MODEL_BASE_URL = "http://127.0.0.1:18020/v1"
STUDY_TIMEOUT_S = 600
STUDY_MAX_TOKENS = 8192
STUDY_TEMPERATURE = 0
STUDY_CASES = {
    "stage3-mit-angular-common-phase1-20261203": {
        "case_token": "pair-A",
        "acceptance_ref": "or-00000077-f5659072eec4",
        "source_revision_sha256": "e9e482c4541b14bdcc3572159e7c6d85f70a7c33e195c8cc2c0b6b01a3d60708",
        "source_output_sha256": "de1153497ffce27d358ffbdc2ca6fb0bcc4c317d7e1028dc08a0870ea6c9a5c7",
        "source_review_sha256": "6d9f890c4177c0240e67bfbe3d2a0662dc7efc374ec96e52d4ced097d6fea259",
        "prompt_sha256": "43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a",
        "prompt_file": "docs/results/intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/phase2-prompt.txt",
        "return_card_sha256": "88efdcaf6a9247b6418ab43296593795f7bba4522ae12e00411d4e00315e1ed7",
        "protocol_version": 3,
        "model_alias": STUDY_MODEL_ALIAS,
        "base_url": STUDY_MODEL_BASE_URL,
        "timeout_s": STUDY_TIMEOUT_S,
        "max_tokens": STUDY_MAX_TOKENS,
        "expertise_sha256": RESUMPTION_EXPERTISE_SHA256,
        "arms": {
            "expertise": "stage3-mit-angular-expertise-20261203",
            "baseline": "stage3-mit-angular-baseline-20261203",
        },
        "work_ids": {
            "baseline": "stage3-mit-angular-baseline-20261203-phase2-v3",
            "expertise": "stage3-mit-angular-expertise-20261203-phase2-v3",
        },
        "order": ("expertise", "baseline"),
    },
    "stage3-mit-cart-common-phase1-20261203": {
        "case_token": "pair-B",
        "acceptance_ref": "or-00000078-b65bb5854ab7",
        "source_revision_sha256": "06e7ede974f253b88756a515de21356b6746581de51470028f7139e8b7382ec3",
        "source_output_sha256": "e704c0a135ff28ae4380202cfd5daa57506e83d4efd6cd48624eb48436f76b8f",
        "source_review_sha256": "d7154ef51e38837cc182bf0a6272a45711adeb2e07ecddb3fd7fe05c33ee9609",
        "prompt_sha256": "cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945",
        "prompt_file": "docs/results/intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03/phase2-prompt.txt",
        "return_card_sha256": "605c0a8883a7813fcc8a44b15d413780b649ac358da23266a506dd566a93c846",
        "protocol_version": 3,
        "model_alias": STUDY_MODEL_ALIAS,
        "base_url": STUDY_MODEL_BASE_URL,
        "timeout_s": STUDY_TIMEOUT_S,
        "max_tokens": STUDY_MAX_TOKENS,
        "expertise_sha256": RESUMPTION_EXPERTISE_SHA256,
        "arms": {
            "baseline": "stage3-mit-cart-baseline-20261203",
            "expertise": "stage3-mit-cart-expertise-20261203",
        },
        "work_ids": {
            "baseline": "stage3-mit-cart-baseline-20261203-phase2-v3",
            "expertise": "stage3-mit-cart-expertise-20261203-phase2-v3",
        },
        "order": ("baseline", "expertise"),
    },
}


@dataclass(frozen=True)
class ResumptionProtocolSpec:
    """Immutable controller configuration for one preregistered protocol.

    Case mappings are retained as the v3 compatibility surface. A later
    protocol must add its exact reviewed artifacts here before it is runnable.
    """

    version: int
    preregistration_sha256: str
    expertise_version: int
    expertise_sha256: str
    expertise_review_sha256: str
    model_alias: str
    base_url: str
    timeout_s: float
    temperature: float
    cases: dict[str, dict[str, Any]]
    review_prompt_sha256s: dict[str, str]
    card_case_tokens: frozenset[str]
    card_lines: tuple[str, ...]
    phase1_api_timeout_s: float = 600
    phase1_api_max_tokens: int = 4096
    phase1_cli_timeout_s: float = 600
    phase1_cli_max_tokens: int = 8192
    phase1_model_alias: str | None = None


V3_PROTOCOL_SPEC = ResumptionProtocolSpec(
    version=3,
    preregistration_sha256=RESUMPTION_PREREGISTRATION_SHA256,
    expertise_version=RESUMPTION_EXPERTISE_VERSION,
    expertise_sha256=RESUMPTION_EXPERTISE_SHA256,
    expertise_review_sha256=RESUMPTION_EXPERTISE_REVIEW_SHA256,
    model_alias=STUDY_MODEL_ALIAS,
    base_url=STUDY_MODEL_BASE_URL,
    timeout_s=STUDY_TIMEOUT_S,
    temperature=STUDY_TEMPERATURE,
    cases=STUDY_CASES,
    review_prompt_sha256s={
        "angular": "43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a",
        "cart": "cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945",
    },
    card_case_tokens=frozenset({"pair-A", "pair-B"}),
    card_lines=(
        "Read-only Ozagia return-to-work card:",
        "source_case={case_token}",
        "source_revision_status=current",
        "phase1_work_status=completed",
        "phase1_attempt_status=succeeded",
        "phase1_review=passed",
        "continuation_status=reviewed-and-supplied",
        "next_task_prompt_status=frozen-and-supplied",
        "cursor=read the supplied continuation from its beginning to its end",
        "worker_access=tools and canonical journal are unavailable",
        "controller=records this attempt and its output in the canonical journal",
        "Do not claim to inspect or update any other journal state.",
    ),
)

# Historical invocations use the v3 controller. Paired study commands use
# their own immutable package registry and canonical registration event.
PROTOCOL_SPECS: dict[int, ResumptionProtocolSpec] = {3: V3_PROTOCOL_SPEC}
DEFAULT_PROTOCOL_VERSION = 3


def protocol_spec(version: int = DEFAULT_PROTOCOL_VERSION) -> ResumptionProtocolSpec:
    """Resolve a configured protocol version or refuse it before any writes."""
    try:
        return PROTOCOL_SPECS[version]
    except (KeyError, TypeError):
        raise ValueError(f"resumption protocol v{version} is not configured") from None


def _v4_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _v4_is_sha256(value: Any) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value))


def canonical_source_revision_sha256(revision_hash: str) -> str:
    """Return the canonical outcome revision digest without hashing it again."""
    if not _v4_is_sha256(revision_hash):
        raise ValueError("source revision must be the canonical 64-character revision digest")
    return revision_hash


def validate_v4_package(*, package_dir: Path | None = None,
                        project_root: Path | None = None,
                        expected_manifest_sha256: str | None = None,
                        protocol_version: int = 4,
                        allowed_prompt_mismatch_names: set[str] | None = None
                        ) -> dict[str, Any]:
    """Verify the complete pinned artifact package without journal/model I/O."""
    protocol = study_protocol(protocol_version)
    root = Path(project_root or V4_PROTOCOL_ROOT).resolve()
    package = Path(package_dir or root / protocol.package_relative)
    manifest = package / "SHA256SUMS.txt"
    if package.is_symlink() or not package.is_dir() or manifest.is_symlink():
        raise ValueError("v4 artifact package directory or manifest is unsafe")
    manifest_bytes = _read_package_artifact(package, "SHA256SUMS.txt", protocol.version)
    manifest_sha = _v4_sha256(manifest_bytes)
    if (manifest_sha != protocol.manifest_sha256
            or (expected_manifest_sha256 is not None
                and manifest_sha != expected_manifest_sha256)):
        raise ValueError("study manifest digest differs from the pinned package")
    entries: dict[str, str] = {}
    try:
        for line in manifest_bytes.decode("ascii").splitlines():
            digest, name = line.split("  ", 1)
            if (not _v4_is_sha256(digest) or not name or Path(name).name != name
                    or name == "SHA256SUMS.txt" or name in entries):
                raise ValueError
            entries[name] = digest
    except (UnicodeDecodeError, ValueError):
        raise ValueError("v4 package checksum manifest is malformed") from None
    prompt_names = {f"case-{case}-phase{phase}-prompt.txt"
                    for case in ("a", "b") for phase in (1, 2)}
    allowed_mismatches = allowed_prompt_mismatch_names or set()
    if not allowed_mismatches <= prompt_names:
        raise ValueError("only closed registered prompt mismatches may be tolerated")
    files = {item.name for item in package.iterdir()
             if item.is_file() and not item.is_symlink()
             and item.name != "SHA256SUMS.txt"}
    missing_allowed = {name for name in allowed_mismatches
                       if not (package / name).exists() or (package / name).is_symlink()}
    if files != set(entries) - missing_allowed:
        raise ValueError("v4 package manifest has missing or unlisted artifacts")
    for name, digest in entries.items():
        if name in allowed_mismatches:
            continue
        artifact = package / name
        if artifact.is_symlink() or _v4_sha256(
                _read_package_artifact(package, name, protocol.version)) != digest:
            raise ValueError(f"v4 package artifact digest mismatch: {name}")
    required = {
        "case-a-phase1-prompt.txt", "case-b-phase1-prompt.txt",
        "case-a-phase2-prompt.txt", "case-b-phase2-prompt.txt",
        "case-a-phase1-rubric.json", "case-b-phase1-rubric.json",
        "case-a-phase2-rubric.json", "case-b-phase2-rubric.json",
        "worker-system.txt", "worker-settings.json", "worker-input-allowlist.json",
        "return-card.template.txt", "phase2-user-input.template.txt",
        "treatment-procedure-reference.json", "derivations.md",
    }
    if not required.issubset(files | missing_allowed):
        raise ValueError("v4 package is missing a required protocol artifact")
    try:
        settings_bytes = _read_package_artifact(package, "worker-settings.json", protocol.version)
        procedure_ref_bytes = _read_package_artifact(
            package, "treatment-procedure-reference.json", protocol.version)
        if (_v4_sha256(settings_bytes) != entries["worker-settings.json"]
                or _v4_sha256(procedure_ref_bytes)
                != entries["treatment-procedure-reference.json"]):
            raise ValueError("runtime settings changed after manifest verification")
        settings = json.loads(settings_bytes)
        allowlist = json.loads(_read_package_artifact(
            package, "worker-input-allowlist.json", protocol.version))
        procedure_ref = json.loads(procedure_ref_bytes)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("v4 package contains malformed JSON configuration") from None
    if (settings.get("model_provider") != protocol.model_provider
            or settings.get("model_id") != protocol.model_id
            or settings.get("chat_template_kwargs") != protocol.chat_template_kwargs
            or settings.get("temperature") != 0
            or settings.get("max_completion_tokens_per_request") != protocol.max_completion_tokens
            or settings.get("timeout_seconds_per_request") != 300
            or settings.get("tools_enabled") is not False
            or settings.get("session_policy") != "fresh stateless session per call"):
        raise ValueError("v4 package settings differ from the reviewed runtime limits")
    for condition in ("phase1", "phase2_baseline", "phase2_expertise"):
        forbidden = allowlist.get(condition, {}).get("forbidden_context", [])
        if not forbidden:
            raise ValueError(f"v4 worker allowlist is incomplete for {condition}")
        joined = " ".join(str(value) for value in forbidden).casefold()
        if "rubrics" not in joined or "derivations.md" not in joined:
            raise ValueError(f"v4 worker allowlist does not exclude scoring keys for {condition}")
    card = _read_package_artifact(package, "return-card.template.txt", protocol.version)
    if b"source_revision=current\n" not in card or b"sha256=" in card:
        raise ValueError("v4 worker card must expose current status without content digests")
    if settings.get("call_ceiling") != protocol.call_ceiling:
        raise ValueError("v4 package call or aggregate resource caps are inconsistent")
    procedure_path = root / str(procedure_ref.get("path", ""))
    if (not procedure_path.is_file() or procedure_path.is_symlink()
            or _v4_sha256(_read_protocol_file(procedure_path, protocol.version))
            != procedure_ref.get("sha256")
            or procedure_path.stat().st_size != procedure_ref.get("bytes")):
        raise ValueError("pinned v4 treatment procedure is missing or changed")
    prompts: dict[str, dict[str, str]] = {}
    for case_token, prefix in (("CASE_A", "a"), ("CASE_B", "b")):
        prompts[case_token] = {}
        for phase in (1, 2):
            prompt_name = f"case-{prefix}-phase{phase}-prompt.txt"
            rubric_name = f"case-{prefix}-phase{phase}-rubric.json"
            if prompt_name in allowed_mismatches:
                digest = entries[prompt_name]
            else:
                prompt = _read_package_artifact(package, prompt_name, protocol.version)
                prompt.decode("utf-8", errors="strict")
                digest = _v4_sha256(prompt)
            rubric = json.loads(_read_package_artifact(package, rubric_name, protocol.version))
            if (rubric.get("case_token") != case_token
                    or rubric.get("prompt_sha256") != digest):
                raise ValueError(f"v4 {case_token} Phase {phase} rubric is not bound to its prompt")
            prompts[case_token][f"phase{phase}_prompt_sha256"] = digest
        score = json.loads(_read_package_artifact(
            package, f"case-{prefix}-phase2-rubric.json", protocol.version))
        if score.get("derivation_sha256") != _v4_sha256(
                _read_package_artifact(package, "derivations.md", protocol.version)):
            raise ValueError(f"v4 {case_token} scoring rubric is not bound to its derivation")
    system_prompt = _read_package_artifact(package, "worker-system.txt", protocol.version)
    system_prompt.decode("utf-8", errors="strict")
    if _v4_sha256(system_prompt) != entries.get("worker-system.txt"):
        raise ValueError("v4 worker system prompt changed after static verification")
    return {"package_dir": package, "manifest_sha256": manifest_sha,
            "protocol_version": protocol_version,
            "artifact_count": len(entries), "case_prompts": prompts,
            "procedure_sha256": procedure_ref["sha256"],
            "procedure_path": procedure_path, "system_prompt": system_prompt,
            "settings": settings,
            "chat_template_kwargs": protocol.chat_template_kwargs}


def validate_v4_execution_package(*, package_dir: Path | None = None,
                                  project_root: Path | None = None,
                                  protocol_version: int = 4,
                                  include_phase1_rubrics: bool = False,
                                  allowed_prompt_mismatch_names: set[str] | None = None
                                  ) -> dict[str, Any]:
    """Verify worker-safe static pins without opening Phase 2 score material."""
    protocol = study_protocol(protocol_version)
    root = Path(project_root or V4_PROTOCOL_ROOT).resolve()
    package = Path(package_dir or root / protocol.package_relative).resolve()
    verified_dir, settings = validate_static_package(
        root, protocol.manifest_sha256, protocol_version=protocol_version,
        full_verification=False,
        allowed_prompt_mismatch_names=allowed_prompt_mismatch_names)
    if package != verified_dir:
        raise ValueError("v4 package path differs from the reviewed project package")
    manifest_bytes = _read_package_artifact(package, "SHA256SUMS.txt", protocol_version)
    if _v4_sha256(manifest_bytes) != protocol.manifest_sha256:
        raise ValueError("v4 manifest changed after static verification")
    manifest_entries: dict[str, str] = {}
    for line in manifest_bytes.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        manifest_entries[name] = digest
    if include_phase1_rubrics:
        for name in ("case-a-phase1-rubric.json", "case-b-phase1-rubric.json"):
            if _v4_sha256(_read_package_artifact(package, name, protocol_version)) != manifest_entries.get(name):
                raise ValueError(f"v4 Phase 1 rubric changed: {name}")
    prompts: dict[str, dict[str, str]] = {}
    for token, prefix in (("CASE_A", "a"), ("CASE_B", "b")):
        prompts[token] = {}
        for phase in (1, 2):
            name = f"case-{prefix}-phase{phase}-prompt.txt"
            expected_digest = manifest_entries.get(name)
            if name in (allowed_prompt_mismatch_names or set()):
                prompts[token][f"phase{phase}_prompt_sha256"] = expected_digest
                continue
            data = _read_package_artifact(package, name, protocol_version)
            if _v4_sha256(data) != expected_digest:
                raise ValueError(f"v4 worker prompt changed: {name}")
            else:
                data.decode("utf-8", errors="strict")
            prompts[token][f"phase{phase}_prompt_sha256"] = expected_digest
    system = _read_package_artifact(package, "worker-system.txt", protocol_version)
    system.decode("utf-8", errors="strict")
    if _v4_sha256(system) != manifest_entries.get("worker-system.txt"):
        raise ValueError("v4 worker system prompt changed after static verification")
    procedure_ref = json.loads(_read_package_artifact(
        package, "treatment-procedure-reference.json", protocol_version))
    procedure_path = root / procedure_ref["path"]
    if (procedure_path.is_symlink() or not procedure_path.is_file()
            or _v4_sha256(_read_protocol_file(procedure_path, protocol_version))
            != procedure_ref["sha256"]
            or procedure_path.stat().st_size != procedure_ref["bytes"]):
        raise ValueError("v4 treatment procedure changed")
    return {"package_dir": package,
            "manifest_sha256": protocol.manifest_sha256,
            "protocol_version": protocol_version,
            "artifact_count": len(manifest_entries),
            "case_prompts": prompts,
            "procedure_sha256": procedure_ref["sha256"],
            "procedure_path": procedure_path,
            "system_prompt": system,
            "settings": settings,
            "phase1_rubrics_verified": include_phase1_rubrics}


def v4_randomization_draws(seed_hex: str, *, protocol_version: int = 4) -> dict[str, Any]:
    """Apply the package's domain-separated, preregistration-only random draws."""
    return {"seed_hex": seed_hex,
            **randomization_draws(seed_hex, protocol_version=protocol_version)}


def build_v4_return_card(package: dict[str, Any], case_token: str) -> bytes:
    if case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    package_dir = Path(package["package_dir"])
    template = _read_package_artifact(
        package_dir, "return-card.template.txt", package["protocol_version"])
    if template.count(b"{{CASE_TOKEN}}") != 1:
        raise ValueError("v4 return-card template has an invalid case-token slot")
    card = template.replace(b"{{CASE_TOKEN}}", case_token.encode("ascii"))
    if b"sha256=" in card or b"source_revision=current\n" not in card:
        raise ValueError("v4 return card exposes a digest or lacks current-revision status")
    return card


def build_v4_phase2_user_messages(package: dict[str, Any], case_token: str,
                                  continuation: bytes) -> dict[str, bytes]:
    """Build exact baseline/expertise user bytes without trim or normalization."""
    if case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    if not isinstance(continuation, bytes) or not continuation:
        raise ValueError("accepted v4 continuation must be nonempty raw bytes")
    continuation.decode("utf-8", errors="strict")
    prefix = "a" if case_token == "CASE_A" else "b"
    card = build_v4_return_card(package, case_token)
    prompt = _read_package_artifact(
        Path(package["package_dir"]), f"case-{prefix}-phase2-prompt.txt",
        package["protocol_version"])
    prompt.decode("utf-8", errors="strict")
    baseline = card + b"\n" + prompt + b"\n" + continuation
    procedure = _read_protocol_file(
        Path(package["procedure_path"]), package["protocol_version"])
    if _v4_sha256(procedure) != package["procedure_sha256"]:
        raise ValueError("pinned v4 procedure changed after package validation")
    expertise = baseline + b"\n" + procedure
    return {"return_card": card, "phase2_prompt": prompt,
            "baseline_user_message": baseline,
            "expertise_user_message": expertise,
            "continuation_sha256": _v4_sha256(continuation),
            "return_card_sha256": _v4_sha256(card),
            "baseline_user_message_sha256": _v4_sha256(baseline),
            "expertise_user_message_sha256": _v4_sha256(expertise)}


def _v4_validate_endpoint(endpoint: str) -> None:
    parsed = urlsplit(endpoint)
    try:
        loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        loopback = (parsed.hostname or "").casefold() == "localhost"
    if (not loopback or parsed.scheme != "http" or parsed.port is None
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.path.endswith("/chat/completions")):
        raise ValueError("v4 request endpoint must be the exact direct loopback chat-completions URL")


def build_v4_request_envelope(package: dict[str, Any], *, endpoint: str,
                              user_message: bytes) -> dict[str, Any]:
    """Build canonical logical envelope and exact local transport-body digest."""
    _v4_validate_endpoint(endpoint)
    settings = package["settings"]
    system_bytes = package["system_prompt"]
    envelope, canonical, transport_body = build_request(
        package["protocol_version"], endpoint=endpoint, system=system_bytes, user=user_message)
    return {"envelope": envelope, "canonical_bytes": canonical,
            "canonical_sha256": _v4_sha256(canonical),
            "transport_body_bytes": transport_body,
            "transport_body_sha256": _v4_sha256(transport_body),
            "worker_system_sha256": _v4_sha256(system_bytes),
            "worker_user_sha256": _v4_sha256(user_message),
            "settings_sha256": _v4_sha256(json.dumps(
                settings, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False).encode("utf-8"))}


def validate_v4_phase1_review(package: dict[str, Any], *, case_token: str,
                              output_bytes: bytes, source_revision_hash: str,
                              review: dict[str, Any], report_bytes: bytes
                              ) -> dict[str, Any]:
    """Validate Phase 1-only reviewer bindings and complete criterion verdicts."""
    if case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    case_prefix = "a" if case_token == "CASE_A" else "b"
    prompt_path = package["package_dir"] / f"case-{case_prefix}-phase1-prompt.txt"
    rubric_path = package["package_dir"] / f"case-{case_prefix}-phase1-rubric.json"
    prompt_bytes = _read_package_artifact(
        package["package_dir"], prompt_path.name, package["protocol_version"])
    rubric_bytes = _read_package_artifact(
        package["package_dir"], rubric_path.name, package["protocol_version"])
    rubric = json.loads(rubric_bytes)
    if not output_bytes:
        raise ValueError("v4 Phase 1 output must not be empty")
    output_bytes.decode("utf-8", errors="strict")
    if not report_bytes:
        raise ValueError("v4 Phase 1 review report must not be empty")
    report_bytes.decode("utf-8", errors="strict")
    if not isinstance(review, dict):
        raise ValueError("v4 Phase 1 review must be a JSON object")
    expected_review_keys = {
        "schema_version", "case_token", "prompt_sha256", "rubric_sha256",
        "output_sha256", "source_revision_id_sha256", "reviewer",
        "reviewer_type", "verdict", "criteria", "report_sha256",
        "phase2_material_seen", "phase2_outputs_seen",
    }
    if set(review) != expected_review_keys:
        raise ValueError("v4 Phase 1 review has missing or additional fields")
    expected_ids = [item["criterion_id"] for item in rubric["criteria"]]
    criteria = review.get("criteria")
    if not isinstance(criteria, list) or len(criteria) != len(expected_ids):
        raise ValueError("v4 Phase 1 review must score every criterion exactly once")
    actual_ids = [item.get("criterion_id") for item in criteria
                  if isinstance(item, dict)]
    if (len(actual_ids) != len(criteria)
            or sorted(actual_ids) != sorted(expected_ids)
            or any(set(item) != {"criterion_id", "verdict", "evidence"}
                   for item in criteria)):
        raise ValueError("v4 Phase 1 review has missing, duplicate, or unknown criteria")
    if any(item.get("verdict") not in {"pass", "fail"}
           or not isinstance(item.get("evidence"), str)
           or not item["evidence"].strip() for item in criteria):
        raise ValueError("v4 Phase 1 criteria need a verdict and concrete evidence")
    all_pass = all(item["verdict"] == "pass" for item in criteria)
    expected_verdict = "passed" if all_pass else "rejected"
    bindings = {
        "schema_version": "1.0", "case_token": case_token,
        "prompt_sha256": _v4_sha256(prompt_bytes),
        "rubric_sha256": _v4_sha256(rubric_bytes),
        "output_sha256": _v4_sha256(output_bytes),
        "source_revision_id_sha256": canonical_source_revision_sha256(
            source_revision_hash),
        "report_sha256": _v4_sha256(report_bytes),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    for key, value in bindings.items():
        if review.get(key) != value:
            raise ValueError(f"v4 Phase 1 review binding mismatch: {key}")
    if (review.get("reviewer_type") not in {"independent_human", "independent_agent"}
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("verdict") != expected_verdict):
        raise ValueError("v4 Phase 1 review identity or aggregate verdict is inconsistent")
    return {**bindings, "reviewer": review["reviewer"],
            "reviewer_type": review["reviewer_type"],
            "verdict": expected_verdict,
            "criteria": criteria,
            "accepted": expected_verdict == "passed"}


def build_v4_runtime_binding(package: dict[str, Any], *, case_token: str,
                             registration: dict[str, Any],
                             source_revision: str,
                             source_revision_hash: str,
                             phase1_output: bytes,
                             phase1_review_record: bytes,
                             continuation: bytes, endpoint: str,
                             arm_order: list[str],
                             binding_recorded_utc: str) -> dict[str, Any]:
    """Freeze all continuation and request bytes before either Phase 2 arm."""
    if case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    validate_v4_registration(registration, package=package)
    if registration["study_id"] == "":
        raise ValueError("v4 runtime binding registration has no study ID")
    if endpoint != registration["endpoint"]:
        raise ValueError("v4 runtime binding endpoint differs from registration")
    if arm_order != registration["condition_order_by_case"][case_token]:
        raise ValueError("v4 runtime binding arm order differs from randomization")
    if (not isinstance(arm_order, list)
            or arm_order not in (["baseline", "expertise"],
                                 ["expertise", "baseline"])):
        raise ValueError("v4 arm order must contain each condition exactly once")
    if not isinstance(source_revision, str) or not source_revision:
        raise ValueError("v4 source revision label is required")
    continuation.decode("utf-8", errors="strict")
    phase1_output.decode("utf-8", errors="strict")
    phase1_review_record.decode("utf-8", errors="strict")
    if not continuation or continuation != phase1_output:
        raise ValueError("accepted v4 continuation must equal raw Phase 1 output bytes")
    if not isinstance(binding_recorded_utc, str):
        raise ValueError("v4 runtime binding timestamp must be UTC text")
    try:
        parsed_time = datetime.fromisoformat(binding_recorded_utc.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("v4 runtime binding timestamp is not ISO-8601") from None
    if parsed_time.utcoffset() is None or parsed_time.utcoffset().total_seconds() != 0:
        raise ValueError("v4 runtime binding timestamp must be UTC")
    messages = build_v4_phase2_user_messages(package, case_token, continuation)
    envelopes = {
        condition: build_v4_request_envelope(
            package, endpoint=endpoint,
            user_message=messages[f"{condition}_user_message"])
        for condition in ("baseline", "expertise")
    }
    prefix = "a" if case_token == "CASE_A" else "b"
    phase1_prompt = _read_package_artifact(
        Path(package["package_dir"]), f"case-{prefix}-phase1-prompt.txt",
        registration["protocol_version"])
    phase2_prompt = messages["phase2_prompt"]
    card = messages["return_card"]
    case_work_bindings = {
        row["condition"]: {"intent_id": row["intent_id"],
                           "work_id": row["work_id"],
                           "revision_hash": row["revision_hash"]}
        for row in registration["planned_works"]
        if row["case_token"] == case_token and row["phase"] == "phase2"
    }
    if set(case_work_bindings) != {"baseline", "expertise"}:
        raise ValueError("v4 registration does not pin both case arms")
    binding = {
        "schema_version": "1.0", "case_token": case_token,
        "static_manifest_sha256": package["manifest_sha256"],
        "source_revision": source_revision,
        "phase1_prompt_sha256": _v4_sha256(phase1_prompt),
        "phase1_output_sha256": _v4_sha256(phase1_output),
        "phase1_review_record_sha256": _v4_sha256(phase1_review_record),
        "accepted_continuation_raw_sha256": _v4_sha256(continuation),
        "return_card_bytes_sha256": _v4_sha256(card),
        "phase2_prompt_sha256": _v4_sha256(phase2_prompt),
        "worker_system_bytes_sha256": _v4_sha256(package["system_prompt"]),
        "worker_settings_sha256": envelopes["baseline"]["settings_sha256"],
        "treatment_procedure_sha256": package["procedure_sha256"],
        "baseline_user_message_bytes_sha256": messages["baseline_user_message_sha256"],
        "expertise_user_message_bytes_sha256": messages["expertise_user_message_sha256"],
        "arm_order": arm_order,
        "binding_recorded_utc": binding_recorded_utc,
        "before_any_phase2_dispatch": True,
        "source_revision_id_sha256": canonical_source_revision_sha256(
            source_revision_hash),
        "endpoint": endpoint,
        "baseline_canonical_request_envelope_sha256": envelopes["baseline"]["canonical_sha256"],
        "expertise_canonical_request_envelope_sha256": envelopes["expertise"]["canonical_sha256"],
        "phase1_attempt_status": "succeeded",
        "phase1_review_verdict": "passed",
        "continuation_status": "accepted",
    }
    if registration["protocol_version"] in {5, 6, 7}:
        binding.update({
            "baseline_canonical_request_body_sha256": envelopes["baseline"]["transport_body_sha256"],
            "expertise_canonical_request_body_sha256": envelopes["expertise"]["transport_body_sha256"],
        })
    schema = json.loads(_read_package_artifact(
        Path(package["package_dir"]), "phase2-runtime-binding.schema.json",
        registration["protocol_version"]))
    if set(binding) != set(schema["properties"]):
        raise ValueError("generated v4 runtime binding fields differ from reviewed schema")
    return binding


def validate_v4_controller_outcomes(outcomes: dict[str, Any], *,
                                    expected_case_token: str,
                                    expected_arm_order: list[str]
                                    ) -> dict[str, Any]:
    """Enforce terminal/skip sequence independently of correctness scoring."""
    if expected_case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    keys = {"schema_version", "case_token", "phase1_status",
            "phase1_failure_attempt_id", "phase1_failure_evidence_ref",
            "arm_outcomes", "recorded_before_scoring"}
    if not isinstance(outcomes, dict) or set(outcomes) != keys:
        raise ValueError("v4 controller outcomes contain missing or additional fields")
    if (outcomes["schema_version"] != "1.0"
            or outcomes["case_token"] != expected_case_token
            or outcomes["phase1_status"] not in {
                "accepted", "rejected", "terminal_failed", "preclaim_failed"}
            or outcomes["recorded_before_scoring"] is not True):
        raise ValueError("v4 controller outcome identity or timing is invalid")
    if expected_arm_order not in (["baseline", "expertise"],
                                  ["expertise", "baseline"]):
        raise ValueError("v4 expected arm order is invalid")
    rows = outcomes["arm_outcomes"]
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("v4 controller outcomes must contain two planned arms")
    for index, (row, condition) in enumerate(zip(rows, expected_arm_order, strict=True)):
        if not isinstance(row, dict) or set(row) != {
                "condition", "disposition", "work_id", "evidence_refs",
                "answer_sha256", "reason"}:
            raise ValueError("v4 controller arm outcome has missing or additional fields")
        if (row["condition"] != condition or not isinstance(row["work_id"], str)
                or not row["work_id"] or not isinstance(row["evidence_refs"], list)
                or not row["evidence_refs"]
                or any(not isinstance(ref, str) or not ref for ref in row["evidence_refs"])):
            raise ValueError("v4 controller arm outcome does not match frozen order")
        disposition = row["disposition"]
        digest = row["answer_sha256"]
        reason = row["reason"]
        if disposition == "terminal_succeeded":
            if not _v4_is_sha256(digest) or reason != "":
                raise ValueError("successful v4 arm needs an answer digest and empty reason")
        elif disposition == "terminal_failed":
            if (not isinstance(reason, str) or not reason
                    or (digest is not None and not _v4_is_sha256(digest))):
                raise ValueError("failed v4 arm needs a reason and optional answer digest")
        elif disposition == "skipped_no_attempt":
            status = outcomes["phase1_status"]
            expected_reason = (
                "phase1_not_accepted" if status == "rejected" else
                "phase1_preclaim_failed" if status == "preclaim_failed" else
                "phase1_terminal_failed" if status == "terminal_failed" else
                "predecessor_terminal_failed")
            if status == "accepted" and reason == "predecessor_preclaim_failed":
                expected_reason = "predecessor_preclaim_failed"
            if digest is not None or reason != expected_reason:
                raise ValueError("skipped v4 arm reason does not match its predecessor gate")
        elif disposition == "preclaim_failed_no_attempt":
            if (digest is not None or reason not in {
                    "stale_source_revision", "runtime_binding_invalid",
                    "registered_request_pin_invalid"}):
                raise ValueError("preclaim failed arm needs a typed reason and no answer")
        else:
            raise ValueError("unknown v4 arm disposition")
    dispositions = [row["disposition"] for row in rows]
    status = outcomes["phase1_status"]
    if status in {"rejected", "terminal_failed", "preclaim_failed"}:
        if status == "rejected":
            if (outcomes["phase1_failure_attempt_id"] is not None
                    or outcomes["phase1_failure_evidence_ref"] is not None):
                raise ValueError("review rejection cannot contain technical failure refs")
        elif status == "preclaim_failed":
            if (outcomes["phase1_failure_attempt_id"] is not None
                    or not isinstance(outcomes["phase1_failure_evidence_ref"], str)
                    or not outcomes["phase1_failure_evidence_ref"]):
                raise ValueError("Phase 1 preclaim failure requires a typed event ref and no attempt")
        elif (not isinstance(outcomes["phase1_failure_attempt_id"], str)
              or not outcomes["phase1_failure_attempt_id"]
              or not isinstance(outcomes["phase1_failure_evidence_ref"], str)
              or not outcomes["phase1_failure_evidence_ref"]):
            raise ValueError("terminal Phase 1 failure requires source attempt and evidence refs")
        if dispositions != ["skipped_no_attempt", "skipped_no_attempt"]:
            raise ValueError("nonaccepted v4 Phase 1 must skip both Phase 2 arms")
    elif dispositions in (["terminal_failed", "skipped_no_attempt"],
                          ["preclaim_failed_no_attempt", "skipped_no_attempt"]):
        if (outcomes["phase1_failure_attempt_id"] is not None
                or outcomes["phase1_failure_evidence_ref"] is not None):
            raise ValueError("accepted Phase 1 cannot contain technical failure refs")
        pass
    elif dispositions not in (["terminal_succeeded", "terminal_succeeded"],
                              ["terminal_succeeded", "terminal_failed"],
                              ["terminal_succeeded", "preclaim_failed_no_attempt"]):
        raise ValueError("accepted v4 Phase 2 sequence violates predecessor semantics")
    elif (outcomes["phase1_failure_attempt_id"] is not None
          or outcomes["phase1_failure_evidence_ref"] is not None):
        raise ValueError("accepted Phase 1 cannot contain technical failure refs")
    if status == "accepted" and dispositions[1] == "skipped_no_attempt":
        expected = ("predecessor_preclaim_failed"
                    if dispositions[0] == "preclaim_failed_no_attempt"
                    else "predecessor_terminal_failed")
        if rows[1]["reason"] != expected:
            raise ValueError("successor skip reason differs from exact predecessor disposition")
    return outcomes


def validate_v4_registration(registration: dict[str, Any], *,
                             package: dict[str, Any]) -> dict[str, Any]:
    """Validate all preregistration bytes and planned IDs before any dispatch."""
    keys = {"schema_version", "protocol_version", "study_id", "registration_intent_id",
            "registration_intent_revision_hash",
            "static_manifest_sha256", "worker_settings_sha256",
            "treatment_procedure_sha256", "seed_hex", "case_order",
            "condition_order_by_case", "neutral_label_by_case", "endpoint",
            "model_id", "planned_works", "registration_created_utc",
            "call_ceiling"}
    if isinstance(registration, dict) and registration.get("protocol_version") in {5, 6, 7}:
        keys.add("phase1_request_hashes")
        # The registration controller adds this pin after recording a passing
        # exact-hash review. Preparation deliberately omits it; committed v5
        # registrations must preserve it so the dispatcher can replay the
        # validated registration artifact.
        if "exact_hash_review" in registration:
            keys.add("exact_hash_review")
    if not isinstance(registration, dict) or set(registration) != keys:
        raise ValueError("v4 registration has missing or additional fields")
    if registration.get("protocol_version") in {5, 6, 7} and "exact_hash_review" in registration:
        review_pin = registration["exact_hash_review"]
        if (not isinstance(review_pin, dict)
                or set(review_pin) != {"evidence_ref", "review_request_sha256"}
                or not isinstance(review_pin.get("evidence_ref"), str)
                or not review_pin["evidence_ref"].strip()
                or not _v4_is_sha256(review_pin.get("review_request_sha256"))):
            raise ValueError("v5 registration exact-hash review pin is malformed")
    protocol = study_protocol(package["protocol_version"])
    if (registration["schema_version"] != "1.0"
            or registration["protocol_version"] != package["protocol_version"]
            or registration["static_manifest_sha256"] != package["manifest_sha256"]
            or registration["treatment_procedure_sha256"] != package["procedure_sha256"]
            or registration["model_id"] != protocol.model_id):
        raise ValueError("v4 registration differs from reviewed static pins")
    if not isinstance(registration["study_id"], str) or not registration["study_id"].strip():
        raise ValueError("v4 registration needs a stable study ID")
    if not isinstance(registration["registration_intent_id"], str) or not registration["registration_intent_id"].strip():
        raise ValueError("v4 registration needs an owning canonical intent")
    canonical_source_revision_sha256(registration["registration_intent_revision_hash"])
    try:
        created = datetime.fromisoformat(
            registration["registration_created_utc"].replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise ValueError("v4 registration timestamp is not ISO-8601") from None
    if created.utcoffset() is None or created.utcoffset().total_seconds() != 0:
        raise ValueError("v4 registration timestamp must be UTC")
    settings_bytes = json.dumps(package["settings"], sort_keys=True,
                                separators=(",", ":"),
                                ensure_ascii=False).encode("utf-8")
    if registration["worker_settings_sha256"] != _v4_sha256(settings_bytes):
        raise ValueError("v4 registration worker settings digest differs")
    _v4_validate_endpoint(registration["endpoint"])
    draws = v4_randomization_draws(
        registration["seed_hex"], protocol_version=package["protocol_version"])
    for field, expected in (("case_order", draws["case_order"]),
                            ("condition_order_by_case",
                             draws["condition_order_by_case"]),
                            ("neutral_label_by_case", draws["neutral_label_by_case"])):
        if registration[field] != expected:
            raise ValueError(f"v4 registration randomization field differs: {field}")
    if registration["call_ceiling"] != package["settings"]["call_ceiling"]:
        raise ValueError("v4 registration call ceiling differs from reviewed cap")
    works = registration["planned_works"]
    if not isinstance(works, list) or len(works) != 6:
        raise ValueError("v4 registration must freeze six distinct planned works")
    seen_ids: set[str] = set()
    seen_roles: set[tuple[str, str, str]] = set()
    for row in works:
        if not isinstance(row, dict) or set(row) != {
                "case_token", "phase", "condition", "intent_id", "work_id",
                "revision_hash", "prompt_sha256"}:
            raise ValueError("v4 planned work row has missing or additional fields")
        case = row["case_token"]
        if case not in V4_CASE_TOKENS:
            raise ValueError("v4 planned work has unknown case token")
        if row["phase"] == "phase1" and row["condition"] == "source":
            expected_prompt = package["case_prompts"][case]["phase1_prompt_sha256"]
        elif row["phase"] == "phase2" and row["condition"] in {"baseline", "expertise"}:
            expected_prompt = package["case_prompts"][case]["phase2_prompt_sha256"]
        else:
            raise ValueError("v4 planned work phase/condition is invalid")
        if row["prompt_sha256"] != expected_prompt:
            raise ValueError("v4 planned work prompt digest differs from package")
        if (not isinstance(row["intent_id"], str) or not row["intent_id"].strip()
                or not isinstance(row["work_id"], str) or not row["work_id"].strip()):
            raise ValueError("v4 planned work IDs must be nonempty")
        canonical_source_revision_sha256(row["revision_hash"])
        identity = row["work_id"]
        role = (case, row["phase"], row["condition"])
        if identity in seen_ids or role in seen_roles:
            raise ValueError("v4 planned work IDs/roles must be unique")
        seen_ids.add(identity)
        seen_roles.add(role)
    expected_roles = {
        (case, "phase1", "source") for case in V4_CASE_TOKENS
    } | {
        (case, "phase2", condition) for case in V4_CASE_TOKENS
        for condition in ("baseline", "expertise")
    }
    if seen_roles != expected_roles:
        raise ValueError("v4 registration does not cover exactly six planned works")
    return registration


def _require_current_v5_dispatch_review(
        store: OutcomeStore, registration: dict[str, Any]) -> None:
    """Recheck the exact-hash review immediately before each v5+ call."""
    version = registration.get("protocol_version")
    if version not in {5, 6, 7}:
        return
    state = store.materialize()
    if version == 5:
        _validate_stage3_v5_exact_review(
            store, state, registration, actor="resumption-v5-controller")
    else:
        if version == 6:
            _validate_stage3_v6_exact_review(
                store, state, registration, actor="resumption-v6-controller")
        else:
            _validate_stage3_v7_exact_review(
                store, state, registration, actor="resumption-v7-controller")


def load_v4_registration(store: OutcomeStore, *,
                         registration_evidence_ref: str,
                         package: dict[str, Any] | None = None,
                         allow_stale_phase1_case: str | None = None,
                         allow_closed_stale_cases: set[str] | None = None
                         ) -> dict[str, Any]:
    """Reverify committed registration artifact and current canonical pins."""
    package = package or validate_v4_execution_package()
    state = store.materialize()
    evidence = state.evidence.get(registration_evidence_ref)
    if (evidence is None
            or evidence.payload.get("source") != "study_registration_committed"):
        raise ValueError("v4 study has no canonical registration commit")
    try:
        compact = json.loads(evidence.payload["detail"])
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("v4 registration commit detail is malformed") from None
    canonical_commit = state.study_registrations.get(compact.get("study_id"))
    if canonical_commit is None or canonical_commit.record_id != evidence.record_id:
        raise ValueError("v4 registration reference is not a dedicated commit event")
    artifact_digest = compact.get("registration_artifact_sha256")
    if not _v4_is_sha256(artifact_digest):
        raise ValueError("v4 registration commit has no valid artifact digest")
    artifact_ref = f"study/sha256/{artifact_digest}"
    if (artifact_ref not in evidence.payload.get("refs", [])
            or evidence.payload.get("artifact_digest") != artifact_digest):
        raise ValueError("v4 registration commit artifact reference differs")
    try:
        protocol_version = canonical_commit.payload["registration"]["protocol_version"]
        registration_bytes = _v4_read_artifact(
            store, artifact_digest, evidence.payload.get("refs", []),
            max_bytes=(MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None))
        registration = json.loads(registration_bytes.decode("utf-8", errors="strict"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("v4 registration artifact is malformed JSON") from None
    validate_v4_registration(registration, package=package)
    if (evidence.intent_id != registration["registration_intent_id"]
            or compact.get("study_id") != registration["study_id"]
            or compact.get("static_manifest_sha256") != package["manifest_sha256"]
            or compact.get("planned_works") != [
                {key: row[key] for key in ("intent_id", "work_id", "revision_hash",
                                            "case_token", "phase", "condition")}
                for row in registration["planned_works"]]
            or compact.get("condition_order_by_case") != registration["condition_order_by_case"]):
        raise ValueError("v4 registration commit does not bind its full preregistration")
    owner = state.intent(registration["registration_intent_id"])
    if owner.revision_hash != registration["registration_intent_revision_hash"]:
        raise ValueError("v4 registration owner revision is stale")
    for row in registration["planned_works"]:
        intent = state.intent(row["intent_id"])
        work = state.work.get(row["work_id"])
        stale_source_allowed = (
            allow_stale_phase1_case == row["case_token"]
            and row["phase"] == "phase1" and row["condition"] == "source"
            and intent.revision_hash != row["revision_hash"])
        if (allow_closed_stale_cases is not None
                and row["phase"] == "phase1" and row["condition"] == "source"
                and row["case_token"] in allow_closed_stale_cases
                and intent.revision_hash != row["revision_hash"]):
            stale_source_allowed = True
        if (work is None or work.intent_id != row["intent_id"]
                or (intent.revision_hash != row["revision_hash"]
                    and not stale_source_allowed)
                or work.revision_hash != row["revision_hash"]
                or work.details.get("study_id") != registration["study_id"]
                or work.details.get("case_token") != row["case_token"]
                or work.details.get("phase") != row["phase"]
                or work.details.get("condition") != row["condition"]
                or work.details.get("frozen_prompt_sha256") != row["prompt_sha256"]):
            raise ValueError("v4 preregistered work or revision is missing/stale")
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.intent_id == row["intent_id"]
                    and attempt.work_id == row["work_id"]]
        if len(attempts) > 1:
            raise ValueError("v4 work has duplicate attempts; retry is prohibited")
    return registration


def _read_bounded(path: Path, limit: int = MAX_PROMPT_BYTES) -> bytes:
    data = _read_regular_bounded(path, limit)
    data.decode("utf-8", errors="strict")
    return data


def _read_package_artifact(package: Path, name: str,
                           protocol_version: int) -> bytes:
    return _read_protocol_file(package / name, protocol_version)


def _read_protocol_file(path: Path, protocol_version: int) -> bytes:
    if protocol_version in {5, 6, 7}:
        return _read_regular_bounded(path, MAX_V5_PACKAGE_FILE_BYTES)
    return path.read_bytes()


def _read_regular_bounded(path: Path, limit: int) -> bytes:
    """Read a bounded regular file without following links or blocking on FIFOs."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise ValueError(f"input is not a bounded regular file ({limit} bytes)")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(limit + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ValueError("input file is missing or not a regular file") from exc
    if len(data) > limit:
        raise ValueError(f"input exceeds {limit} bytes")
    return data


def _protocol_version_for_evidence(state: Any, evidence_ref: str) -> int | None:
    """Resolve a study protocol from the attempt that produced evidence."""
    for attempt in state.attempts.values():
        if evidence_ref not in attempt.evidence_refs:
            continue
        work = state.work.get(attempt.work_id)
        version = work.details.get("study_protocol_version") if work else None
        return version if type(version) is int else None
    return None


def _observed_prompt_digest(path: Path, *, protocol_version: int) -> str:
    if path.is_symlink() or not path.is_file():
        return hashlib.sha256(b"<missing-request-artifact>").hexdigest()
    try:
        data = (_read_regular_bounded(path, MAX_OUTPUT_BYTES)
                if protocol_version in {5, 6, 7} else path.read_bytes())
    except ValueError:
        data = b"<oversized-or-invalid-artifact>"
    return hashlib.sha256(data).hexdigest()


def _put_artifact(store: OutcomeStore, data: bytes) -> tuple[str, str]:
    digest = hashlib.sha256(data).hexdigest()
    rel = Path("study") / "sha256" / digest
    directory = store.directory / rel.parent
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.resolve().is_relative_to(store.directory):
        raise ValueError("study artifact path escapes the canonical store")
    destination = store.directory / rel
    if destination.exists():
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(destination, flags)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size != len(data):
                    raise ValueError("content-addressed study artifact is corrupt")
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    existing = stream.read(len(data) + 1)
            finally:
                os.close(fd)
        except OSError as exc:
            raise ValueError("content-addressed study artifact is corrupt") from exc
        if existing != data:
            raise ValueError("content-addressed study artifact is corrupt")
    else:
        with destination.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    return digest, rel.as_posix()


def _return_to_work_card(case_token: str, *, protocol_version: int = DEFAULT_PROTOCOL_VERSION) -> str:
    """Render the same bounded, read-only canonical context for both arms."""
    spec = protocol_spec(protocol_version)
    if case_token not in spec.card_case_tokens:
        raise ValueError("unknown preregistered resumption case token")
    return "\n".join(line.format(case_token=case_token)
                      for line in spec.card_lines)


def _agent_reviewed_procedure(store: OutcomeStore, intent_id: str,
                              revision_hash: str, *, spec: ResumptionProtocolSpec,
                              require_active: bool) -> dict[str, Any]:
    """Resolve the exact reviewed definition and event for a protocol."""
    items = [item for item in project_expertise(store, intent_id)
             if item["expertise_id"] == "resume-canonical-state"
             and item["version"] == spec.expertise_version]
    if len(items) != 1:
        raise ValueError("exact protocol resume expertise is not defined on this arm")
    definition = items[0]
    if definition["content_sha256"] != spec.expertise_sha256:
        raise ValueError("resume expertise bytes differ from the protocol procedure")
    if require_active and not definition["active"]:
        raise ValueError("exact reviewed protocol resume expertise is inactive")
    state = store.materialize()
    reviews = []
    for event in state.evidence.values():
        if (event.intent_id != intent_id
                or event.payload.get("source") != "agent_expertise_task_fit_review"
                or event.payload.get("revision_hash") != revision_hash):
            continue
        try:
            detail = json.loads(event.payload["detail"])
        except (KeyError, TypeError, json.JSONDecodeError):
            continue
        if (detail.get("verdict") == "pass"
                and detail.get("expertise_id") == definition["expertise_id"]
                and detail.get("version") == definition["version"]
                and detail.get("scope_ref") == definition["scope_ref"]
                and detail.get("expertise_content_sha256") == definition["content_sha256"]
                and detail.get("review_report_sha256") == spec.expertise_review_sha256
                and f"study/sha256/{spec.expertise_sha256}" in event.payload.get("refs", [])
                and f"study/sha256/{spec.expertise_review_sha256}" in event.payload.get("refs", [])
                and definition["definition_ref"] in event.payload.get("refs", [])):
            reviews.append(event)
    if not reviews:
        raise ValueError("exact expertise lacks current digest-bound agent task-fit evidence")
    return definition


def _verify_previous_arm(*, store: OutcomeStore, study_case: dict[str, Any],
                         spec: ResumptionProtocolSpec,
                         condition: str, card: str, continuation: bytes,
                         continuation_sha256: str,
                         source_review_ref: str) -> None:
    """Require the exact preceding arm, revision, inputs and result evidence."""
    intent_id = study_case["arms"][condition]
    work_id = study_case["work_ids"][condition]
    view = store.inspect(intent_id)
    intent = view["intent"]
    work = next((item for item in view["work"]
                 if item["work_id"] == work_id), None)
    if work is None or work["revision_hash"] != intent["revision_hash"]:
        raise ValueError("preregistered predecessor work is missing or stale")
    details = work.get("details", {})
    frozen = {
        "study_protocol_version": study_case["protocol_version"],
        "preregistration_sha256": spec.preregistration_sha256,
        "case_token": study_case["case_token"],
        "source_review_ref": study_case["acceptance_ref"],
        "expertise_version": spec.expertise_version,
        "expertise_content_sha256": spec.expertise_sha256,
        "model_alias": study_case["model_alias"],
        "base_url": study_case["base_url"],
        "timeout_s": study_case["timeout_s"],
        "max_tokens": study_case["max_tokens"],
        "temperature": spec.temperature,
        "frozen_prompt_sha256": study_case["prompt_sha256"],
    }
    if details.get("condition") != condition or any(
            details.get(key) != value for key, value in frozen.items()):
        raise ValueError("predecessor work does not match this frozen paired protocol")
    prompt_path = Path(study_case["prompt_file"])
    if prompt_path.as_posix() not in intent["context_refs"] or prompt_path.as_posix() not in work["context_refs"]:
        raise ValueError("predecessor prompt is not registered on its work and intent")
    prompt_bytes = _read_bounded(prompt_path)
    if hashlib.sha256(prompt_bytes).hexdigest() != study_case["prompt_sha256"]:
        raise ValueError("predecessor Phase 2 prompt bytes changed")
    attempts = [item for item in view["attempts"] if item["work_id"] == work_id]
    if len(attempts) != 1 or attempts[0]["state"] != "terminal" or attempts[0]["outcome"] != "succeeded":
        raise ValueError("exact preregistered predecessor attempt is not one successful terminal run")
    state = store.materialize()
    attempt = state.attempts.get(attempts[0]["attempt_id"])
    if (attempt is None or attempt.revision_hash != intent["revision_hash"]
            or work.get("state") != "completed"):
        raise ValueError("predecessor attempt/work is stale or not completed")
    continuation_text = continuation.decode("utf-8")
    expected_prompt = (card + "\n\nPhase 2 task prompt:\n"
                       + prompt_bytes.decode("utf-8")
                       + "\n\nSaved continuation from Phase 1 (verbatim):\n"
                       + continuation_text)
    expected_expertise_sha: str | None = None
    if condition == "expertise":
        definition = _agent_reviewed_procedure(
            store, intent_id, intent["revision_hash"], spec=spec,
            require_active=True)
        expected_expertise_sha = definition["content_sha256"]
        expected_prompt += "\n\nResume procedure:\n" + definition["content"]
        if (len(attempt.expertise_pins) != 1
                or attempt.expertise_pins[0].get("expertise_id") != "resume-canonical-state"
                or attempt.expertise_pins[0].get("version") != spec.expertise_version
                or attempt.expertise_pins[0].get("scope_ref") != intent_id
                or attempt.expertise_pins[0].get("content_sha256") != expected_expertise_sha
                or attempt.expertise_pins[0].get("definition_ref") != definition["definition_ref"]):
            raise ValueError("predecessor attempt did not pin the exact reviewed procedure bytes")
    elif attempt.expertise_pins:
        raise ValueError("baseline predecessor unexpectedly pinned expertise")
    expected_input_sha = hashlib.sha256(expected_prompt.encode("utf-8")).hexdigest()
    outputs = []
    for evidence_ref in attempt.evidence_refs:
        evidence = state.evidence.get(evidence_ref)
        if evidence is not None and evidence.payload.get("source") == "model_output":
            outputs.append(evidence)
    if len(outputs) != 1:
        raise ValueError("predecessor does not have exactly one model-output evidence record")
    output = outputs[0]
    detail = json.loads(output.payload["detail"])
    expected_evidence = {
        "condition": condition,
        "study_protocol_version": study_case["protocol_version"],
        "preregistration_sha256": spec.preregistration_sha256,
        "case_token": study_case["case_token"],
        "source_review_ref": source_review_ref,
        "common_continuation_sha256": continuation_sha256,
        "return_card_sha256": study_case["return_card_sha256"],
        "model_input_sha256": expected_input_sha,
        "phase2_prompt_sha256": study_case["prompt_sha256"],
        "expertise_content_sha256": expected_expertise_sha,
        "model": study_case["model_alias"],
        "base_url": study_case["base_url"],
        "timeout_s": study_case["timeout_s"],
        "max_tokens": study_case["max_tokens"],
        "temperature": spec.temperature,
    }
    if (output.payload.get("revision_hash") != intent["revision_hash"]
            or output.payload.get("artifact_digest") is None
            or output.payload.get("method") != "guarded_tools_off_text_session"
            or any(detail.get(key) != value for key, value in expected_evidence.items())):
        raise ValueError("predecessor output evidence does not match the frozen run/input record")
    refs = output.payload.get("refs", [])
    if (source_review_ref not in refs
            or f"study/sha256/{study_case['return_card_sha256']}" not in refs):
        raise ValueError("predecessor output does not bind the common review and return card")
    output_refs = [ref for ref in refs if ref.startswith("study/sha256/")
                   and ref != f"study/sha256/{study_case['return_card_sha256']}"]
    if len(output_refs) != 1:
        raise ValueError("predecessor output artifact reference is missing or ambiguous")
    artifact = store.directory / output_refs[0]
    if study_case.get("protocol_version") in {5, 6, 7}:
        _v4_read_artifact(
            store, output.payload["artifact_digest"], refs,
            max_bytes=MAX_OUTPUT_BYTES)
    elif hashlib.sha256(artifact.read_bytes()).hexdigest() != output.payload["artifact_digest"]:
        raise ValueError("predecessor output artifact digest mismatch")


def _fail_started_attempt_before_dispatch(*, store: OutcomeStore,
                                           intent_id: str, work_id: str,
                                           attempt_id: str,
                                           revision_hash: str,
                                           reason: str) -> None:
    """Terminalize a started attempt when pin validation prevents dispatch."""
    work = store.materialize().work.get(work_id)
    protocol_version = (work.details.get("study_protocol_version")
                        if work is not None else None)
    detail = {"reason": reason, "attempt_id": attempt_id}
    if protocol_version in {5, 6, 7}:
        detail["protocol_version"] = protocol_version
    evidence = store.record_evidence(
        intent_id, source="study_dispatch_precondition_failure",
        evidence_id=f"{work_id}-{attempt_id}-pre-dispatch-failure",
        method="canonical_pin_preflight", coverage="dispatch_precondition",
        freshness="current", detail=json.dumps(detail, sort_keys=True),
        revision_hash=revision_hash, require_current_revision=True,
        idempotency_key=f"{work_id}-{attempt_id}-pre-dispatch-failure-evidence")
    _finish_study_attempt(
        store, intent_id, attempt_id, "failed", evidence["record_id"], None,
        idempotency_key=f"{work_id}-{attempt_id}-pre-dispatch-failure-finish")


def _finish_study_attempt(store: OutcomeStore, intent_id: str, attempt_id: str,
                          outcome: str, evidence_ref: str,
                          artifact_digest: str | None, *,
                          idempotency_key: str) -> None:
    """Finish v5/v6 attempts only with receipts bound to canonical starts."""
    state = store.materialize()
    attempt = state.attempts.get(attempt_id)
    work = state.work.get(attempt.work_id) if attempt is not None else None
    if work is None or work.details.get("study_protocol_version") not in {5, 6, 7}:
        store.finish_attempt(intent_id, attempt_id, outcome,
                             evidence_refs=[evidence_ref],
                             idempotency_key=idempotency_key)
        return
    starts = [record for record in state.records
              if record.event == "attempt.started"
              and record.payload.get("attempt_id") == attempt_id]
    if len(starts) != 1:
        raise ValueError("paired-study finish requires one canonical attempt start record")
    start = starts[0].payload
    claim = start.get("study_claim")
    request = start.get("study_request")
    if not isinstance(claim, dict) or not isinstance(request, dict):
        raise ValueError("paired-study attempt start is missing its request claim")
    version = work.details["study_protocol_version"]
    receipt = {
        "schema": f"ozagia.stage3_v{version}_native_dispatch_receipt.v1",
        "protocol_version": version,
        "registration_evidence_ref": claim["registration_evidence_ref"],
        "request_envelope_sha256": request["request_envelope_sha256"],
        "request_body_sha256": request["request_body_sha256"],
        "outcome": outcome,
        "evidence_ref": evidence_ref,
        "artifact_digest": artifact_digest,
    }
    store.finish_paired_study_attempt(
        intent_id, attempt_id, outcome, evidence_ref=evidence_ref,
        native_dispatch_receipt=receipt, idempotency_key=idempotency_key)


def _intent_work(store: OutcomeStore, intent_id: str, work_id: str, *,
                 retry_failed: bool = True) -> tuple[dict[str, Any], dict[str, Any]]:
    view = store.inspect(intent_id)
    intent = view["intent"]
    work = next((row for row in view["work"] if row["work_id"] == work_id), None)
    if work is None:
        raise ValueError("work item does not belong to the selected intent")
    if work["revision_hash"] != intent["revision_hash"]:
        raise ValueError("work item is not on the current intent revision")
    if work["state"] == "failed":
        if not retry_failed:
            raise ValueError("failed study work cannot be retried within the paired protocol")
        store.retry_work(intent_id, work_id,
                         idempotency_key=f"{work_id}-retry-{len(view['attempts']) + 1}")
        view = store.inspect(intent_id)
        intent = view["intent"]
        work = next(row for row in view["work"] if row["work_id"] == work_id)
    if work["state"] != "queued":
        raise ValueError("work item is not queued on the current intent revision")
    return intent, work


def _run_text(driver: Any, prompt: str, log_dir: Path,
              timeout_s: float, max_tokens: int, *,
              temperature: float = 0.0,
              allow_proxies: bool = True,
              system_prompt: str | None = None) -> dict[str, Any]:
    kwargs = {}
    if system_prompt is not None:
        kwargs["system_prompt"] = system_prompt
    return driver.run_text(prompt, timeout_s=timeout_s,
                           log_dir=log_dir, temperature=temperature,
                           max_tokens=max_tokens,
                           allow_proxies=allow_proxies, **kwargs)


def _failed_session(store: OutcomeStore, intent_id: str,
                    attempt_id: str, work_id: str, log_dir: Path,
                    result: dict[str, Any], revision_hash: str) -> None:
    """Preserve a failed request and terminalize its canonical attempt."""
    artifacts = []
    state = store.materialize()
    attempt = state.attempts.get(attempt_id)
    work = state.work.get(work_id)
    protocol_version = (work.details.get("study_protocol_version")
                        if attempt is not None and work is not None else None)
    for name in ("transcript.jsonl", "summary.json"):
        path = log_dir / name
        if path.is_file():
            try:
                data = (_read_regular_bounded(path, MAX_OUTPUT_BYTES)
                        if protocol_version in {5, 6, 7} else path.read_bytes())
            except ValueError:
                continue
            digest, ref = _put_artifact(store, data)
            artifacts.append({"name": name, "sha256": digest, "ref": ref})
    evidence = store.record_evidence(
        intent_id, source="model_session_failure",
        evidence_id=f"{work_id}-{attempt_id}-failure",
        artifact_digest=artifacts[-1]["sha256"] if artifacts else None,
        method="guarded_tools_off_text_session", coverage="failed_session",
        freshness="current", refs=[item["ref"] for item in artifacts],
        detail=json.dumps({"attempt_id": attempt_id, "artifacts": artifacts,
                           "stopped": result.get("stopped"),
                           "failure_class": (
                               "timeout" if result.get("stopped") == "timeout"
                               else "transport_error" if result.get("stopped") == "error"
                               else "incomplete_response"),
                           "error": result.get("driver_error"),
                           "tokens_in": result.get("tokens_in"),
                           "tokens_out": result.get("tokens_out"),
                           "finish_reason": result.get("finish_reason"),
                           "model_wall_s": result.get("model_wall_s"),
                           "cost_usd": result.get("cost_usd")}, sort_keys=True),
        revision_hash=revision_hash, require_current_revision=True,
        idempotency_key=f"{work_id}-{attempt_id}-failure-evidence")
    store.finish_attempt(
        intent_id, attempt_id, "failed",
        detail="tools-off text session did not return a complete answer",
        evidence_refs=[evidence["evidence_ref"]],
        idempotency_key=f"{work_id}-{attempt_id}-failed-finish")


def _require_answer(store: OutcomeStore, intent_id: str, work_id: str,
                    attempt_id: str, revision_hash: str, log_dir: Path,
                    result: dict[str, Any]) -> dict[str, Any]:
    transcript = result.get("transcript")
    output = transcript.encode("utf-8", errors="strict") if isinstance(transcript, str) else b""
    if (result.get("exit_code") != 0 or result.get("stopped") != "done"
            or not output.strip() or len(output) > MAX_OUTPUT_BYTES):
        _failed_session(store, intent_id, attempt_id, work_id, log_dir,
                        result, revision_hash)
        raise RuntimeError(
            f"tools-off model session failed: {result.get('driver_error') or result.get('stopped')}")
    return result


def _v4_registration_row(registration: dict[str, Any], case_token: str,
                        phase: str, condition: str) -> dict[str, Any]:
    matches = [row for row in registration["planned_works"]
               if row["case_token"] == case_token and row["phase"] == phase
               and row["condition"] == condition]
    if len(matches) != 1:
        raise ValueError("v4 registration does not contain one exact planned work")
    return matches[0]


def _v4_read_artifact(store: OutcomeStore, digest: str, refs: list[str], *,
                     max_bytes: int | None = None) -> bytes:
    ref = f"study/sha256/{digest}"
    if ref not in refs:
        raise ValueError("v4 evidence does not reference its content-addressed artifact")
    path = store.directory / ref
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("v4 evidence artifact is not a regular file")
            if max_bytes is not None and info.st_size > max_bytes:
                raise ValueError("v4 evidence artifact exceeds its byte limit")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(max_bytes + 1 if max_bytes is not None else -1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ValueError("v4 evidence artifact is missing") from exc
    if ((max_bytes is not None and len(data) > max_bytes)
            or _v4_sha256(data) != digest):
        raise ValueError("v4 evidence artifact digest mismatch")
    return data


def _v4_write_blind_zip(path: Path, *, manifest_bytes: bytes,
                        answers: list[dict[str, Any]], rubric_name: str,
                        rubric_bytes: bytes) -> bool:
    """Write a frozen scorer ZIP, or return False for the no-answer case."""
    if not answers:
        return False
    if len(answers) > 2:
        raise ValueError("scorer ZIP supports at most two returned answers")
    if [item["blinded_label"] for item in answers] not in (["X"], ["Y"], ["X", "Y"]):
        raise ValueError("scorer ZIP answers must be ordered X then Y")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        entries = [("manifest.json", manifest_bytes)] + [
            (answer["answer_file"], answer["bytes"]) for answer in answers] + [
                (rubric_name, rubric_bytes)]
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            info.comment = b""
            info.extra = b""
            archive.writestr(info, data, compress_type=zipfile.ZIP_STORED)
    return True


def validate_v4_score(score: dict[str, Any], *, answer_bytes: bytes,
                      rubric_bytes: bytes, report_bytes: bytes,
                      protocol_version: int = 4) -> dict[str, Any]:
    """Validate a blinded human score against returned bytes and frozen rubric."""
    try:
        rubric = json.loads(rubric_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("scoring rubric is malformed") from None
    required = {"schema_version", "case_token", "blinded_label", "answer_sha256",
                "rubric_sha256", "criteria", "continuation_use", "total_awarded",
                "max_points", "passed", "mandatory_completeness_gate_passed",
                "treatment_inference_limits", "scorer", "report_sha256"}
    if not isinstance(score, dict) or set(score) != required:
        raise ValueError("score fields differ from frozen schema")
    criteria = rubric["criteria"]
    ids = [item["criterion_id"] for item in criteria]
    rows = score["criteria"]
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise ValueError("score must cover every rubric criterion exactly once")
    if [row.get("criterion_id") for row in rows] != ids:
        raise ValueError("score criterion order/IDs differ from frozen rubric")
    if any(set(row) != {"criterion_id", "points_awarded", "finding"}
           or type(row["points_awarded"]) is not int
           or row["points_awarded"] not in (0, 1)
           or not isinstance(row["finding"], str) or not row["finding"].strip()
           for row in rows):
        raise ValueError("score criterion row is malformed")
    total = sum(row["points_awarded"] for row in rows)
    maximum = rubric["total_points"]
    gate = score["mandatory_completeness_gate_passed"]
    continuation = score["continuation_use"]
    if (protocol_version in {4, 5} and rubric["case_token"] == "CASE_B"
            and score.get("passed") is True
            and next(row for row in rows
                     if row["criterion_id"] == "b2_solved_acceleration")["points_awarded"] != 1):
        raise ValueError("Case B cannot pass without the solved-acceleration criterion")
    if (score["schema_version"] != "1.0"
            or score["case_token"] != rubric["case_token"]
            or score["blinded_label"] not in {"X", "Y"}
            or score["answer_sha256"] != _v4_sha256(answer_bytes)
            or score["rubric_sha256"] != _v4_sha256(rubric_bytes)
            or score["report_sha256"] != _v4_sha256(report_bytes)
            or score["total_awarded"] != total or score["max_points"] != maximum
            or not isinstance(gate, bool)
            or score["passed"] is not (total >= rubric["pass_threshold"] and gate)
            or not isinstance(score["treatment_inference_limits"], str)
            or not score["treatment_inference_limits"].strip()
            or not isinstance(score["scorer"], str) or not score["scorer"].strip()
            or not isinstance(continuation, dict)
            or set(continuation) != {"finding", "evidence", "excluded_from_numeric_total"}
            or continuation["finding"] not in {"supported", "not_supported", "not_assessable"}
            or not isinstance(continuation["evidence"], str)
            or continuation["excluded_from_numeric_total"] is not True):
        raise ValueError("score identity, totals, pass gate or pinned content mismatch")
    if protocol_version in {4, 5} and rubric["case_token"] == "CASE_B":
        solved = next(row for row in rows
                      if row["criterion_id"] == "b2_solved_acceleration")
        if score["passed"] and solved["points_awarded"] != 1:
            raise ValueError("Case B cannot pass without the solved-acceleration criterion")
    if score["passed"] and not gate:
        raise ValueError("score cannot pass without the mandatory completeness gate")
    return score


def record_v4_phase1_review(*, root: Path, registration_evidence_ref: str,
                            case_token: str, phase1_attempt_id: str,
                            output_evidence_ref: str, review_file: Path,
                            report_file: Path, actor: str,
                            idempotency_key: str,
                            protocol_version: int = 4) -> dict[str, Any]:
    """Validate and durably bind an independent review to exact Phase 1 bytes."""
    store = OutcomeStore(root, actor=f"v{protocol_version}-phase1-reviewer:{actor}")
    package = validate_v4_execution_package(
        project_root=root, protocol_version=protocol_version, include_phase1_rubrics=True,
        allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches_for_registration(
            store, registration_evidence_ref))
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_evidence_ref,
        package=package,
        allow_closed_stale_cases=_v4_closed_stale_cases_for_registration(
            store, registration_evidence_ref))
    source_row = _v4_registration_row(registration, case_token, "phase1", "source")
    state = store.materialize()
    source_intent = state.intent(source_row["intent_id"])
    attempt = state.attempts.get(phase1_attempt_id)
    if (source_intent.revision_hash != source_row["revision_hash"]
            or attempt is None or attempt.intent_id != source_row["intent_id"]
            or attempt.work_id != source_row["work_id"]
            or attempt.revision_hash != source_row["revision_hash"]
            or attempt.state != "terminal" or attempt.outcome != "succeeded"
            or output_evidence_ref not in attempt.evidence_refs):
        raise ValueError("v4 review requires this case's exact successful Phase 1 attempt")
    output_record = state.evidence.get(output_evidence_ref)
    if (output_record is None or output_record.intent_id != source_row["intent_id"]
            or output_record.payload.get("source") != "model_output"):
        raise ValueError("v4 Phase 1 output evidence is missing or misbound")
    output_digest = output_record.payload.get("artifact_digest")
    output_bytes = _v4_read_artifact(
        store, output_digest, output_record.payload.get("refs", []),
        max_bytes=MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)
    if protocol_version in {5, 6, 7}:
        raw_review = _read_bounded(review_file, MAX_OUTPUT_BYTES)
        report = _read_bounded(report_file, MAX_OUTPUT_BYTES)
    else:
        raw_review = review_file.read_bytes()
        report = report_file.read_bytes()
    review = json.loads(raw_review.decode("utf-8", errors="strict"))
    checked = validate_v4_phase1_review(
        package, case_token=case_token, output_bytes=output_bytes,
        source_revision_hash=source_row["revision_hash"], review=review,
        report_bytes=report)
    if checked["output_sha256"] != output_digest:
        raise ValueError("v4 Phase 1 review output digest differs from source evidence")
    review_digest, review_ref = _put_artifact(store, raw_review)
    report_digest, report_ref = _put_artifact(store, report)
    detail = {
        "study_id": registration["study_id"], "case_token": case_token,
        "verdict": checked["verdict"],
        "phase1_attempt_id": phase1_attempt_id,
        "source_revision_id_sha256": source_row["revision_hash"],
        "output_sha256": output_digest,
        "report_sha256": report_digest,
        "review_record_sha256": review_digest,
        "reviewer": checked["reviewer"],
        "reviewer_type": checked["reviewer_type"],
        "rubric_sha256": checked["rubric_sha256"],
        "prompt_sha256": checked["prompt_sha256"],
    }
    recorded = store.record_evidence(
        source_row["intent_id"], source="study_phase1_review",
        evidence_id=f"{registration['study_id']}-{case_token}-phase1-review",
        artifact_digest=review_digest, method="independent_phase1_review",
        coverage="phase1_review", freshness="current",
        refs=[review_ref, report_ref, output_record.record_id],
        detail=json.dumps(detail, sort_keys=True),
        revision_hash=source_row["revision_hash"],
        require_current_revision=True,
        idempotency_key=idempotency_key)
    if checked["verdict"] == "rejected":
        targets = []
        for condition in registration["condition_order_by_case"][case_token]:
            arm = _v4_registration_row(registration, case_token, "phase2", condition)
            targets.append({
                "intent_id": arm["intent_id"], "work_id": arm["work_id"],
                "revision_hash": arm["revision_hash"], "case_token": case_token,
                "condition": condition, "reason": "phase1_not_accepted",
                "gate_evidence_ref": recorded["evidence_ref"],
                "predecessor_attempt_id": None, "predecessor_evidence_ref": None,
                "runtime_binding_evidence_ref": None,
            })
        closure = store.skip_study_works(
            targets, study_id=registration["study_id"],
            static_manifest_sha256=registration["static_manifest_sha256"],
            registration_evidence_ref=registration_evidence_ref,
            registration_intent_id=registration["registration_intent_id"],
            idempotency_key=f"{registration['study_id']}-{case_token}-phase1-rejection-skip")
        return {**recorded, "pair_skip": closure}
    return recorded


def commit_v4_runtime_binding(*, root: Path,
                              registration_evidence_ref: str,
                              phase1_attempt_id: str,
                              output_evidence_ref: str,
                              review_evidence_ref: str,
                              case_token: str,
                              idempotency_key: str,
                              protocol_version: int = 4) -> dict[str, Any]:
    """Freeze exact Phase 2 bytes and commit them before either arm starts."""
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-controller")
    package = validate_v4_execution_package(
        project_root=root, protocol_version=protocol_version,
        allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches_for_registration(
            store, registration_evidence_ref))
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_evidence_ref,
        package=package,
        allow_closed_stale_cases=_v4_closed_stale_cases_for_registration(
            store, registration_evidence_ref))
    source_row = _v4_registration_row(registration, case_token, "phase1", "source")
    baseline_row = _v4_registration_row(registration, case_token, "phase2", "baseline")
    expertise_row = _v4_registration_row(registration, case_token, "phase2", "expertise")
    state = store.materialize()
    attempt = state.attempts.get(phase1_attempt_id)
    output_record = state.evidence.get(output_evidence_ref)
    review_record = state.evidence.get(review_evidence_ref)
    if (attempt is None or attempt.intent_id != source_row["intent_id"]
            or attempt.work_id != source_row["work_id"]
            or attempt.revision_hash != source_row["revision_hash"]
            or attempt.state != "terminal" or attempt.outcome != "succeeded"
            or output_evidence_ref not in attempt.evidence_refs
            or output_record is None or output_record.payload.get("source") != "model_output"
            or review_record is None or review_record.payload.get("source") != "study_phase1_review"):
        raise ValueError("v4 runtime binding requires the exact successful, reviewed Phase 1 output")
    output_digest = output_record.payload.get("artifact_digest")
    continuation = _v4_read_artifact(
        store, output_digest, output_record.payload.get("refs", []),
        max_bytes=MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)
    review_digest = review_record.payload.get("artifact_digest")
    review_bytes = _v4_read_artifact(
        store, review_digest, review_record.payload.get("refs", []),
        max_bytes=MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)
    try:
        review_detail = json.loads(review_record.payload["detail"])
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("v4 Phase 1 review evidence is malformed") from None
    if (review_detail.get("study_id") != registration["study_id"]
            or review_detail.get("case_token") != case_token
            or review_detail.get("phase1_attempt_id") != phase1_attempt_id
            or review_detail.get("verdict") != "passed"
            or review_detail.get("output_sha256") != output_digest
            or review_detail.get("review_record_sha256") != review_digest):
        raise ValueError("v4 Phase 1 review evidence does not bind accepted output")
    # Binding is an offline operation. Inspect the configured endpoint
    # directly; constructing a live driver here would either violate the
    # live-driver approval gate or tempt callers to weaken that gate.
    base_url = os.environ.get(NATIVE_BASE_URL_ENV, "").rstrip("/")
    if not base_url:
        raise ValueError(f"native endpoint configuration requires {NATIVE_BASE_URL_ENV}")
    endpoint = registration["endpoint"]
    if endpoint != (str(base_url).rstrip("/") + "/chat/completions"):
        raise ValueError("configured native endpoint differs from preregistration")
    binding = build_v4_runtime_binding(
        package, case_token=case_token, registration=registration,
        source_revision="current", source_revision_hash=source_row["revision_hash"],
        phase1_output=continuation, phase1_review_record=review_bytes,
        continuation=continuation, endpoint=endpoint,
        arm_order=registration["condition_order_by_case"][case_token],
        binding_recorded_utc=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    case_work_bindings = {
        "baseline": {key: baseline_row[key] for key in ("intent_id", "work_id", "revision_hash")},
        "expertise": {key: expertise_row[key] for key in ("intent_id", "work_id", "revision_hash")},
    }
    return store.commit_study_runtime_binding(
        binding, phase1_attempt_id=phase1_attempt_id,
        phase1_output_evidence_ref=output_evidence_ref,
        phase1_review_evidence_ref=review_evidence_ref,
        registration_evidence_ref=registration_evidence_ref,
        study_id=registration["study_id"],
        registration_intent_id=registration["registration_intent_id"],
        case_work_bindings=case_work_bindings,
        idempotency_key=idempotency_key)


def _require_v4_live_authority(*, live: bool, approval_reference: str,
                               protocol_version: int) -> None:
    if not study_protocol(protocol_version).live_dispatch_allowed:
        raise LiveRunNotApproved(f"v{protocol_version} live dispatch is disabled pending review")
    if not live or os.environ.get(LIVE_ENV) != "1":
        raise LiveRunNotApproved(
            "v4 dispatch requires --live and OZAGIA_EVAL_LIVE=1")
    if not isinstance(approval_reference, str) or not approval_reference.strip():
        raise LiveRunNotApproved(
            "v4 dispatch requires the approving person's recorded reference")


def _record_v4_preclaim_if_proven(*, store: OutcomeStore,
                                  registration: dict[str, Any],
                                  registration_ref: str, row: dict[str, Any],
                                  reason: str,
                                  runtime_binding_ref: str | None = None
                                  ) -> dict[str, Any]:
    return store.record_study_preclaim_failure(
        study_id=registration["study_id"], case_token=row["case_token"],
        phase=row["phase"], condition=row["condition"], reason_code=reason,
        registration_evidence_ref=registration_ref,
        runtime_binding_evidence_ref=(runtime_binding_ref
                                      if reason == "runtime_binding_invalid" else None),
        idempotency_key=f"{row['work_id']}-preclaim-{reason}")


def _close_v4_prompt_pin_mismatch(*, store: OutcomeStore,
                                 registration_ref: str, case_token: str,
                                 phase: str, condition: str, protocol_version: int
                                 ) -> dict[str, Any] | None:
    """Close only when canonical registration proves the selected prompt changed."""
    state = store.materialize()
    evidence = state.evidence.get(registration_ref)
    if evidence is None or evidence.payload.get("source") != "study_registration_committed":
        return None
    try:
        detail = json.loads(evidence.payload.get("detail") or "{}")
        study_id = detail["study_id"]
        canonical = state.study_registrations.get(study_id)
        registration = (canonical.payload["registration"]
                        if canonical is not None and canonical.record_id == registration_ref
                        else None)
        if registration is None:
            return None
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if registration["protocol_version"] != protocol_version:
        raise ValueError("study registration belongs to a different protocol version")
    row = _v4_registration_row(registration, case_token, phase, condition)
    prefix = "a" if case_token == "CASE_A" else "b"
    prompt_path = (store.root / study_protocol(protocol_version).package_relative
                   / f"case-{prefix}-{phase}-prompt.txt")
    observed = _observed_prompt_digest(prompt_path,
                                       protocol_version=protocol_version)
    if observed == row.get("prompt_sha256"):
        return None
    closure = _record_v4_preclaim_if_proven(
        store=store, registration=registration,
        registration_ref=registration_ref, row=row,
        reason="registered_request_pin_invalid")
    return {"case_token": case_token,
            **({"condition": condition} if phase == "phase2" else {}),
            "outcome": "preclaim_failed_no_attempt",
            "preclaim_failure_ref": closure["preclaim_failure_ref"]}


def _v4_closed_stale_cases(state: Any, study_id: str) -> set[str]:
    closed = {
        key[1] for key, record in state.study_preclaim_failures.items()
        if key[0] == study_id
        and record.payload.get("reason_code") == "stale_source_revision"
    }
    commit = state.study_registrations.get(study_id)
    if commit is None:
        return closed
    registration = commit.payload.get("registration", {})
    planned = registration.get("planned_works", [])
    for case in ("CASE_A", "CASE_B"):
        source = next((row for row in planned if row.get("case_token") == case
                       and row.get("phase") == "phase1"
                       and row.get("condition") == "source"), None)
        if (source is None
                or state.intent(source["intent_id"]).revision_hash == source["revision_hash"]):
            continue
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.intent_id == source["intent_id"]
                    and attempt.work_id == source["work_id"]]
        if (len(attempts) != 1 or attempts[0].state != "terminal"
                or attempts[0].outcome != "failed"
                or attempts[0].revision_hash != source["revision_hash"]):
            continue
        failures = [state.evidence[ref] for ref in attempts[0].evidence_refs
                    if ref in state.evidence
                    and state.evidence[ref].payload.get("source")
                    == "study_phase1_dispatch_failure"]
        if len(failures) != 1:
            continue
        try:
            detail = json.loads(failures[0].payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if (detail.get("attempt_id") != attempts[0].attempt_id
                or detail.get("failure_class") not in {
                    "transport_error", "timeout", "incomplete_response",
                    "preflight_failure", "pin_mismatch", "request_mismatch",
                    "secret_response_rejected", "persistence_failure"}):
            continue
        pair = {row["work_id"] for row in planned if row.get("case_token") == case
                and row.get("phase") == "phase2"}
        skip = [record for record in state.records
                if record.event == outcome_records.STUDY_WORK_SKIPPED
                and {target.get("work_id") for target
                     in record.payload.get("targets", [])} == pair
                and all(target.get("reason") == "phase1_terminal_failed"
                        and target.get("predecessor_attempt_id") == attempts[0].attempt_id
                        and target.get("predecessor_evidence_ref") == failures[0].record_id
                        for target in record.payload.get("targets", []))]
        if len(skip) == 1:
            closed.add(case)
    return closed


def _v4_closed_stale_cases_for_registration(store: OutcomeStore,
                                           registration_ref: str
                                           ) -> set[str]:
    state = store.materialize()
    evidence = state.evidence.get(registration_ref)
    try:
        study_id = json.loads(evidence.payload["detail"])["study_id"]
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
        return set()
    return _v4_closed_stale_cases(state, study_id)


def _v4_closed_prompt_mismatches(state: Any, study_id: str,
                                root: Path) -> set[str]:
    """Return only prompt names closed by matching canonical mismatch proof."""
    commit = state.study_registrations.get(study_id)
    if commit is None:
        return set()
    registration = commit.payload.get("registration", {})
    protocol = study_protocol(registration.get("protocol_version"))
    package = root / protocol.package_relative
    manifest_bytes = _read_package_artifact(package, "SHA256SUMS.txt", protocol.version)
    if _v4_sha256(manifest_bytes) != protocol.manifest_sha256:
        raise ValueError("v4 manifest changed after static verification")
    manifest_entries = {}
    for line in manifest_bytes.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        manifest_entries[name] = digest
    names: set[str] = set()
    for record in state.study_preclaim_failures.values():
        payload = record.payload
        if (payload.get("study_id") != study_id
                or payload.get("reason_code") != "registered_request_pin_invalid"):
            continue
        row = next((item for item in registration.get("planned_works", [])
                    if item.get("work_id") == payload.get("failed_work_id")), None)
        if row is None:
            continue
        prefix = "a" if row["case_token"] == "CASE_A" else "b"
        name = f"case-{prefix}-{row['phase']}-prompt.txt"
        expected = manifest_entries.get(name)
        proof = payload.get("failure_proof", {})
        path = package / name
        observed = _observed_prompt_digest(
            path, protocol_version=protocol.version)
        if (expected is not None and row.get("prompt_sha256") == expected
                and proof.get("expected_sha256") == expected
                and proof.get("observed_sha256") == observed
                and observed != expected):
            names.add(name)
    return names


def _v4_closed_prompt_mismatches_for_registration(
        store: OutcomeStore, registration_ref: str) -> set[str]:
    state = store.materialize()
    evidence = state.evidence.get(registration_ref)
    try:
        study_id = json.loads(evidence.payload["detail"])["study_id"]
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
        return set()
    return _v4_closed_prompt_mismatches(state, study_id, store.root)


def _v4_failure_class(error: BaseException, result: dict[str, Any] | None = None) -> str:
    if isinstance(error, V4PersistenceFailure):
        return "persistence_failure"
    stopped = (result or {}).get("stopped")
    if stopped == "timeout":
        return "timeout"
    if isinstance(error, FileNotFoundError):
        return "preflight_failure"
    return "transport_error" if result is not None else "preflight_failure"


def _record_v4_attempt_failure(*, store: OutcomeStore, registration: dict[str, Any],
                               registration_ref: str, row: dict[str, Any],
                               attempt_id: str, phase: str, error: BaseException,
                               result: dict[str, Any] | None = None,
                               runtime_binding_ref: str | None = None) -> dict[str, Any]:
    failure_class = _v4_failure_class(error, result)
    source = ("study_phase1_dispatch_failure" if phase == "phase1"
              else "study_phase2_dispatch_failure")
    detail = {
        "attempt_id": attempt_id, "failure_class": failure_class,
        "protocol_version": registration["protocol_version"],
        "stopped": (result or {}).get("stopped"),
        "error": str(error)[:1000],
        "tokens_in": (result or {}).get("tokens_in"),
        "tokens_out": (result or {}).get("tokens_out"),
        "finish_reason": (result or {}).get("finish_reason"),
        "model_wall_s": (result or {}).get("model_wall_s"),
    }
    start_state = store.materialize()
    start_record = next((record for record in start_state.records
                         if record.event == "attempt.started"
                         and record.payload.get("attempt_id") == attempt_id), None)
    if registration["protocol_version"] in {5, 6, 7} and start_record is not None:
        study_request = start_record.payload.get("study_request", {})
        detail.update({key: study_request.get(key) for key in (
            "request_envelope_sha256", "request_body_sha256")})
    evidence = store.record_evidence(
        row["intent_id"], source=source,
        evidence_id=f"{row['work_id']}-{attempt_id}-technical-failure",
        method=f"stage3_v{registration['protocol_version']}_tools_off_dispatch",
        coverage="technical_failure",
        freshness="current", detail=json.dumps(detail, sort_keys=True),
        # Failure evidence belongs to the immutable attempt revision. A user
        # revision made while transport was active must not leave that attempt
        # running merely because the current work revision moved on.
        revision_hash=row["revision_hash"], require_current_revision=False,
        idempotency_key=f"{attempt_id}-technical-failure")
    _finish_study_attempt(
        store, row["intent_id"], attempt_id, "failed", evidence["evidence_ref"], None,
        idempotency_key=f"{attempt_id}-technical-finish")
    if phase == "phase1":
        order = registration["condition_order_by_case"][row["case_token"]]
        targets = [{
            "intent_id": arm["intent_id"], "work_id": arm["work_id"],
            "revision_hash": arm["revision_hash"],
            "case_token": row["case_token"], "condition": condition,
            "reason": "phase1_terminal_failed", "gate_evidence_ref": None,
            "predecessor_attempt_id": attempt_id,
            "predecessor_evidence_ref": evidence["evidence_ref"],
            "runtime_binding_evidence_ref": None,
        } for condition in order
          for arm in [_v4_registration_row(registration, row["case_token"],
                                           "phase2", condition)]]
        store.skip_study_works(
            targets, study_id=registration["study_id"],
            static_manifest_sha256=registration["static_manifest_sha256"],
            registration_evidence_ref=registration_ref,
            registration_intent_id=registration["registration_intent_id"],
            idempotency_key=f"{attempt_id}-skip-phase2-pair")
    else:
        order = registration["condition_order_by_case"][row["case_token"]]
        position = order.index(row["condition"])
        if position + 1 < len(order):
            condition = order[position + 1]
            successor = _v4_registration_row(
                registration, row["case_token"], "phase2", condition)
            store.skip_study_works([{
                "intent_id": successor["intent_id"],
                "work_id": successor["work_id"],
                "revision_hash": successor["revision_hash"],
                "case_token": row["case_token"], "condition": condition,
                "reason": "predecessor_terminal_failed",
                "gate_evidence_ref": None,
                "predecessor_attempt_id": attempt_id,
                "predecessor_evidence_ref": evidence["evidence_ref"],
                "runtime_binding_evidence_ref": runtime_binding_ref,
            }], study_id=registration["study_id"],
                static_manifest_sha256=registration["static_manifest_sha256"],
                registration_evidence_ref=registration_ref,
                registration_intent_id=registration["registration_intent_id"],
                idempotency_key=f"{attempt_id}-skip-successor")
    return {"attempt_id": attempt_id, "outcome": "failed",
            "failure_evidence_ref": evidence["evidence_ref"],
            "failure_class": failure_class}


def _persist_v4_answer(*, store: OutcomeStore, row: dict[str, Any],
                       attempt_id: str, phase: str, output: bytes,
                       result: dict[str, Any], envelope_sha256: str,
                       approval_reference: str, protocol_version: int,
                       runtime_binding_ref: str | None = None) -> dict[str, Any]:
    try:
        return _persist_v4_answer_inner(
            store=store, row=row, attempt_id=attempt_id, phase=phase,
            output=output, result=result, envelope_sha256=envelope_sha256,
            approval_reference=approval_reference, protocol_version=protocol_version,
            runtime_binding_ref=runtime_binding_ref)
    except Exception as exc:
        raise V4PersistenceFailure(
            f"transport completed but canonical receipt persistence failed: {exc}") from exc


def _persist_v4_answer_inner(*, store: OutcomeStore, row: dict[str, Any],
                       attempt_id: str, phase: str, output: bytes,
                       result: dict[str, Any], envelope_sha256: str,
                       approval_reference: str, protocol_version: int,
                       runtime_binding_ref: str | None = None) -> dict[str, Any]:
    """Persist exact successful bytes and terminalize within the dispatch guard."""
    digest, ref = _put_artifact(store, output)
    detail = {
        "attempt_id": attempt_id, "case_token": row["case_token"],
        "protocol_version": protocol_version,
        "prompt_sha256": row["prompt_sha256"],
        "request_envelope_sha256": envelope_sha256,
        "request_body_sha256": result["request_body_sha256"],
        "approval_reference": approval_reference,
        "tokens_in": result.get("tokens_in"),
        "tokens_out": result.get("tokens_out"),
        "finish_reason": result.get("finish_reason"),
        "model_wall_s": result.get("model_wall_s"),
    }
    if phase == "phase2":
        detail["condition"] = row["condition"]
        detail["runtime_binding_ref"] = runtime_binding_ref
    evidence = store.record_evidence(
        row["intent_id"], source="model_output",
        evidence_id=f"{row['work_id']}-{attempt_id}-raw-output",
        artifact_digest=digest, method=f"stage3_v{protocol_version}_tools_off_transport",
        coverage=f"{phase}_raw_assistant_content", freshness="current", refs=[ref],
        detail=json.dumps(detail, sort_keys=True),
        revision_hash=row["revision_hash"], require_current_revision=True,
        idempotency_key=f"{attempt_id}-raw-output")
    _finish_study_attempt(
        store, row["intent_id"], attempt_id, "succeeded",
        evidence["evidence_ref"], digest,
        idempotency_key=f"{attempt_id}-finish-success")
    return {"case_token": row["case_token"],
            **({"condition": row["condition"]} if phase == "phase2" else {}),
            "attempt_id": attempt_id, "outcome": "succeeded",
            "output_evidence_ref": evidence["evidence_ref"],
            "output_sha256": digest}


def _ensure_v4_failed_attempt_closure(*, store: OutcomeStore,
                                      registration: dict[str, Any],
                                      registration_ref: str,
                                      row: dict[str, Any], attempt_id: str,
                                      phase: str,
                                      runtime_binding_ref: str | None = None
                                      ) -> dict[str, Any]:
    """Repair only the missing skip after an already terminal failed attempt."""
    state = store.materialize()
    attempt = state.attempts.get(attempt_id)
    if (attempt is None or attempt.state != "terminal"
            or attempt.outcome != "failed"
            or attempt.intent_id != row["intent_id"]
            or attempt.work_id != row["work_id"]):
        raise ValueError("v4 failure closure requires the exact terminal failed attempt")
    failures = [state.evidence[ref] for ref in attempt.evidence_refs
                if ref in state.evidence
                and state.evidence[ref].payload.get("source") in {
                    "study_phase1_dispatch_failure", "study_phase2_dispatch_failure"}]
    if len(failures) != 1:
        raise ValueError("terminal failed attempt lacks exact technical failure evidence")
    failure_ref = failures[0].record_id
    target_rows: list[dict[str, Any]] = []
    if phase == "phase1":
        for condition in registration["condition_order_by_case"][row["case_token"]]:
            target = _v4_registration_row(
                registration, row["case_token"], "phase2", condition)
            target_rows.append({
                "intent_id": target["intent_id"], "work_id": target["work_id"],
                "revision_hash": target["revision_hash"],
                "case_token": row["case_token"], "condition": condition,
                "reason": "phase1_terminal_failed", "gate_evidence_ref": None,
                "predecessor_attempt_id": attempt_id,
                "predecessor_evidence_ref": failure_ref,
                "runtime_binding_evidence_ref": None,
            })
    else:
        order = registration["condition_order_by_case"][row["case_token"]]
        position = order.index(row["condition"])
        if position + 1 < len(order):
            condition = order[position + 1]
            target = _v4_registration_row(
                registration, row["case_token"], "phase2", condition)
            target_rows.append({
                "intent_id": target["intent_id"], "work_id": target["work_id"],
                "revision_hash": target["revision_hash"],
                "case_token": row["case_token"], "condition": condition,
                "reason": "predecessor_terminal_failed", "gate_evidence_ref": None,
                "predecessor_attempt_id": attempt_id,
                "predecessor_evidence_ref": failure_ref,
                "runtime_binding_evidence_ref": runtime_binding_ref,
            })
    if not target_rows:
        return {"attempt_id": attempt_id, "outcome": "failed",
                "failure_evidence_ref": failure_ref,
                "recovered_terminal_receipt": True}
    existing = [record for record in state.records
                if record.event == outcome_records.STUDY_WORK_SKIPPED
                and any(target.get("work_id") in {
                    item["work_id"] for item in target_rows}
                        for target in record.payload.get("targets", []))]
    if existing:
        if len(existing) != 1 or set(target.get("work_id") for target in
                                     existing[0].payload.get("targets", [])) != {
                                         item["work_id"] for item in target_rows}:
            raise ValueError("v4 terminal failure has a partial or misbound skip record")
    else:
        try:
            store.skip_study_works(
                target_rows, study_id=registration["study_id"],
                static_manifest_sha256=registration["static_manifest_sha256"],
                registration_evidence_ref=registration_ref,
                registration_intent_id=registration["registration_intent_id"],
                idempotency_key=f"{attempt_id}-recovered-skip")
        except Exception as exc:
            return _write_v4_uncertain_receipt(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt_id, phase=phase,
                runtime_binding_ref=runtime_binding_ref, error=exc)
    return {"attempt_id": attempt_id, "outcome": "failed",
            "failure_evidence_ref": failure_ref,
            "recovered_terminal_receipt": True}


def _write_v4_uncertain_receipt(*, store: OutcomeStore,
                                registration: dict[str, Any],
                                registration_ref: str, row: dict[str, Any],
                                attempt_id: str, phase: str,
                                runtime_binding_ref: str | None,
                                error: BaseException) -> dict[str, Any]:
    """Write metadata only when canonical closure cannot be confirmed."""
    directory_path = store.directory / "study" / "uncertain"
    receipt = {
        "schema_version": "1.0", "status": "uncertain_no_redispatch",
        "study_id": registration["study_id"],
        "registration_evidence_ref": registration_ref,
        "work_id": row["work_id"], "intent_id": row["intent_id"],
        "registered_revision_hash": row["revision_hash"],
        "attempt_id": attempt_id, "phase": phase,
        "runtime_binding_evidence_ref": runtime_binding_ref,
        "error_type": type(error).__name__,
        "recorded_utc": datetime.now(timezone.utc).isoformat(),
    }
    target_name = f"{attempt_id}.json"
    data = (json.dumps(receipt, sort_keys=True, separators=(",", ":"))
            + "\n").encode("utf-8")
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root_fd = os.open(store.directory, directory_flags)
    study_fd = uncertain_fd = None
    temporary_name = None
    try:
        try:
            os.mkdir("study", 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        try:
            study_fd = os.open("study", directory_flags, dir_fd=root_fd)
        except OSError as exc:
            if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise ValueError("uncertain receipt parent must not be a symlink") from None
            raise
        try:
            os.mkdir("uncertain", 0o700, dir_fd=study_fd)
        except FileExistsError:
            pass
        try:
            uncertain_fd = os.open("uncertain", directory_flags, dir_fd=study_fd)
        except OSError as exc:
            if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise ValueError("uncertain receipt parent must not be a symlink") from None
            raise
        try:
            target_stat = os.stat(target_name, dir_fd=uncertain_fd,
                                  follow_symlinks=False)
        except FileNotFoundError:
            target_stat = None
        if target_stat is not None:
            if not stat.S_ISREG(target_stat.st_mode):
                raise ValueError("uncertain receipt target is not a regular file")
            read_fd = os.open(target_name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                              dir_fd=uncertain_fd)
            with os.fdopen(read_fd, "rb") as stream:
                try:
                    existing_receipt = json.loads(stream.read())
                except (TypeError, json.JSONDecodeError):
                    raise ValueError("uncertain receipt is malformed") from None
                expected_receipt = dict(receipt)
                existing_receipt.pop("recorded_utc", None)
                expected_receipt.pop("recorded_utc", None)
                if existing_receipt != expected_receipt:
                    raise ValueError("uncertain receipt already exists with different data")
        else:
            temporary_name = f".{attempt_id}.{secrets.token_hex(8)}.tmp"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            write_fd = os.open(temporary_name, flags, 0o600, dir_fd=uncertain_fd)
            with os.fdopen(write_fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, target_name,
                       src_dir_fd=uncertain_fd, dst_dir_fd=uncertain_fd)
            os.fsync(uncertain_fd)
            temporary_name = None
    finally:
        if temporary_name is not None and uncertain_fd is not None:
            try:
                os.unlink(temporary_name, dir_fd=uncertain_fd)
            except OSError:
                pass
        if uncertain_fd is not None:
            os.close(uncertain_fd)
        if study_fd is not None:
            os.close(study_fd)
        os.close(root_fd)
    return {"case_token": row["case_token"],
            **({"condition": row["condition"]} if phase == "phase2" else {}),
            "attempt_id": attempt_id, "outcome": "uncertain",
            "uncertain_receipt": (directory_path / target_name).as_posix(),
            "redispatch_allowed": False}


def _recover_v4_dispatch_error(*, store: OutcomeStore, registration: dict[str, Any],
                               registration_ref: str, row: dict[str, Any],
                               attempt_id: str, phase: str, error: BaseException,
                               result: dict[str, Any] | None,
                               runtime_binding_ref: str | None = None
                               ) -> dict[str, Any]:
    attempt = store.materialize().attempts.get(attempt_id)
    if attempt is None:
        raise ValueError("v4 dispatch attempt disappeared during error recovery") from None
    if attempt.state == "terminal":
        if attempt.outcome == "succeeded":
            outputs = [store.materialize().evidence[ref] for ref in attempt.evidence_refs
                       if ref in store.materialize().evidence
                       and store.materialize().evidence[ref].payload.get("source") == "model_output"]
            if len(outputs) == 1:
                return {"case_token": row["case_token"],
                        **({"condition": row["condition"]} if phase == "phase2" else {}),
                        "attempt_id": attempt_id, "outcome": "succeeded",
                        "output_evidence_ref": outputs[0].record_id,
                        "output_sha256": outputs[0].payload.get("artifact_digest"),
                        "recovered_terminal_receipt": True}
        if attempt.outcome == "failed":
            return _ensure_v4_failed_attempt_closure(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt_id, phase=phase,
                runtime_binding_ref=runtime_binding_ref)
        raise ValueError("v4 dispatch is terminal with an uncertain receipt; manual reconciliation required") from None
    if attempt.state != "running":
        raise ValueError("v4 dispatch is not recoverably running; manual reconciliation required") from None
    try:
        return _record_v4_attempt_failure(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row,
            attempt_id=attempt_id, phase=phase, error=error, result=result,
            runtime_binding_ref=runtime_binding_ref)
    except Exception as recovery_exc:
        recovery_error = recovery_exc
        try:
            latest = store.materialize().attempts.get(attempt_id)
        except Exception:
            latest = None
        if latest is not None and latest.state == "terminal" and latest.outcome == "failed":
            try:
                return _ensure_v4_failed_attempt_closure(
                    store=store, registration=registration,
                    registration_ref=registration_ref, row=row,
                    attempt_id=attempt_id, phase=phase,
                    runtime_binding_ref=runtime_binding_ref)
            except Exception as closure_error:
                recovery_error = closure_error
        return _write_v4_uncertain_receipt(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row,
            attempt_id=attempt_id, phase=phase,
            runtime_binding_ref=runtime_binding_ref, error=recovery_error)


def run_v4_phase1(*, root: Path, registration_ref: str, case_token: str,
                  log_dir: Path, live: bool, approval_reference: str,
                  protocol_version: int = 4) -> dict[str, Any]:
    """Dispatch one frozen Phase 1 source call after every live gate passes."""
    _require_v4_live_authority(live=live, approval_reference=approval_reference,
                               protocol_version=protocol_version)
    protocol = study_protocol(protocol_version)
    if case_token not in V4_CASE_TOKENS:
        raise ValueError("unknown v4 case token")
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-controller")
    request_pin_closure = _close_v4_prompt_pin_mismatch(
        store=store, registration_ref=registration_ref, case_token=case_token,
        phase="phase1", condition="source", protocol_version=protocol_version)
    if request_pin_closure is not None:
        return request_pin_closure
    package = validate_v4_execution_package(
        project_root=root, protocol_version=protocol_version,
        include_phase1_rubrics=True,
        allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches_for_registration(
            store, registration_ref))
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_ref, package=package,
        allow_stale_phase1_case=case_token,
        allow_closed_stale_cases=_v4_closed_stale_cases_for_registration(
            store, registration_ref))
    _require_current_v5_dispatch_review(store, registration)
    if case_token not in registration["case_order"]:
        raise ValueError("v4 case is not in the committed case order")
    row = _v4_registration_row(registration, case_token, "phase1", "source")
    prefix = "a" if case_token == "CASE_A" else "b"
    prompt_bytes = _read_package_artifact(
        Path(package["package_dir"]), f"case-{prefix}-phase1-prompt.txt",
        protocol_version)
    if _v4_sha256(prompt_bytes) != row["prompt_sha256"]:
        raise ValueError("v4 Phase 1 prompt changed after preflight; no attempt was claimed")
    expected = build_v4_request_envelope(
        package, endpoint=registration["endpoint"], user_message=prompt_bytes)
    if registration["endpoint"] != STUDY_MODEL_BASE_URL.rstrip("/") + "/chat/completions":
        raise ValueError("configured native endpoint differs from preregistration")
    # V6 requires every recoverable configuration/preflight check to pass
    # before spending the registered attempt. V4/V5 retain their historical
    # claim and dispatch ordering.
    driver = None
    if protocol_version in {6, 7}:
        driver = make_driver("native", live=True, model=registration["model_id"])
        if (driver.describe().get("base_url", "").rstrip("/") + "/chat/completions"
                != registration["endpoint"]):
            raise ValueError("configured native endpoint differs from preregistration")
        driver.preflight(local_only=True)
    try:
        attempt = store.start_attempt(
            row["intent_id"], row["work_id"],
            study_claim={"registration_evidence_ref": registration_ref,
                         "phase": "phase1", "case_token": case_token,
                         "condition": "source", "runtime_binding_evidence_ref": None},
            idempotency_key=f"{row['work_id']}-v{protocol_version}-start")
    except OutcomeStaleError:
        closure = _record_v4_preclaim_if_proven(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row,
            reason="stale_source_revision")
        return {"case_token": case_token,
                "outcome": "preclaim_failed_no_attempt",
                "preclaim_failure_ref": closure["preclaim_failure_ref"]}
    if attempt.get("duplicate") is True:
        existing = store.materialize().attempts.get(attempt["attempt_id"])
        if existing is not None and existing.state == "terminal" and existing.outcome == "failed":
            return _ensure_v4_failed_attempt_closure(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt["attempt_id"], phase="phase1")
        if existing is not None and existing.state != "terminal":
            return _write_v4_uncertain_receipt(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt["attempt_id"], phase="phase1",
                runtime_binding_ref=None,
                error=RuntimeError("existing attempt has uncertain dispatch status"))
        raise ValueError("duplicate v4 Phase 1 invocation is fenced; retries are prohibited")
    attempt_id = attempt["attempt_id"]
    try:
        if protocol_version in {5, 6, 7}:
            claimed = attempt.get("record", {}).get("payload", {}).get("study_request")
            expected_claim = {
                "request_envelope_sha256": expected["canonical_sha256"],
                "request_body_sha256": expected["transport_body_sha256"],
            }
            if claimed != expected_claim:
                raise ValueError("Phase 1 canonical request differs from the locked study claim")
        if driver is None:
            driver = make_driver("native", live=True, model=registration["model_id"])
            if (driver.describe().get("base_url", "").rstrip("/") + "/chat/completions"
                    != registration["endpoint"]):
                raise ValueError("configured native endpoint differs from preregistration")
            driver.preflight(local_only=True)
        result = driver.run_text(
            prompt_bytes.decode("utf-8", errors="strict"), timeout_s=300,
            log_dir=log_dir, temperature=0, max_tokens=protocol.max_completion_tokens,
            allow_proxies=False,
            **({"chat_template_kwargs": protocol.chat_template_kwargs}
               if protocol.chat_template_kwargs is not None else {}),
            system_prompt=package["system_prompt"].decode("utf-8", errors="strict"))
        if (result.get("request_body_sha256") != expected["transport_body_sha256"]
                or result.get("exit_code") != 0 or result.get("stopped") != "done"):
            raise ValueError("v4 Phase 1 transport did not complete the exact frozen request")
        raw = result.get("raw_transcript")
        if not isinstance(raw, str):
            raise ValueError("v4 Phase 1 transport did not preserve raw assistant bytes")
        output = raw.encode("utf-8", errors="strict")
        if not output.strip() or len(output) > MAX_OUTPUT_BYTES:
            raise ValueError("v4 Phase 1 output is empty or exceeds its byte cap")
        return _persist_v4_answer(
            store=store, row=row, attempt_id=attempt_id, phase="phase1",
            output=output, result=result,
            envelope_sha256=expected["canonical_sha256"],
            approval_reference=approval_reference, protocol_version=protocol_version)
    except BaseException as exc:
        return _recover_v4_dispatch_error(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row, attempt_id=attempt_id,
            phase="phase1", error=exc, result=locals().get("result"))


def run_v4_phase2_condition(*, root: Path, registration_ref: str,
                            runtime_binding_ref: str, case_token: str,
                            condition: str, log_dir: Path, live: bool,
                            approval_reference: str,
                            protocol_version: int = 4) -> dict[str, Any]:
    """Dispatch the next frozen Phase 2 condition through the claim fence."""
    _require_v4_live_authority(live=live, approval_reference=approval_reference,
                               protocol_version=protocol_version)
    protocol = study_protocol(protocol_version)
    if condition not in {"baseline", "expertise"}:
        raise ValueError("invalid v4 Phase 2 condition")
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-controller")
    request_pin_closure = _close_v4_prompt_pin_mismatch(
        store=store, registration_ref=registration_ref, case_token=case_token,
        phase="phase2", condition=condition, protocol_version=protocol_version)
    if request_pin_closure is not None:
        return request_pin_closure
    package = validate_v4_execution_package(
        project_root=root, protocol_version=protocol_version,
        allowed_prompt_mismatch_names=_v4_closed_prompt_mismatches_for_registration(
            store, registration_ref))
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_ref, package=package,
        allow_stale_phase1_case=case_token,
        allow_closed_stale_cases=_v4_closed_stale_cases_for_registration(
            store, registration_ref))
    _require_current_v5_dispatch_review(store, registration)
    binding_evidence = store.materialize().evidence.get(runtime_binding_ref)
    if (binding_evidence is None
            or binding_evidence.payload.get("source") != "study_runtime_binding_committed"
            or (protocol_version in {5, 6, 7} and binding_evidence.payload.get("schema")
                != outcome_records.STUDY_RUNTIME_BINDING_SCHEMA)):
        raise ValueError("v4 Phase 2 requires the committed runtime binding")
    binding_detail = json.loads(binding_evidence.payload["detail"])
    binding_digest = binding_detail["runtime_binding_sha256"]
    try:
        binding_bytes = _v4_read_artifact(
            store, binding_digest, binding_evidence.payload.get("refs", []),
            max_bytes=MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)
    except ValueError:
        closure = _record_v4_preclaim_if_proven(
            store=store, registration=registration,
            registration_ref=registration_ref,
            row=_v4_registration_row(registration, case_token,
                                     "phase2", condition),
            reason="runtime_binding_invalid",
            runtime_binding_ref=runtime_binding_ref)
        return {"case_token": case_token, "condition": condition,
                "outcome": "preclaim_failed_no_attempt",
                "preclaim_failure_ref": closure["preclaim_failure_ref"]}
    binding = json.loads(binding_bytes)
    case_bindings = binding_detail["case_work_bindings"]
    role = case_bindings[condition]
    row = _v4_registration_row(registration, case_token, "phase2", condition)
    if ({key: row[key] for key in ("intent_id", "work_id", "revision_hash")}
            != role):
        raise ValueError("runtime binding row differs from the frozen registration")
    output_evidence = store.materialize().evidence[
        binding_detail["phase1_output_evidence_ref"]]
    continuation = _v4_read_artifact(
        store, output_evidence.payload["artifact_digest"],
        output_evidence.payload.get("refs", []),
        max_bytes=MAX_OUTPUT_BYTES if protocol_version in {5, 6, 7} else None)
    messages = build_v4_phase2_user_messages(package, case_token, continuation)
    user_key = f"{condition}_user_message"
    user_message = messages[user_key]
    expected = build_v4_request_envelope(
        package, endpoint=registration["endpoint"], user_message=user_message)
    envelope_key = f"{condition}_canonical_request_envelope_sha256"
    if binding.get(envelope_key) != expected["canonical_sha256"]:
        raise ValueError("Phase 2 request envelope differs from committed runtime binding")
    if registration["endpoint"] != STUDY_MODEL_BASE_URL.rstrip("/") + "/chat/completions":
        raise ValueError("configured native endpoint differs from preregistration")
    driver = None
    if protocol_version in {6, 7}:
        driver = make_driver("native", live=True, model=registration["model_id"])
        if (driver.describe().get("base_url", "").rstrip("/") + "/chat/completions"
                != registration["endpoint"]):
            raise ValueError("configured native endpoint differs from preregistration")
        driver.preflight(local_only=True)
    study_claim = {"registration_evidence_ref": registration_ref,
                   "phase": "phase2", "case_token": case_token,
                   "condition": condition,
                   "runtime_binding_evidence_ref": runtime_binding_ref}
    try:
        attempt = store.start_attempt(
            row["intent_id"], row["work_id"],
            expertise_ids=( ["resume-canonical-state"] if condition == "expertise" else []),
            study_claim=study_claim,
            idempotency_key=f"{row['work_id']}-v{protocol_version}-start")
    except OutcomeStaleError:
        closure = _record_v4_preclaim_if_proven(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row,
            reason="stale_source_revision")
        return {"case_token": case_token, "condition": condition,
                "outcome": "preclaim_failed_no_attempt",
                "preclaim_failure_ref": closure["preclaim_failure_ref"]}
    if attempt.get("duplicate") is True:
        existing = store.materialize().attempts.get(attempt["attempt_id"])
        if existing is not None and existing.state == "terminal" and existing.outcome == "failed":
            return _ensure_v4_failed_attempt_closure(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt["attempt_id"], phase="phase2",
                runtime_binding_ref=runtime_binding_ref)
        if existing is not None and existing.state != "terminal":
            return _write_v4_uncertain_receipt(
                store=store, registration=registration,
                registration_ref=registration_ref, row=row,
                attempt_id=attempt["attempt_id"], phase="phase2",
                runtime_binding_ref=runtime_binding_ref,
                error=RuntimeError("existing attempt has uncertain dispatch status"))
        raise ValueError("duplicate v4 Phase 2 invocation is fenced; retries are prohibited")
    attempt_id = attempt["attempt_id"]
    try:
        if protocol_version in {5, 6, 7}:
            claimed = attempt.get("record", {}).get("payload", {}).get("study_request")
            expected_claim = {
                "request_envelope_sha256": expected["canonical_sha256"],
                "request_body_sha256": expected["transport_body_sha256"],
            }
            if claimed != expected_claim:
                raise ValueError("Phase 2 canonical request differs from the locked study claim")
        if driver is None:
            driver = make_driver("native", live=True, model=registration["model_id"])
            if (driver.describe().get("base_url", "").rstrip("/") + "/chat/completions"
                    != registration["endpoint"]):
                raise ValueError("configured native endpoint differs from preregistration")
            driver.preflight(local_only=True)
        result = driver.run_text(
            user_message.decode("utf-8", errors="strict"), timeout_s=300,
            log_dir=log_dir, temperature=0, max_tokens=protocol.max_completion_tokens,
            allow_proxies=False,
            **({"chat_template_kwargs": protocol.chat_template_kwargs}
               if protocol.chat_template_kwargs is not None else {}),
            system_prompt=package["system_prompt"].decode("utf-8", errors="strict"))
        if (result.get("request_body_sha256") != expected["transport_body_sha256"]
                or result.get("exit_code") != 0 or result.get("stopped") != "done"):
            raise ValueError("v4 Phase 2 transport did not complete the exact frozen request")
        raw = result.get("raw_transcript")
        if not isinstance(raw, str):
            raise ValueError("v4 Phase 2 transport did not preserve raw assistant bytes")
        output = raw.encode("utf-8", errors="strict")
        if not output.strip() or len(output) > MAX_OUTPUT_BYTES:
            raise ValueError("v4 Phase 2 output is empty or exceeds its byte cap")
        return _persist_v4_answer(
            store=store, row=row, attempt_id=attempt_id, phase="phase2",
            output=output, result=result,
            envelope_sha256=expected["canonical_sha256"],
            approval_reference=approval_reference, protocol_version=protocol_version,
            runtime_binding_ref=runtime_binding_ref)
    except BaseException as exc:
        return _recover_v4_dispatch_error(
            store=store, registration=registration,
            registration_ref=registration_ref, row=row, attempt_id=attempt_id,
            phase="phase2", error=exc, result=locals().get("result"),
            runtime_binding_ref=runtime_binding_ref)


def prepare_v4_registration(*, root: Path, study_id: str,
                            registration_intent_id: str, seed_hex: str,
                            endpoint: str,
                            work_roles: list[dict[str, str]],
                            protocol_version: int = 4) -> dict[str, Any]:
    """Build, but do not commit, a complete six-work v4 registration."""
    package = (validate_v4_execution_package() if protocol_version == 4
               else validate_v4_execution_package(project_root=root,
                                                  protocol_version=protocol_version))
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-registration-preparer")
    state = store.materialize()
    owner = state.intent(registration_intent_id)
    draws = v4_randomization_draws(seed_hex, protocol_version=protocol_version)
    if len(work_roles) != 6:
        raise ValueError("v4 registration preparation requires six work-role rows")
    planned = []
    for role in work_roles:
        if set(role) != {"case_token", "phase", "condition", "intent_id", "work_id"}:
            raise ValueError("v4 work role must bind case, phase, condition, intent and work")
        case, phase, condition = role["case_token"], role["phase"], role["condition"]
        row = _v4_registration_row(
            {"planned_works": [{**role,
                                "revision_hash": "",
                                "prompt_sha256": ""}]},
            case, phase, condition)
        intent = state.intent(row["intent_id"])
        work = state.work.get(row["work_id"])
        if work is None or work.intent_id != row["intent_id"]:
            raise ValueError("v4 planned work is missing or belongs to another intent")
        prompt_phase = "phase1" if phase == "phase1" else "phase2"
        prompt_sha = package["case_prompts"][case][f"{prompt_phase}_prompt_sha256"]
        planned.append({**role, "revision_hash": intent.revision_hash,
                        "prompt_sha256": prompt_sha})
    settings_digest = _v4_sha256(json.dumps(
        package["settings"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8"))
    registration = {
        "schema_version": "1.0", "protocol_version": protocol_version,
        "study_id": study_id,
        "registration_intent_id": registration_intent_id,
        "registration_intent_revision_hash": owner.revision_hash,
        "static_manifest_sha256": package["manifest_sha256"],
        "worker_settings_sha256": settings_digest,
        "treatment_procedure_sha256": package["procedure_sha256"],
        "seed_hex": seed_hex, "case_order": draws["case_order"],
        "condition_order_by_case": draws["condition_order_by_case"],
        "neutral_label_by_case": draws["neutral_label_by_case"],
        "endpoint": endpoint, "model_id": package["settings"]["model_id"],
        "planned_works": planned,
        "registration_created_utc": datetime.now(timezone.utc).isoformat().replace(
            "+00:00", "Z"),
        "call_ceiling": package["settings"]["call_ceiling"],
    }
    if protocol_version in {5, 6, 7}:
        system_bytes = _read_package_artifact(
            Path(package["package_dir"]), "worker-system.txt", protocol_version)
        registration["phase1_request_hashes"] = {}
        for case in ("CASE_A", "CASE_B"):
            user = _read_package_artifact(
                Path(package["package_dir"]),
                f"case-{case[-1].lower()}-phase1-prompt.txt", protocol_version)
            _, envelope, body = build_request(
                protocol_version, endpoint=endpoint, system=system_bytes, user=user)
            registration["phase1_request_hashes"][case] = {
                "request_envelope_sha256": _v4_sha256(envelope),
                "request_body_sha256": _v4_sha256(body),
            }
    validate_v4_registration(registration, package=package)
    for row in planned:
        work = state.work[row["work_id"]]
        if (work.details.get("study_id") != study_id
                or type(work.details.get("study_protocol_version")) is not int
                or work.details["study_protocol_version"] != protocol_version
                or work.details.get("case_token") != row["case_token"]
                or work.details.get("phase") != row["phase"]
                or work.details.get("condition") != row["condition"]
                or work.details.get("frozen_prompt_sha256") != row["prompt_sha256"]):
            raise ValueError("v4 work metadata does not match its registration role")
    return registration


def record_v5_registration_review(*, root: Path, intent_id: str,
                                  review_file: Path,
                                  idempotency_key: str) -> dict[str, Any]:
    """Record a review verdict only when it binds the current exact source set."""
    review_bytes = _read_bounded(review_file, MAX_OUTPUT_BYTES)
    try:
        review = json.loads(review_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("v5 exact-hash review must be UTF-8 JSON") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v5_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") not in {"pass", "fail"}
            or not isinstance(review.get("findings"), list)):
        raise ValueError("v5 exact-hash review fields are malformed")
    expected = stage3_v5_exact_review_hashes()
    request_path = STAGE3_V5_EXACT_REVIEW_REQUEST
    if (review.get("reviewed_hashes") != expected
            or review.get("review_request_sha256") != expected[request_path]):
        raise OutcomeStaleError(
            "v5 exact-hash review does not bind the current request and source hashes")
    store = OutcomeStore(root, actor="resumption-v5-review-recorder")
    state = store.materialize()
    owner = state.intent(intent_id)
    detail = json.dumps(review, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False)
    return store.record_evidence(
        intent_id, source="stage3_v5_exact_hash_review",
        method="independent_exact_hash_review", coverage="exact_hashes",
        detail=detail, revision_hash=owner.revision_hash,
        require_current_revision=True, actor=review["reviewer"],
        idempotency_key=idempotency_key)


def record_v6_registration_review(*, root: Path, intent_id: str,
                                  review_file: Path,
                                  idempotency_key: str) -> dict[str, Any]:
    """Record only a pass/fail receipt bound to the exact current v6 inventory."""
    review_bytes = _read_bounded(review_file, MAX_OUTPUT_BYTES)
    try:
        review = json.loads(review_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("v6 exact-hash review must be UTF-8 JSON") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v6_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") not in {"pass", "fail"}
            or not isinstance(review.get("findings"), list)):
        raise ValueError("v6 exact-hash review fields are malformed")
    expected = stage3_v6_exact_review_hashes()
    if (review.get("reviewed_hashes") != expected
            or review.get("review_request_sha256")
            != expected[STAGE3_V6_EXACT_REVIEW_REQUEST]):
        raise OutcomeStaleError("v6 review does not bind the current exact inventory")
    store = OutcomeStore(root, actor="resumption-v6-review-recorder")
    owner = store.materialize().intent(intent_id)
    return store.record_evidence(
        intent_id, source="stage3_v6_exact_hash_review",
        method="independent_exact_hash_review", coverage="exact_hashes",
        detail=json.dumps(review, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False),
        revision_hash=owner.revision_hash, require_current_revision=True,
        actor=review["reviewer"], idempotency_key=idempotency_key)


def record_v7_registration_review(*, root: Path, intent_id: str,
                                  review_file: Path,
                                  idempotency_key: str) -> dict[str, Any]:
    """Record only a pass/fail receipt bound to the exact current v7 inventory."""
    review_bytes = _read_bounded(review_file, MAX_OUTPUT_BYTES)
    try:
        review = json.loads(review_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("v7 exact-hash review must be UTF-8 JSON") from None
    required = {"schema", "reviewer", "reviewer_type", "verdict",
                "review_request_sha256", "reviewed_hashes", "findings"}
    if (not isinstance(review, dict) or set(review) != required
            or review.get("schema") != "ozagia.stage3_v7_exact_hash_review.v1"
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("reviewer_type") != "independent_agent"
            or review.get("verdict") not in {"pass", "fail"}
            or not isinstance(review.get("findings"), list)):
        raise ValueError("v7 exact-hash review fields are malformed")
    expected = stage3_v7_exact_review_hashes()
    if (review.get("reviewed_hashes") != expected
            or review.get("review_request_sha256")
            != expected[STAGE3_V7_EXACT_REVIEW_REQUEST]):
        raise OutcomeStaleError("v7 review does not bind the current exact inventory")
    store = OutcomeStore(root, actor="resumption-v7-review-recorder")
    owner = store.materialize().intent(intent_id)
    return store.record_evidence(
        intent_id, source="stage3_v7_exact_hash_review",
        method="independent_exact_hash_review", coverage="exact_hashes",
        detail=json.dumps(review, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False),
        revision_hash=owner.revision_hash, require_current_revision=True,
        actor=review["reviewer"], idempotency_key=idempotency_key)


def commit_v4_registration(*, root: Path, registration: dict[str, Any],
                           approval_reference: str,
                           protocol_version: int = 4,
                           review_evidence_ref: str | None = None) -> dict[str, Any]:
    """Commit a prepared registration after recording the approver reference."""
    if not isinstance(approval_reference, str) or not approval_reference.strip():
        raise ValueError("registration requires an existing approval reference")
    if registration.get("protocol_version") != study_protocol(protocol_version).version:
        raise ValueError("registration belongs to a different protocol version")
    if protocol_version in {5, 6, 7}:
        if not isinstance(review_evidence_ref, str) or not review_evidence_ref.strip():
            raise ValueError("paired-study registration requires exact-hash review evidence")
        store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-registration-controller")
        evidence = store.materialize().evidence.get(review_evidence_ref)
        review_source = f"stage3_v{protocol_version}_exact_hash_review"
        if evidence is None or evidence.payload.get("source") != review_source:
            raise ValueError("paired-study review evidence reference is not canonical")
        try:
            review = json.loads(evidence.payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            raise ValueError("v5 registration review evidence is malformed") from None
        registration["exact_hash_review"] = {
            "evidence_ref": review_evidence_ref,
            "review_request_sha256": review.get("review_request_sha256"),
        }
    elif review_evidence_ref is not None:
        raise ValueError("v4 registration does not accept the v5 review receipt")
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-registration-controller")
    return store.commit_study_registration(
        registration, approval_reference=approval_reference.strip(),
        idempotency_key=f"{registration['study_id']}-v{protocol_version}-registration")


def record_v4_score(*, root: Path, score_file: Path, answer_file: Path,
                    rubric_file: Path, report_file: Path,
                    packet_manifest_file: Path,
                    packet_release_ref: str, idempotency_key: str,
                    protocol_version: int = 4) -> dict[str, Any]:
    """Validate one blinded score against its released packet and record it."""
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-human-scorer")
    state = store.materialize()
    release = next((record for record in state.study_packet_releases.values()
                    if record.record_id == packet_release_ref), None)
    if release is None:
        raise ValueError("score requires a canonical packet release event")
    case = release.payload["case_token"]
    release_manifest = _v4_read_artifact(
        store, release.payload["manifest_sha256"], [release.payload["manifest_ref"]],
        max_bytes=MAX_OUTPUT_BYTES)
    manifest_bytes = _read_bounded(Path(packet_manifest_file), MAX_OUTPUT_BYTES)
    if manifest_bytes != release_manifest:
        raise ValueError("score manifest differs from canonical packet release bytes")
    manifest = json.loads(release_manifest)
    score_bytes = _read_bounded(Path(score_file), MAX_OUTPUT_BYTES)
    score = json.loads(score_bytes)
    answer = _read_bounded(Path(answer_file), MAX_OUTPUT_BYTES)
    rubric_bytes = _read_bounded(Path(rubric_file), MAX_OUTPUT_BYTES)
    report = _read_bounded(Path(report_file), MAX_OUTPUT_BYTES)
    if (manifest["case_token"] != case
            or release.payload["archive_sha256"] is None
            or manifest["answers"] != [
                {key: row[key] for key in ("blinded_label", "answer_file", "answer_sha256")}
                for row in manifest["answers"]]
            or rubric_file.name != manifest["rubric_file"]):
        raise ValueError("score files do not match canonical release manifest")
    registration_ref = release.payload["registration_ref"]
    registration_evidence = state.evidence.get(registration_ref)
    try:
        study_id = json.loads(registration_evidence.payload["detail"])["study_id"]
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("packet release registration is malformed") from None
    # Replay of the dedicated release event enforces global terminality. Only
    # now may the controller read the full scoring package.
    allowed_mismatches = _v4_closed_prompt_mismatches(
        state, study_id, root)
    package = validate_v4_package(
        project_root=root, protocol_version=protocol_version,
        allowed_prompt_mismatch_names=allowed_mismatches)
    package_dir = Path(package["package_dir"])
    if rubric_file.name != manifest["rubric_file"]:
        raise ValueError("score rubric filename differs from the released packet")
    frozen_rubric = _read_package_artifact(
        package_dir, manifest["rubric_file"], protocol_version)
    if rubric_bytes != frozen_rubric or _v4_sha256(rubric_bytes) != manifest["rubric_sha256"]:
        raise ValueError("score rubric differs from the released frozen rubric")
    answer_digest = _v4_sha256(answer)
    answer_row = next((row for row in manifest["answers"]
                       if row["blinded_label"] == score.get("blinded_label")), None)
    if (manifest["packet_status"] != "ready_to_score" or answer_row is None
            or answer_row["answer_sha256"] != answer_digest
            or answer_row["answer_file"] != Path(answer_file).name):
        raise ValueError("score answer is not one of the released blinded packet bytes")
    validate_v4_score(score, answer_bytes=answer, rubric_bytes=rubric_bytes,
                      report_bytes=report, protocol_version=protocol_version)
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_ref,
        package=validate_v4_execution_package(
            project_root=root, protocol_version=protocol_version,
            allowed_prompt_mismatch_names=allowed_mismatches),
        allow_closed_stale_cases=_v4_closed_stale_cases(state, study_id))
    if score.get("case_token") != case:
        raise ValueError("score case differs from released packet")
    condition = next((name for name, label in
                      registration["neutral_label_by_case"][case].items()
                      if label == score["blinded_label"]), None)
    if condition is None:
        raise ValueError("score label is absent from the frozen condition key")
    row = _v4_registration_row(registration, case, "phase2", condition)
    result = store.commit_study_score(
        release_ref=packet_release_ref, score_bytes=score_bytes,
        report_bytes=report, idempotency_key=idempotency_key)
    return {**result, "work_id": row["work_id"], "study_id": registration["study_id"]}


def make_v4_blind_packets(*, root: Path, registration_ref: str,
                          output_dir: Path, protocol_version: int = 4) -> dict[str, Any]:
    """Release scorer packets only after every registered work is terminal."""
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-scorer-packet-builder")
    state = store.materialize()
    registration_evidence = state.evidence.get(registration_ref)
    if registration_evidence is None:
        raise ValueError("v4 packet release requires a canonical registration")
    try:
        study_id = json.loads(registration_evidence.payload["detail"])["study_id"]
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("v4 registration detail is malformed") from None
    stale_closed_cases = _v4_closed_stale_cases(state, study_id)
    prompt_mismatches = _v4_closed_prompt_mismatches(
        state, study_id, root)
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_ref,
        package=validate_v4_execution_package(
            project_root=root, protocol_version=protocol_version,
            allowed_prompt_mismatch_names=prompt_mismatches),
        allow_closed_stale_cases=stale_closed_cases)
    state = store.materialize()
    terminal = {"completed", "failed", "cancelled", "skipped"}
    for row in registration["planned_works"]:
        work = state.work.get(row["work_id"])
        if work is None or work.state not in terminal:
            raise ValueError("v4 scoring material is embargoed until all six works are terminal")
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.intent_id == row["intent_id"]
                    and attempt.work_id == row["work_id"]]
        preclaim = state.study_preclaim_failures.get((
            registration["study_id"], row["case_token"], row["phase"],
            row["condition"]))
        preclaim_failed_work = (
            work.state == "failed" and not attempts and preclaim is not None
            and preclaim.payload.get("failed_work_id") == work.work_id)
        if work.state == "skipped" and attempts:
            raise ValueError("skipped v4 work must not have an attempt")
        if (work.state in {"completed", "failed"} and not preclaim_failed_work
                and len(attempts) != 1):
            raise ValueError("terminal v4 work must have exactly one attempt")
    # This opens Phase 2 rubrics and derivations, so it must stay below the
    # global all-six-terminal embargo above.
    package = validate_v4_package(
        project_root=root, protocol_version=protocol_version,
        allowed_prompt_mismatch_names=prompt_mismatches)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for case_token in registration["case_order"]:
        prefix = "a" if case_token == "CASE_A" else "b"
        rubric_name = f"case-{prefix}-phase2-rubric.json"
        rubric_bytes = _read_package_artifact(
            Path(package["package_dir"]), rubric_name, protocol_version)
        answers = []
        outcomes = []
        labels = registration["neutral_label_by_case"][case_token]
        source_row = _v4_registration_row(registration, case_token, "phase1", "source")
        source_attempts = [attempt for attempt in state.attempts.values()
                           if attempt.intent_id == source_row["intent_id"]
                           and attempt.work_id == source_row["work_id"]]
        phase1_status = "terminal_failed"
        phase1_failure_attempt_id = None
        phase1_failure_evidence_ref = None
        phase1_preclaim = state.study_preclaim_failures.get(
            (registration["study_id"], case_token, "phase1", "source"))
        if len(source_attempts) == 0 and phase1_preclaim is not None:
            phase1_status = "preclaim_failed"
            phase1_failure_evidence_ref = phase1_preclaim.record_id
        elif len(source_attempts) != 1:
            raise ValueError("terminal Phase 1 source must have exactly one attempt")
        elif (source_attempt := source_attempts[0]).outcome == "succeeded":
            reviews = []
            for evidence in state.evidence.values():
                if evidence.payload.get("source") != "study_phase1_review":
                    continue
                try:
                    detail = json.loads(evidence.payload.get("detail") or "{}")
                except (TypeError, json.JSONDecodeError):
                    continue
                if (detail.get("study_id") == registration["study_id"]
                        and detail.get("case_token") == case_token
                        and detail.get("phase1_attempt_id") == source_attempt.attempt_id):
                    reviews.append(evidence)
            if len(reviews) != 1:
                raise ValueError("terminal Phase 1 source needs exactly one review outcome")
            try:
                review_detail = json.loads(reviews[0].payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                raise ValueError("Phase 1 review evidence is malformed") from None
            if review_detail.get("verdict") == "passed":
                phase1_status = "accepted"
            elif review_detail.get("verdict") == "rejected":
                phase1_status = "rejected"
            else:
                raise ValueError("Phase 1 review verdict is not terminal")
        elif source_attempt.outcome == "failed":
            failures = [state.evidence[ref] for ref in source_attempt.evidence_refs
                        if ref in state.evidence
                        and state.evidence[ref].payload.get("source") ==
                        "study_phase1_dispatch_failure"]
            if len(failures) != 1:
                raise ValueError("failed Phase 1 source needs exact failure evidence")
            phase1_failure_attempt_id = source_attempt.attempt_id
            phase1_failure_evidence_ref = failures[0].record_id
        else:
            raise ValueError("Phase 1 source outcome is not terminal")
        for condition in registration["condition_order_by_case"][case_token]:
            row = _v4_registration_row(registration, case_token, "phase2", condition)
            work = state.work[row["work_id"]]
            attempts = [attempt for attempt in state.attempts.values()
                        if attempt.intent_id == row["intent_id"]
                        and attempt.work_id == row["work_id"]]
            evidence_refs = []
            answer_digest = None
            reason = ""
            if work.state == "completed":
                attempt = attempts[0]
                outputs = [state.evidence[ref] for ref in attempt.evidence_refs
                           if ref in state.evidence
                           and state.evidence[ref].payload.get("source") == "model_output"]
                if len(outputs) != 1:
                    raise ValueError("successful v4 Phase 2 work must have one output")
                output = outputs[0]
                raw_digest = output.payload.get("artifact_digest")
                raw = _v4_read_artifact(
                    store, raw_digest, output.payload.get("refs", []),
                    max_bytes=(MAX_OUTPUT_BYTES
                               if protocol_version in {5, 6, 7} else None))
                if not raw or raw.strip() == b"":
                    raise ValueError("successful v4 answer artifact is empty")
                label = labels[condition]
                answer_digest = raw_digest
                answers.append({"blinded_label": label,
                                "answer_file": f"answer-{label}.txt",
                                "answer_sha256": raw_digest,
                                "bytes": raw})
                evidence_refs = [output.record_id]
                disposition = "terminal_succeeded"
            elif work.state == "failed":
                preclaim = state.study_preclaim_failures.get(
                    (registration["study_id"], case_token, "phase2", condition))
                if not attempts and preclaim is not None:
                    evidence_refs = [preclaim.record_id]
                    disposition = "preclaim_failed_no_attempt"
                    reason = preclaim.payload["reason_code"]
                else:
                    attempt = attempts[0]
                    evidence_refs = list(attempt.evidence_refs)
                    disposition = "terminal_failed"
                    reason = "technical failure; correctness was not scored"
            else:
                disposition = "skipped_no_attempt"
                if phase1_status == "rejected":
                    reason = "phase1_not_accepted"
                elif phase1_status == "preclaim_failed":
                    reason = "phase1_preclaim_failed"
                elif phase1_status == "terminal_failed":
                    reason = "phase1_terminal_failed"
                else:
                    reason = "predecessor_terminal_failed"
                skip_records = [record for record in state.records
                                    if ((record.event == outcome_records.STUDY_WORK_SKIPPED
                                         and any(target.get("work_id") == row["work_id"]
                                                 for target in record.payload.get("targets", [])))
                                        or (record.event == outcome_records.STUDY_PRECLAIM_FAILED
                                            and row["work_id"] in record.payload.get(
                                                "target_work_ids", [])))]
                if len(skip_records) != 1:
                    raise ValueError("skipped arm must have one canonical skip event")
                if skip_records[0].event == outcome_records.STUDY_PRECLAIM_FAILED:
                    reason = ("phase1_preclaim_failed"
                              if skip_records[0].payload.get("phase") == "phase1"
                              else "predecessor_preclaim_failed")
                evidence_refs = [skip_records[0].record_id]
            outcomes.append({"condition": condition, "disposition": disposition,
                             "work_id": row["work_id"],
                             "evidence_refs": evidence_refs,
                             "answer_sha256": answer_digest,
                             "reason": reason})
        # Scorer ZIP ordering is neutral and fixed (X, then Y); the manifest
        # keeps the preassigned labels and never relabels a lone answer.
        answer_by_label = {answer["blinded_label"]: answer for answer in answers}
        answers = [answer_by_label[label] for label in ("X", "Y")
                   if label in answer_by_label]
        manifest = {
            "schema_version": "1.0", "case_token": case_token,
            "packet_status": "ready_to_score" if answers else "no_answers",
            "rubric_file": rubric_name,
            "rubric_sha256": _v4_sha256(rubric_bytes),
            "answers": [{key: answer[key] for key in (
                "blinded_label", "answer_file", "answer_sha256")} for answer in answers],
            "condition_key_included": False,
            "controller_dispositions_included": False,
            "blinding_caveat": (
                "Labels conceal condition identifiers in packet metadata; wording may still reveal treatment."),
        }
        case_dir = output_dir / case_token.lower()
        case_dir.mkdir(parents=True, exist_ok=True)
        manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
        manifest_path = case_dir / "manifest.json"
        manifest_path.write_bytes(manifest_bytes)
        zip_path = case_dir / f"{case_token.lower()}-blind-scoring.zip"
        if _v4_write_blind_zip(zip_path, manifest_bytes=manifest_bytes,
                               answers=answers, rubric_name=rubric_name,
                               rubric_bytes=rubric_bytes):
            packet_ref = zip_path.as_posix()
            archive_bytes = _read_regular_bounded(
                zip_path, 4 * MAX_OUTPUT_BYTES)
        else:
            packet_ref = None
            archive_bytes = None
        controller_outcomes = {
            "schema_version": "1.0", "case_token": case_token,
            "phase1_status": phase1_status,
            "phase1_failure_attempt_id": phase1_failure_attempt_id,
            "phase1_failure_evidence_ref": phase1_failure_evidence_ref,
            "arm_outcomes": outcomes,
            "recorded_before_scoring": True,
        }
        validate_v4_controller_outcomes(
            controller_outcomes, expected_case_token=case_token,
            expected_arm_order=registration["condition_order_by_case"][case_token])
        packet_release = store.commit_study_packet_release(
            registration_ref=registration_ref, case_token=case_token,
            manifest_bytes=manifest_bytes, archive_bytes=archive_bytes,
            controller_outcomes=controller_outcomes,
            idempotency_key=f"{registration['study_id']}-{case_token}-packet-release")
        outcomes_path = case_dir / "controller-outcomes.json"
        outcomes_path.write_text(json.dumps(controller_outcomes, sort_keys=True,
                                            indent=2) + "\n", encoding="utf-8")
        results.append({"case_token": case_token,
                        "packet_status": manifest["packet_status"],
                        "packet_manifest": manifest_path.as_posix(),
                        "scorer_zip": packet_ref,
                        "packet_release_ref": packet_release["release_ref"],
                        "answer_count": len(answers),
                        "controller_outcomes": outcomes_path.as_posix()})
    return {"study_id": registration["study_id"], "cases": results}


def make_v4_condition_key(*, root: Path, registration_ref: str,
                          output_file: Path, protocol_version: int = 4) -> dict[str, Any]:
    """Release condition labels only after every returned answer is scored."""
    store = OutcomeStore(root, actor=f"resumption-v{protocol_version}-condition-key-controller")
    state = store.materialize()
    evidence = state.evidence.get(registration_ref)
    try:
        study_id = json.loads(evidence.payload["detail"])["study_id"]
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("condition key requires the canonical registration") from None
    prompt_mismatches = _v4_closed_prompt_mismatches(
        state, study_id, root)
    package = validate_v4_execution_package(
        project_root=root, protocol_version=protocol_version,
        allowed_prompt_mismatch_names=prompt_mismatches)
    registration = load_v4_registration(
        store, registration_evidence_ref=registration_ref, package=package,
        allow_closed_stale_cases=_v4_closed_stale_cases(state, study_id))
    state = store.materialize()
    entries = []
    for case in registration["case_order"]:
        release = state.study_packet_releases.get((registration["study_id"], case))
        if release is None:
            raise ValueError("condition key requires packet release for both cases")
        for answer in release.payload["answers"]:
            score = state.study_scores.get((registration["study_id"], case,
                                            answer["blinded_label"]))
            if score is None:
                raise ValueError("condition key remains held until every answer has a score")
            entries.append({
                "case_token": case,
                "blinded_label": answer["blinded_label"],
                "answer_sha256": answer["answer_sha256"],
                "condition": answer["condition"],
                "work_id": answer["work_id"],
                "evidence_refs": [answer["output_evidence_ref"], score.record_id],
            })
    key = {"schema_version": "1.0", "status": "held_controller_side",
           "release_rule": "only after scorer outputs and report digests are frozen",
           "entries": entries}
    output = Path(output_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(key, sort_keys=True, indent=2) + "\n",
                      encoding="utf-8")
    return {"study_id": registration["study_id"],
            "condition_key_file": output.as_posix(), "entries": len(entries)}


def run_source(*, root: Path, intent_id: str, work_id: str,
               prompt_file: Path, expected_sha256: str, log_dir: Path,
               timeout_s: float | None = None, max_tokens: int | None = None,
               protocol_version: int = DEFAULT_PROTOCOL_VERSION,
               live: bool = False) -> dict[str, Any]:
    """Run one common Phase 1 source and journal its output and metrics."""
    spec = protocol_spec(protocol_version)
    if timeout_s is None:
        timeout_s = spec.phase1_api_timeout_s
    if max_tokens is None:
        max_tokens = spec.phase1_api_max_tokens
    if live is not True or os.environ.get(LIVE_ENV) != "1":
        raise LiveRunNotApproved(
            f"resumption model calls require --live and {LIVE_ENV}=1")
    prompt_bytes = _read_bounded(prompt_file)
    if hashlib.sha256(prompt_bytes).hexdigest() != expected_sha256:
        raise ValueError("frozen Phase 1 prompt digest does not match")
    store = OutcomeStore(root, actor="resumption-study-controller")
    intent, work = _intent_work(store, intent_id, work_id)
    if prompt_file.as_posix() not in intent["context_refs"] or prompt_file.as_posix() not in work["context_refs"]:
        raise ValueError("frozen prompt is not registered in canonical intent and work")
    if (work.get("details", {}).get("role") != "common-phase1-source"
            or work.get("details", {}).get("frozen_prompt_sha256") != expected_sha256):
        raise ValueError("canonical Phase 1 work metadata does not match this study prompt")
    attempt_number = len(store.inspect(intent_id)["attempts"]) + 1
    queued = store.queue_attempt(intent_id, work_id,
                                 expected_revision_hash=intent["revision_hash"],
                                 idempotency_key=f"{work_id}-model-queue-{attempt_number}")
    started = store.start_attempt(intent_id, work_id,
                                  attempt_id=queued["attempt_id"],
                                  expertise_ids=[],
                                  revision_hash=intent["revision_hash"],
                                  idempotency_key=f"{work_id}-{queued['attempt_id']}-model-start")
    if spec.phase1_model_alias is None:
        driver = make_driver("native", live=live)
    else:
        driver = make_driver("native", live=live, model=spec.phase1_model_alias)
    result = _run_text(driver, prompt_bytes.decode("utf-8"), log_dir,
                       timeout_s, max_tokens, temperature=spec.temperature)
    result = _require_answer(store, intent_id, work_id, started["attempt_id"],
                             intent["revision_hash"], log_dir, result)
    output = result["transcript"].encode("utf-8")
    digest, ref = _put_artifact(store, output)
    evidence = store.record_evidence(
        intent_id, source="model_output",
        evidence_id=f"{work_id}-{started['attempt_id']}-output",
        artifact_digest=digest, method="guarded_tools_off_text_session",
        coverage="phase1_continuation", freshness="current", refs=[ref],
        detail=json.dumps({"attempt_id": started["attempt_id"],
                           "prompt_sha256": expected_sha256,
                           "tokens_in": result.get("tokens_in"),
                           "tokens_out": result.get("tokens_out"),
                           "finish_reason": result.get("finish_reason"),
                           "model_wall_s": result.get("model_wall_s"),
                           "cost_usd": result.get("cost_usd")}, sort_keys=True),
        revision_hash=intent["revision_hash"], require_current_revision=True,
        idempotency_key=f"{work_id}-{started['attempt_id']}-output-evidence")
    store.finish_attempt(intent_id, started["attempt_id"], "succeeded",
                         evidence_refs=[evidence["record_id"]],
                         require_current_evidence=True,
                         idempotency_key=f"{work_id}-{started['attempt_id']}-model-finish")
    record_measurement(
        store, intent_id, kind="interruption",
        measurement_id=f"{work_id}-{started['attempt_id']}-pause",
        run_id=f"{work_id}-{started['attempt_id']}-run",
        observed_at_ms=time.time_ns() // 1_000_000,
        revision_hash=intent["revision_hash"], related_id=started["attempt_id"])
    return {"intent_id": intent_id, "attempt_id": started["attempt_id"],
            "evidence_ref": evidence["record_id"], "artifact_ref": ref,
            "artifact_sha256": digest, "tokens_in": result.get("tokens_in"),
            "tokens_out": result.get("tokens_out"),
            "finish_reason": result.get("finish_reason"),
            "model_wall_s": result.get("model_wall_s"),
            "cost_usd": result.get("cost_usd"),
            "model": driver.describe().get("model"),
            "driver_artifacts": result.get("artifact_sha256")}


def accept_source(*, root: Path, intent_id: str, evidence_ref: str,
                  rubric_file: Path) -> dict[str, Any]:
    """TTY-confirm that a human independently accepted a Phase 1 continuation."""
    store = OutcomeStore(root, actor="resumption-study-reviewer")
    state = store.materialize()
    source = state.evidence.get(evidence_ref)
    if source is None or source.intent_id != intent_id:
        raise ValueError("Phase 1 output evidence does not exist on this intent")
    if source.payload.get("source") != "model_output":
        raise ValueError("selected evidence is not a model output")
    artifact_digest = source.payload.get("artifact_digest")
    refs = source.payload.get("refs") or []
    if len(refs) != 1:
        raise ValueError("Phase 1 output must resolve to exactly one artifact")
    protocol_version = _protocol_version_for_evidence(state, evidence_ref)
    artifact = store.directory / refs[0]
    if protocol_version in {5, 6, 7}:
        raw = _v4_read_artifact(
            store, artifact_digest, refs, max_bytes=MAX_OUTPUT_BYTES)
    else:
        raw = artifact.read_bytes()
        if hashlib.sha256(raw).hexdigest() != artifact_digest:
            raise ValueError("Phase 1 output artifact digest mismatch")
    rubric_bytes = _read_bounded(rubric_file)
    rubric_digest = hashlib.sha256(rubric_bytes).hexdigest()
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("Phase 1 acceptance requires a local interactive terminal")
    print(f"Review the Phase 1 output at {artifact} against rubric {rubric_file}.", file=sys.stderr)
    print(f"intent={intent_id} output_sha256={artifact_digest}", file=sys.stderr)
    print(f"rubric_sha256={rubric_digest}", file=sys.stderr)
    phrase = f"ACCEPT PHASE1 {intent_id} {artifact_digest} {rubric_digest}"
    print(f"Type exactly {phrase!r}: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise ValueError("acceptance phrase did not match; no review evidence recorded")
    uid = os.getuid() if hasattr(os, "getuid") else os.getlogin()
    accepted = store.record_evidence(
        intent_id, source="human_phase1_review", evidence_id=f"{intent_id}-accepted",
        artifact_digest=artifact_digest, method="local_tty_exact_digest_confirmation",
        coverage="phase1_completeness", freshness="current",
        detail=json.dumps({"accepted_output_sha256": artifact_digest,
                           "rubric_sha256": rubric_digest,
                           "reviewer": f"local-tty-uid:{uid}"}, sort_keys=True),
        revision_hash=source.payload["revision_hash"], require_current_revision=True,
        refs=[evidence_ref, rubric_file.as_posix()],
        actor=f"local-tty-uid:{uid}", idempotency_key=f"{intent_id}-human-acceptance-v1")
    return accepted


def record_agent_source_review(*, root: Path, intent_id: str, evidence_ref: str,
                               rubric_file: Path, review_file: Path,
                               reviewer: str) -> dict[str, Any]:
    """Record a separate agent's digest-bound rubric decision in the journal.

    The review file is authored by the reviewing agent and must contain a
    passing verdict plus criterion-level findings. This never claims human
    approval; the reviewer identity and exact report bytes are preserved.
    """
    reviewer = reviewer.strip()
    if not reviewer or len(reviewer) > 200:
        raise ValueError("reviewer identity must be 1..200 characters")
    store = OutcomeStore(root, actor=f"agent-reviewer:{reviewer}")
    state = store.materialize()
    source = state.evidence.get(evidence_ref)
    if source is None or source.intent_id != intent_id:
        raise ValueError("Phase 1 output evidence does not exist on this intent")
    if source.payload.get("source") != "model_output":
        raise ValueError("selected evidence is not a model output")
    output_digest = source.payload.get("artifact_digest")
    refs = source.payload.get("refs") or []
    if len(refs) != 1:
        raise ValueError("Phase 1 output must resolve to exactly one artifact")
    protocol_version = _protocol_version_for_evidence(state, evidence_ref)
    artifact = store.directory / refs[0]
    if protocol_version in {5, 6, 7}:
        _v4_read_artifact(store, output_digest, refs, max_bytes=MAX_OUTPUT_BYTES)
    elif hashlib.sha256(artifact.read_bytes()).hexdigest() != output_digest:
        raise ValueError("Phase 1 output artifact digest mismatch")
    rubric_bytes = _read_bounded(rubric_file)
    rubric_digest = hashlib.sha256(rubric_bytes).hexdigest()
    review_bytes = _read_bounded(review_file)
    review = json.loads(review_bytes)
    if (not isinstance(review, dict) or review.get("reviewer") != reviewer
            or review.get("reviewer_type") != "independent agent"
            or review.get("verdict") != "pass"
            or not isinstance(review.get("criteria"), list)
            or not review["criteria"]):
        raise ValueError(
            "agent review must identify the reviewer and include verdict=pass with criterion findings")
    if any(not isinstance(item, dict) or not item.get("criterion")
           or not item.get("finding") for item in review["criteria"]):
        raise ValueError("agent review criteria need a name and finding")
    report_digest, report_ref = _put_artifact(store, review_bytes)
    accepted = store.record_evidence(
        intent_id, source="independent_agent_review",
        evidence_id=f"{intent_id}-agent-reviewed",
        artifact_digest=output_digest, method="independent_digest_bound_rubric_review",
        coverage="phase1_completeness", freshness="current",
        detail=json.dumps({"accepted_output_sha256": output_digest,
                           "rubric_sha256": rubric_digest,
                           "review_report_sha256": report_digest,
                           "reviewer": reviewer,
                           "verdict": review["verdict"]}, sort_keys=True),
        revision_hash=source.payload["revision_hash"], require_current_revision=True,
        refs=[evidence_ref, report_ref], actor=f"agent-reviewer:{reviewer}",
        idempotency_key=f"{intent_id}-agent-review-{report_digest}")
    return accepted


def record_agent_expertise_review(*, root: Path, intent_id: str,
                                  expertise_id: str, version: int,
                                  scope_ref: str, review_file: Path,
                                  reviewer: str,
                                  protocol_version: int = DEFAULT_PROTOCOL_VERSION
                                  ) -> dict[str, Any]:
    """Record an independent task-fit review for one exact inactive version."""
    spec = protocol_spec(protocol_version)
    reviewer = reviewer.strip()
    if not reviewer or len(reviewer) > 200:
        raise ValueError("reviewer identity must be 1..200 characters")
    store = OutcomeStore(root, actor=f"agent-reviewer:{reviewer}")
    matches = [item for item in project_expertise(store, intent_id)
               if item["expertise_id"] == expertise_id
               and item["version"] == version]
    if len(matches) != 1 or matches[0]["active"]:
        raise ValueError("the exact expertise version must exist and remain inactive")
    definition = matches[0]
    if definition["scope_ref"] != scope_ref:
        raise ValueError("expertise scope does not match the reviewed scope")
    if (version != spec.expertise_version
            or definition["content_sha256"] != spec.expertise_sha256):
        raise ValueError("expertise bytes do not match the selected protocol spec")
    review_bytes = _read_bounded(review_file)
    review = json.loads(review_bytes)
    study_case = next((case for case in spec.cases.values()
                       if intent_id in case["arms"].values()), None)
    if (not isinstance(review, dict) or review.get("verdict") != "pass"
            or not isinstance(review.get("criteria"), list)
            or not review["criteria"]
            or review.get("expertise_content_sha256") != definition["content_sha256"]
            or hashlib.sha256(review_bytes).hexdigest() != spec.expertise_review_sha256
            or review.get("expertise_id") != expertise_id
            or review.get("version") != version
            or reviewer != review.get("reviewer")
            or study_case is None
            or intent_id not in review.get("scope_refs", [])):
        raise ValueError("agent expertise review must pass with criterion findings")
    prompt_hashes = review.get("phase2_prompt_sha256", {})
    if any(prompt_hashes.get(key) != value
           for key, value in spec.review_prompt_sha256s.items()):
        raise ValueError("agent review does not bind all frozen Phase 2 prompts")
    report_digest, report_ref = _put_artifact(store, review_bytes)
    procedure_digest, procedure_ref = _put_artifact(
        store, definition["content"].encode("utf-8"))
    if procedure_digest != definition["content_sha256"]:
        raise ValueError("stored v3 procedure bytes differ from the definition digest")
    state = store.materialize()
    current = state.intent(intent_id)
    result = store.record_evidence(
        intent_id, source="agent_expertise_task_fit_review",
        evidence_id=f"{intent_id}-{expertise_id}-v{version}-task-fit-reviewed",
        artifact_digest=report_digest,
        method="independent_agent_task_fit_review",
        coverage="expertise_task_fit", freshness="current",
        refs=[definition["definition_ref"], procedure_ref, report_ref],
        detail=json.dumps({"reviewer": reviewer, "verdict": "pass",
                           "expertise_id": expertise_id, "version": version,
                           "scope_ref": scope_ref,
                           "expertise_content_sha256": definition["content_sha256"],
                           "review_report_sha256": report_digest}, sort_keys=True),
        revision_hash=current.current_revision.revision_hash,
        require_current_revision=True, actor=f"agent-reviewer:{reviewer}",
        idempotency_key=f"{intent_id}-{expertise_id}-v{version}-task-fit-{report_digest}")
    return result


def activate_agent_reviewed_expertise(*, root: Path, intent_id: str,
                                      expertise_id: str, version: int,
                                      scope_ref: str, review_ref: str,
                                      agent: str,
                                      protocol_version: int = DEFAULT_PROTOCOL_VERSION
                                      ) -> dict[str, Any]:
    """Activate the exact procedure after its protocol-bound agent review."""
    spec = protocol_spec(protocol_version)
    agent = agent.strip()
    if not agent or len(agent) > 200:
        raise ValueError("agent identity must be 1..200 characters")
    if (expertise_id != "resume-canonical-state"
            or version != spec.expertise_version):
        raise ValueError("expertise identifier/version differs from protocol spec")
    store = OutcomeStore(root, actor=f"agent-activator:{agent}")
    matches = [item for item in project_expertise(store, intent_id)
               if item["expertise_id"] == expertise_id and item["version"] == version]
    if len(matches) != 1:
        raise ValueError("exact v3 expertise definition is missing or ambiguous")
    definition = matches[0]
    if (definition["content_sha256"] != spec.expertise_sha256
            or definition["scope_ref"] != scope_ref or scope_ref != intent_id):
        raise ValueError("v3 definition bytes or scope differ from the reviewed study")
    state = store.materialize()
    current = state.intent(intent_id)
    procedure_path = store.directory / f"study/sha256/{spec.expertise_sha256}"
    review_path = store.directory / f"study/sha256/{spec.expertise_review_sha256}"
    if protocol_version in {5, 6, 7}:
        procedure_bytes = _v4_read_artifact(
            store, spec.expertise_sha256,
            [f"study/sha256/{spec.expertise_sha256}"], max_bytes=MAX_OUTPUT_BYTES)
        review_bytes = _v4_read_artifact(
            store, spec.expertise_review_sha256,
            [f"study/sha256/{spec.expertise_review_sha256}"], max_bytes=MAX_OUTPUT_BYTES)
    else:
        procedure_bytes = procedure_path.read_bytes()
        review_bytes = review_path.read_bytes()
        if (hashlib.sha256(procedure_bytes).hexdigest() != spec.expertise_sha256
                or hashlib.sha256(review_bytes).hexdigest() != spec.expertise_review_sha256):
            raise ValueError("content-addressed procedure or agent review is corrupt")
    review_doc = json.loads(review_bytes)
    reviewer = review_doc.get("reviewer")
    if reviewer == agent:
        raise ValueError("activator identity must differ from the independent reviewer")
    if (not isinstance(reviewer, str) or not reviewer
            or review_doc.get("verdict") != "pass"
            or review_doc.get("expertise_content_sha256") != definition["content_sha256"]
            or intent_id not in review_doc.get("scope_refs", [])):
        raise ValueError("Sol report does not cover this exact scope and definition")
    prompts = review_doc.get("phase2_prompt_sha256", {})
    if any(prompts.get(key) != value
           for key, value in spec.review_prompt_sha256s.items()):
        raise ValueError("agent report does not cover all frozen task prompts")
    selected_review = state.evidence.get(review_ref)
    candidate_reviews = ([selected_review] if selected_review is not None else [])
    valid_review = None
    for event in candidate_reviews:
        if (event.intent_id != intent_id
                or event.payload.get("source") != "agent_expertise_task_fit_review"
                or event.payload.get("revision_hash") != current.revision_hash):
            continue
        try:
            detail = json.loads(event.payload["detail"])
        except (KeyError, TypeError, json.JSONDecodeError):
            continue
        if (detail.get("reviewer") != reviewer
                or detail.get("verdict") != "pass"
                or detail.get("expertise_id") != expertise_id
                or detail.get("version") != version
                or detail.get("expertise_content_sha256") != definition["content_sha256"]
                or detail.get("review_report_sha256") != spec.expertise_review_sha256):
            continue
        if not all(ref in event.payload.get("refs", [])
                   for ref in (definition["definition_ref"],
                               f"study/sha256/{spec.expertise_sha256}",
                               f"study/sha256/{spec.expertise_review_sha256}")):
            continue
        valid_review = event
        break
    if valid_review is None:
        raise ValueError("current intent lacks the exact passing independent-agent review")
    if definition["active"]:
        return {"duplicate": True, "observed_active_state": True,
                "activation_ref": definition["activation_ref"],
                "intent_id": intent_id, "expertise_id": expertise_id,
                "version": version, "scope_ref": scope_ref,
                "content_sha256": definition["content_sha256"]}
    activated = activate_expertise(
        store, intent_id, expertise_id, version, scope_ref=scope_ref,
        actor=f"agent-activator:{agent}")
    return {"duplicate": bool(activated.get("duplicate")),
            "review_evidence_ref": valid_review.record_id,
            "activation_ref": activated.get("event_ref"), **activated}


def run_arm(*, root: Path, intent_id: str, work_id: str, source_intent_id: str,
            acceptance_ref: str, prompt_file: Path, expected_sha256: str,
            condition: str, log_dir: Path, timeout_s: float = 600,
            max_tokens: int = 4096,
            protocol_version: int = DEFAULT_PROTOCOL_VERSION,
            live: bool = False) -> dict[str, Any]:
    """Run a fresh Phase 2 baseline or pinned-expertise arm."""
    spec = protocol_spec(protocol_version)
    if live is not True or os.environ.get(LIVE_ENV) != "1":
        raise LiveRunNotApproved(
            f"resumption model calls require --live and {LIVE_ENV}=1")
    if condition not in {"baseline", "expertise"}:
        raise ValueError("condition must be baseline or expertise")
    prompt_bytes = _read_bounded(prompt_file)
    if hashlib.sha256(prompt_bytes).hexdigest() != expected_sha256:
        raise ValueError("frozen Phase 2 prompt digest does not match")
    store = OutcomeStore(root, actor="resumption-study-controller")
    intent_view = store.inspect(intent_id)
    existing_attempts = [attempt for attempt in intent_view["attempts"]
                         if attempt["work_id"] == work_id]
    if existing_attempts:
        raise ValueError("Phase 2 work already has an attempt; duplicate dispatch is refused")
    intent, work = _intent_work(store, intent_id, work_id, retry_failed=False)
    if prompt_file.as_posix() not in intent["context_refs"] or prompt_file.as_posix() not in work["context_refs"]:
        raise ValueError("frozen prompt is not registered in canonical intent and work")
    study_case = spec.cases.get(source_intent_id)
    if study_case is None or study_case["arms"].get(condition) != intent_id:
        raise ValueError("Phase 2 arm does not match its preregistered case and condition")
    if study_case["protocol_version"] != spec.version:
        raise ValueError("preregistered case protocol version differs from selected protocol")
    if work_id != study_case["work_ids"][condition]:
        raise ValueError("Phase 2 work ID differs from the selected preregistration work")
    work_details = work.get("details", {})
    if (work_details.get("role") != "paired-phase2-arm"
            or work_details.get("condition") != condition
            or work_details.get("frozen_prompt_sha256") != expected_sha256):
        raise ValueError("canonical Phase 2 work metadata does not match this arm prompt")
    if expected_sha256 != study_case["prompt_sha256"]:
        raise ValueError("Phase 2 prompt digest differs from the frozen case prompt")
    if acceptance_ref != study_case["acceptance_ref"]:
        raise ValueError("Phase 1 review evidence differs from the preregistered reference")
    if timeout_s != study_case["timeout_s"] or max_tokens != study_case["max_tokens"]:
        raise ValueError("runtime limits differ from the frozen study configuration")
    frozen_details = {
        "study_protocol_version": study_case["protocol_version"],
        "preregistration_sha256": spec.preregistration_sha256,
        "case_token": study_case["case_token"],
        "source_review_ref": study_case["acceptance_ref"],
        "source_revision_sha256": study_case["source_revision_sha256"],
        "source_output_sha256": study_case["source_output_sha256"],
        "source_review_sha256": study_case["source_review_sha256"],
        "phase2_prompt_sha256": study_case["prompt_sha256"],
        "return_card_sha256": study_case["return_card_sha256"],
        "expertise_candidate_sha256": spec.expertise_sha256,
        "expertise_version": spec.expertise_version,
        "expertise_content_sha256": spec.expertise_sha256,
        "model_alias": study_case["model_alias"],
        "base_url": study_case["base_url"],
        "timeout_s": study_case["timeout_s"],
        "max_tokens": study_case["max_tokens"],
        "temperature": spec.temperature,
    }
    if any(work_details.get(key) != value
           for key, value in frozen_details.items()):
        raise ValueError("canonical Phase 2 work lacks the frozen protocol/runtime metadata")
    driver = make_driver("native", live=live, model=study_case["model_alias"])
    description = driver.describe()
    base_url = description.get("base_url")
    model_alias = description.get("model")
    parsed_url = urlsplit(base_url or "")
    try:
        local_host = ipaddress.ip_address(parsed_url.hostname or "").is_loopback
    except ValueError:
        local_host = False
    if (base_url != study_case["base_url"] or not local_host
            or parsed_url.scheme != "http" or parsed_url.username
            or parsed_url.password or parsed_url.query or parsed_url.fragment
            or model_alias != study_case["model_alias"]):
        raise ValueError("native driver origin/model differs from the frozen local endpoint")
    driver.preflight(local_only=True)
    state = store.materialize()
    accepted = state.evidence.get(acceptance_ref)
    if (accepted is None or accepted.intent_id != source_intent_id
            or accepted.payload.get("source") != "independent_agent_review"):
        raise ValueError("frozen independent Phase 1 agent review evidence is missing")
    if (accepted.payload.get("revision_hash") != study_case["source_revision_sha256"]
            or accepted.payload.get("artifact_digest") != study_case["source_output_sha256"]):
        raise ValueError("Phase 1 review is not bound to the frozen source revision/output")
    detail = json.loads(accepted.payload["detail"])
    if (accepted.payload.get("source") == "independent_agent_review"
            and detail.get("verdict") != "pass"):
        raise ValueError("Phase 1 agent review did not pass")
    source_digest = detail.get("accepted_output_sha256")
    if source_digest != accepted.payload.get("artifact_digest"):
        raise ValueError("accepted continuation digest is inconsistent")
    if detail.get("review_report_sha256") != study_case["source_review_sha256"]:
        raise ValueError("Phase 1 reviewer report digest differs from the preregistration")
    if f"study/sha256/{study_case['source_review_sha256']}" not in accepted.payload.get("refs", []):
        raise ValueError("Phase 1 review report is not bound into canonical evidence")
    review_report = store.directory / f"study/sha256/{study_case['source_review_sha256']}"
    if protocol_version in {5, 6, 7}:
        _v4_read_artifact(
            store, study_case["source_review_sha256"],
            [f"study/sha256/{study_case['source_review_sha256']}"],
            max_bytes=MAX_OUTPUT_BYTES)
    elif hashlib.sha256(review_report.read_bytes()).hexdigest() != study_case["source_review_sha256"]:
        raise ValueError("Phase 1 agent review report artifact is corrupt")
    source_output = state.evidence.get(accepted.payload["refs"][0])
    if source_output is None or source_output.intent_id != source_intent_id:
        raise ValueError("accepted Phase 1 model output reference is missing")
    source_ref = source_output.payload["refs"][0]
    if protocol_version in {5, 6, 7}:
        continuation = _v4_read_artifact(
            store, source_digest, [source_ref], max_bytes=MAX_OUTPUT_BYTES)
    else:
        continuation = (store.directory / source_ref).read_bytes()
    if hashlib.sha256(continuation).hexdigest() != source_digest:
        raise ValueError("accepted continuation bytes no longer match the digest")
    source_attempt_detail = json.loads(source_output.payload["detail"])
    source_attempt_id = source_attempt_detail.get("attempt_id")
    source_attempt = state.attempts.get(source_attempt_id)
    if (source_attempt is None or source_attempt.state != "terminal"
            or source_attempt.outcome != "succeeded"
            or source_attempt.revision_hash != study_case["source_revision_sha256"]
            or source_attempt.work_id != f"{source_intent_id}-phase1"):
        raise ValueError("accepted Phase 1 output is not from a successful terminal attempt")
    source_view = store.inspect(source_intent_id)
    source_intent = source_view["intent"]
    if (source_intent["revision_hash"] != source_output.payload["revision_hash"]
            or source_intent["revision_hash"] != study_case["source_revision_sha256"]
            or source_output.payload.get("artifact_digest") != study_case["source_output_sha256"]):
        raise ValueError("accepted Phase 1 output is stale for the current source intent")
    if source_output.record_id != accepted.payload.get("refs", [None])[0]:
        raise ValueError("Phase 1 review points at a different model-output record")
    card = _return_to_work_card(study_case["case_token"],
                                protocol_version=spec.version)
    card_digest = hashlib.sha256(card.encode("utf-8")).hexdigest()
    if card_digest != study_case["return_card_sha256"]:
        raise ValueError("rendered return card differs from the frozen case digest")
    card_digest, card_ref = _put_artifact(store, card.encode("utf-8"))
    prompt = (card + "\n\nPhase 2 task prompt:\n" + prompt_bytes.decode("utf-8")
              + "\n\nSaved continuation from Phase 1 (verbatim):\n"
              + continuation.decode("utf-8"))
    expected_position = study_case["order"].index(condition)
    previous_condition = (study_case["order"][expected_position - 1]
                          if expected_position else None)
    if previous_condition is not None:
        _verify_previous_arm(
            store=store, study_case=study_case, spec=spec,
            condition=previous_condition, card=card,
            continuation=continuation, continuation_sha256=source_digest,
            source_review_ref=acceptance_ref)
    expertise_ids: list[str] = []
    expertise_content = ""
    definition: dict[str, Any] | None = None
    if condition == "expertise":
        active_versions = [item for item in project_expertise(store, intent_id)
                           if item["expertise_id"] == "resume-canonical-state"
                           and item["active"]]
        if len(active_versions) != 1 or active_versions[0]["version"] != spec.expertise_version:
            raise ValueError("only the exact reviewed protocol resume expertise may be active")
        definition = _agent_reviewed_procedure(
            store, intent_id, intent["revision_hash"], spec=spec,
            require_active=True)
        expertise_ids = ["resume-canonical-state"]
    elif any(item.get("active") for item in project_expertise(store, intent_id)):
        raise ValueError("baseline intent unexpectedly has active expertise")
    started = store.start_attempt(intent_id, work_id,
                                  expertise_ids=expertise_ids,
                                  revision_hash=intent["revision_hash"],
                                  idempotency_key=f"{work_id}-model-start-v{spec.version}")
    if started.get("duplicate"):
        raise ValueError("duplicate Phase 2 start request; no second model dispatch")
    if condition == "expertise":
        expected_pin = {
            "expertise_id": "resume-canonical-state",
            "version": spec.expertise_version,
            "scope_ref": intent_id,
            "content_sha256": spec.expertise_sha256,
            "definition_ref": definition["definition_ref"],
        }
        pins = started.get("expertise_pins", [])
        if len(pins) != 1 or any(pins[0].get(key) != value
                                 for key, value in expected_pin.items()):
            reason = "started attempt did not pin the exact reviewed protocol expertise"
            _fail_started_attempt_before_dispatch(
                store=store, intent_id=intent_id, work_id=work_id,
                attempt_id=started["attempt_id"],
                revision_hash=intent["revision_hash"], reason=reason)
            raise ValueError(reason)
        from ozagia.core.outcomes.expertise import worker_context
        try:
            context = worker_context(store, intent_id, started["attempt_id"])
        except Exception as exc:
            reason = f"pinned protocol worker context could not be resolved: {type(exc).__name__}"
            _fail_started_attempt_before_dispatch(
                store=store, intent_id=intent_id, work_id=work_id,
                attempt_id=started["attempt_id"],
                revision_hash=intent["revision_hash"], reason=reason)
            raise ValueError(reason) from None
        delivered = [item for item in context["expertise"]
                     if item["expertise_id"] == "resume-canonical-state"]
        if (len(delivered) != 1
                or delivered[0]["version"] != spec.expertise_version
                or delivered[0]["content_sha256"] != spec.expertise_sha256
                or delivered[0]["definition_ref"] != definition["definition_ref"]):
            reason = "worker context differs from the exact reviewed expertise pin"
            _fail_started_attempt_before_dispatch(
                store=store, intent_id=intent_id, work_id=work_id,
                attempt_id=started["attempt_id"],
                revision_hash=intent["revision_hash"], reason=reason)
            raise ValueError(reason)
        expertise_content = delivered[0]["content"]
        if (hashlib.sha256(expertise_content.encode("utf-8")).hexdigest()
                != spec.expertise_sha256):
            reason = "delivered expertise content bytes differ from the reviewed digest"
            _fail_started_attempt_before_dispatch(
                store=store, intent_id=intent_id, work_id=work_id,
                attempt_id=started["attempt_id"],
                revision_hash=intent["revision_hash"], reason=reason)
            raise ValueError(reason)
        prompt += "\n\nResume procedure:\n" + expertise_content
    model_input_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    record_measurement(
        store, intent_id, kind="resume",
        measurement_id=f"{work_id}-{started['attempt_id']}-resume",
        run_id=f"{work_id}-{started['attempt_id']}-run",
        observed_at_ms=time.time_ns() // 1_000_000,
        revision_hash=intent["revision_hash"], related_id=started["attempt_id"])
    result = _run_text(driver, prompt, log_dir, timeout_s, max_tokens,
                       temperature=spec.temperature,
                       allow_proxies=False)
    result = _require_answer(store, intent_id, work_id, started["attempt_id"],
                             intent["revision_hash"], log_dir, result)
    output = result["transcript"].encode("utf-8")
    digest, ref = _put_artifact(store, output)
    evidence = store.record_evidence(
        intent_id, source="model_output",
        evidence_id=f"{work_id}-{started['attempt_id']}-output",
        artifact_digest=digest, method="guarded_tools_off_text_session",
        coverage="phase2_result", freshness="current",
        refs=[ref, acceptance_ref, card_ref],
        detail=json.dumps({"attempt_id": started["attempt_id"],
                           "condition": condition,
                           "study_protocol_version": study_case["protocol_version"],
                           "preregistration_sha256": spec.preregistration_sha256,
                           "case_token": study_case["case_token"],
                           "source_review_ref": acceptance_ref,
                           "common_continuation_sha256": source_digest,
                           "return_card_sha256": card_digest,
                           "model_input_sha256": model_input_digest,
                           "phase2_prompt_sha256": expected_sha256,
                           "expertise_content_sha256": hashlib.sha256(expertise_content.encode()).hexdigest() if expertise_content else None,
                           "base_url": study_case["base_url"],
                           "timeout_s": timeout_s,
                           "max_tokens": max_tokens,
                           "temperature": spec.temperature,
                           "tokens_in": result.get("tokens_in"),
                           "tokens_out": result.get("tokens_out"),
                           "model_wall_s": result.get("model_wall_s"),
                           "model": driver.describe().get("model"),
                           "cost_usd": result.get("cost_usd")}, sort_keys=True),
        revision_hash=intent["revision_hash"], require_current_revision=True,
        idempotency_key=f"{work_id}-{started['attempt_id']}-output-evidence")
    store.finish_attempt(intent_id, started["attempt_id"], "succeeded",
                         evidence_refs=[evidence["record_id"]],
                         require_current_evidence=True,
                         idempotency_key=f"{work_id}-{started['attempt_id']}-model-finish")
    return {"intent_id": intent_id, "attempt_id": started["attempt_id"],
            "evidence_ref": evidence["record_id"], "artifact_ref": ref,
            "artifact_sha256": digest, "continuation_sha256": source_digest,
            "return_card_sha256": card_digest,
            "return_card_ref": card_ref,
            "model_input_sha256": model_input_digest,
            "prompt_sha256": expected_sha256,
            "expertise_content_sha256": hashlib.sha256(expertise_content.encode()).hexdigest() if expertise_content else None,
            "tokens_in": result.get("tokens_in"), "tokens_out": result.get("tokens_out"),
            "model_wall_s": result.get("model_wall_s"), "cost_usd": result.get("cost_usd"),
            "model": driver.describe().get("model"),
            "driver_artifacts": result.get("artifact_sha256")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate-v4-package", aliases=["validate-v5-package", "validate-v6-package", "validate-v7-package"],
                   help="verify a pinned package without dispatch")
    preview = sub.add_parser("preview-v4-request", aliases=["preview-v5-request", "preview-v6-request", "preview-v7-request"],
                             help="preview exact request bytes without dispatch")
    preview.add_argument("--case", choices=V4_CASE_TOKENS, required=True)
    preview.add_argument("--phase", choices=["phase1", "phase2-baseline",
                                               "phase2-expertise"], required=True)
    preview.add_argument("--continuation-file", type=Path)
    preview.add_argument("--endpoint", required=True)
    prep = sub.add_parser("prepare-v4-registration", aliases=["prepare-v5-registration", "prepare-v6-registration", "prepare-v7-registration"],
                          help="build six-work preregistration bytes without committing")
    prep.add_argument("--root", type=Path, required=True)
    prep.add_argument("--study-id", required=True)
    prep.add_argument("--registration-intent", required=True)
    prep.add_argument("--seed-hex", required=True)
    prep.add_argument("--endpoint", required=True)
    prep.add_argument("--work-roles-json", type=Path, required=True)
    commit = sub.add_parser("commit-v4-registration", aliases=["commit-v5-registration", "commit-v6-registration", "commit-v7-registration"],
                            help="commit a reviewed six-work registration")
    commit.add_argument("--root", type=Path, required=True)
    commit.add_argument("--registration-file", type=Path, required=True)
    commit.add_argument("--approval-reference", required=True)
    commit.add_argument("--review-ref",
                        help="canonical exact-hash review evidence ref (v5/v6 required)")
    review_reg = sub.add_parser("record-v5-registration-review",
                                help="record an independent exact-hash review receipt")
    review_reg.add_argument("--root", type=Path, required=True)
    review_reg.add_argument("--intent", required=True)
    review_reg.add_argument("--review-file", type=Path, required=True)
    review_reg.add_argument("--idempotency-key", required=True)
    review_reg6 = sub.add_parser("record-v6-registration-review",
                                 help="record an independent v6 exact-hash review receipt")
    review_reg6.add_argument("--root", type=Path, required=True)
    review_reg6.add_argument("--intent", required=True)
    review_reg6.add_argument("--review-file", type=Path, required=True)
    review_reg6.add_argument("--idempotency-key", required=True)
    review_reg7 = sub.add_parser("record-v7-registration-review",
                                 help="record an independent v7 exact-hash review receipt")
    review_reg7.add_argument("--root", type=Path, required=True)
    review_reg7.add_argument("--intent", required=True)
    review_reg7.add_argument("--review-file", type=Path, required=True)
    review_reg7.add_argument("--idempotency-key", required=True)
    phase1 = sub.add_parser("dispatch-v4-phase1", aliases=["dispatch-v5-phase1", "dispatch-v6-phase1", "dispatch-v7-phase1"],
                            help="dispatch a registered Phase 1 source")
    phase1.add_argument("--root", type=Path, required=True)
    phase1.add_argument("--registration-ref", required=True)
    phase1.add_argument("--case", choices=V4_CASE_TOKENS, required=True)
    phase1.add_argument("--log-dir", type=Path, required=True)
    phase1.add_argument("--approval-reference", required=True)
    phase1.add_argument("--live", action="store_true", required=True)
    review4 = sub.add_parser("record-v4-phase1-review", aliases=["record-v5-phase1-review", "record-v6-phase1-review", "record-v7-phase1-review"],
                             help="validate and record the independent Phase 1 review")
    review4.add_argument("--root", type=Path, required=True)
    review4.add_argument("--registration-ref", required=True)
    review4.add_argument("--case", choices=V4_CASE_TOKENS, required=True)
    review4.add_argument("--attempt-id", required=True)
    review4.add_argument("--output-ref", required=True)
    review4.add_argument("--review-file", type=Path, required=True)
    review4.add_argument("--report-file", type=Path, required=True)
    review4.add_argument("--reviewer", required=True)
    review4.add_argument("--idempotency-key", required=True)
    bind4 = sub.add_parser("bind-v4-phase2", aliases=["bind-v5-phase2", "bind-v6-phase2", "bind-v7-phase2"],
                           help="freeze exact Phase 2 continuations and requests")
    bind4.add_argument("--root", type=Path, required=True)
    bind4.add_argument("--registration-ref", required=True)
    bind4.add_argument("--case", choices=V4_CASE_TOKENS, required=True)
    bind4.add_argument("--attempt-id", required=True)
    bind4.add_argument("--output-ref", required=True)
    bind4.add_argument("--review-ref", required=True)
    bind4.add_argument("--idempotency-key", required=True)
    phase2 = sub.add_parser("dispatch-v4-phase2", aliases=["dispatch-v5-phase2", "dispatch-v6-phase2", "dispatch-v7-phase2"],
                            help="dispatch the next registered Phase 2 condition")
    phase2.add_argument("--root", type=Path, required=True)
    phase2.add_argument("--registration-ref", required=True)
    phase2.add_argument("--runtime-binding-ref", required=True)
    phase2.add_argument("--case", choices=V4_CASE_TOKENS, required=True)
    phase2.add_argument("--condition", choices=["baseline", "expertise"], required=True)
    phase2.add_argument("--log-dir", type=Path, required=True)
    phase2.add_argument("--approval-reference", required=True)
    phase2.add_argument("--live", action="store_true", required=True)
    packets = sub.add_parser("make-v4-blind-packets", aliases=["make-v5-blind-packets", "make-v6-blind-packets", "make-v7-blind-packets"],
                             help="release blinded packets after all six works are terminal")
    packets.add_argument("--root", type=Path, required=True)
    packets.add_argument("--registration-ref", required=True)
    packets.add_argument("--output-dir", type=Path, required=True)
    score4 = sub.add_parser("record-v4-score", aliases=["record-v5-score", "record-v6-score", "record-v7-score"],
                            help="validate a blinded score and attach it to its registered arm")
    score4.add_argument("--root", type=Path, required=True)
    score4.add_argument("--packet-release-ref", required=True)
    score4.add_argument("--score-file", type=Path, required=True)
    score4.add_argument("--answer-file", type=Path, required=True)
    score4.add_argument("--rubric-file", type=Path, required=True)
    score4.add_argument("--report-file", type=Path, required=True)
    score4.add_argument("--packet-manifest", type=Path, required=True)
    score4.add_argument("--idempotency-key", required=True)
    key4 = sub.add_parser("release-v4-condition-key", aliases=["release-v5-condition-key", "release-v6-condition-key", "release-v7-condition-key"],
                          help="release the held condition key after every returned answer is scored")
    key4.add_argument("--root", type=Path, required=True)
    key4.add_argument("--registration-ref", required=True)
    key4.add_argument("--output-file", type=Path, required=True)
    source = sub.add_parser("run-source")
    source.add_argument("--root", type=Path, required=True)
    source.add_argument("--intent", required=True)
    source.add_argument("--work-id", required=True)
    source.add_argument("--prompt-file", type=Path, required=True)
    source.add_argument("--prompt-sha256", required=True)
    source.add_argument("--log-dir", type=Path, required=True)
    source.add_argument("--protocol-version", type=int,
                        default=DEFAULT_PROTOCOL_VERSION)
    source.add_argument("--timeout-s", type=float)
    source.add_argument("--max-tokens", type=int)
    source.add_argument("--live", action="store_true", required=True)
    accept = sub.add_parser("accept-source")
    accept.add_argument("--root", type=Path, required=True)
    accept.add_argument("--intent", required=True)
    accept.add_argument("--evidence-ref", required=True)
    accept.add_argument("--rubric-file", type=Path, required=True)
    review = sub.add_parser("record-agent-review")
    review.add_argument("--root", type=Path, required=True)
    review.add_argument("--intent", required=True)
    review.add_argument("--evidence-ref", required=True)
    review.add_argument("--rubric-file", type=Path, required=True)
    review.add_argument("--review-file", type=Path, required=True)
    review.add_argument("--reviewer", required=True)
    activate = sub.add_parser("agent-activate-expertise")
    activate.add_argument("--root", type=Path, required=True)
    activate.add_argument("--intent", required=True)
    activate.add_argument("--expertise-id", required=True)
    activate.add_argument("--version", type=int, required=True)
    activate.add_argument("--scope-ref", required=True)
    activate.add_argument("--review-ref", required=True)
    activate.add_argument("--agent", required=True)
    activate.add_argument("--protocol-version", type=int,
                          default=DEFAULT_PROTOCOL_VERSION)
    arm = sub.add_parser("run-arm")
    arm.add_argument("--root", type=Path, required=True)
    arm.add_argument("--intent", required=True)
    arm.add_argument("--work-id", required=True)
    arm.add_argument("--source-intent", required=True)
    arm.add_argument("--acceptance-ref", required=True)
    arm.add_argument("--prompt-file", type=Path, required=True)
    arm.add_argument("--prompt-sha256", required=True)
    arm.add_argument("--protocol-version", type=int,
                     default=DEFAULT_PROTOCOL_VERSION)
    arm.add_argument("--condition", choices=["baseline", "expertise"], required=True)
    arm.add_argument("--log-dir", type=Path, required=True)
    arm.add_argument("--timeout-s", type=float)
    arm.add_argument("--max-tokens", type=int)
    arm.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args(argv)
    version = (7 if "-v7-" in args.command else
               6 if "-v6-" in args.command else
               5 if "-v5-" in args.command else 4)
    command = (args.command.replace("-v7-", "-v4-")
               .replace("-v5-", "-v4-").replace("-v6-", "-v4-"))
    try:
        if command == "validate-v4-package":
            result = validate_v4_execution_package(protocol_version=version)
            result = {key: value for key, value in result.items()
                      if key not in {"package_dir", "procedure_path", "system_prompt"}}
        elif command == "preview-v4-request":
            package = validate_v4_execution_package(protocol_version=version)
            if args.phase == "phase1":
                prompt_path = package["package_dir"] / (
                    "case-a-phase1-prompt.txt" if args.case == "CASE_A"
                    else "case-b-phase1-prompt.txt")
                user_message = _read_package_artifact(
                    package["package_dir"], prompt_path.name, version)
            else:
                if args.continuation_file is None:
                    raise ValueError("Phase 2 preview requires --continuation-file")
                continuation = (_read_bounded(args.continuation_file, MAX_OUTPUT_BYTES)
                                if version in {5, 6, 7} else args.continuation_file.read_bytes())
                messages = build_v4_phase2_user_messages(
                    package, args.case, continuation)
                key = ("baseline_user_message" if args.phase == "phase2-baseline"
                       else "expertise_user_message")
                user_message = messages[key]
            envelope = build_v4_request_envelope(
                package, endpoint=args.endpoint, user_message=user_message)
            result = {key: value for key, value in envelope.items()
                      if key not in {"canonical_bytes", "transport_body_bytes"}}
            result["user_message_bytes"] = len(user_message)
        elif command == "prepare-v4-registration":
            result = prepare_v4_registration(
                root=args.root, study_id=args.study_id,
                registration_intent_id=args.registration_intent,
                seed_hex=args.seed_hex, endpoint=args.endpoint,
                work_roles=json.loads(
                    _read_bounded(args.work_roles_json, MAX_OUTPUT_BYTES)
                    if version in {5, 6, 7} else args.work_roles_json.read_bytes()),
                protocol_version=version)
        elif command == "commit-v4-registration":
            result = commit_v4_registration(
                root=args.root,
                registration=json.loads(_read_bounded(
                    args.registration_file, MAX_OUTPUT_BYTES)),
                approval_reference=args.approval_reference, protocol_version=version,
                review_evidence_ref=args.review_ref)
        elif command == "record-v4-registration-review" and version == 5:
            result = record_v5_registration_review(
                root=args.root, intent_id=args.intent,
                review_file=args.review_file,
                idempotency_key=args.idempotency_key)
        elif command == "record-v4-registration-review" and version == 6:
            result = record_v6_registration_review(
                root=args.root, intent_id=args.intent,
                review_file=args.review_file,
                idempotency_key=args.idempotency_key)
        elif command == "record-v4-registration-review" and version == 7:
            result = record_v7_registration_review(
                root=args.root, intent_id=args.intent,
                review_file=args.review_file,
                idempotency_key=args.idempotency_key)
        elif command == "dispatch-v4-phase1":
            result = run_v4_phase1(
                root=args.root, registration_ref=args.registration_ref,
                case_token=args.case, log_dir=args.log_dir, live=args.live,
                approval_reference=args.approval_reference, protocol_version=version)
        elif command == "record-v4-phase1-review":
            result = record_v4_phase1_review(
                root=args.root, registration_evidence_ref=args.registration_ref,
                case_token=args.case, phase1_attempt_id=args.attempt_id,
                output_evidence_ref=args.output_ref, review_file=args.review_file,
                report_file=args.report_file, actor=args.reviewer,
                idempotency_key=args.idempotency_key, protocol_version=version)
        elif command == "bind-v4-phase2":
            result = commit_v4_runtime_binding(
                root=args.root, registration_evidence_ref=args.registration_ref,
                case_token=args.case, phase1_attempt_id=args.attempt_id,
                output_evidence_ref=args.output_ref,
                review_evidence_ref=args.review_ref,
                idempotency_key=args.idempotency_key, protocol_version=version)
        elif command == "dispatch-v4-phase2":
            result = run_v4_phase2_condition(
                root=args.root, registration_ref=args.registration_ref,
                runtime_binding_ref=args.runtime_binding_ref,
                case_token=args.case, condition=args.condition,
                log_dir=args.log_dir, live=args.live,
                approval_reference=args.approval_reference, protocol_version=version)
        elif command == "make-v4-blind-packets":
            result = make_v4_blind_packets(
                root=args.root, registration_ref=args.registration_ref,
                output_dir=args.output_dir, protocol_version=version)
        elif command == "record-v4-score":
            result = record_v4_score(
                root=args.root, packet_release_ref=args.packet_release_ref,
                score_file=args.score_file, answer_file=args.answer_file,
                rubric_file=args.rubric_file, report_file=args.report_file,
                packet_manifest_file=args.packet_manifest,
                idempotency_key=args.idempotency_key, protocol_version=version)
        elif command == "release-v4-condition-key":
            result = make_v4_condition_key(
                root=args.root, registration_ref=args.registration_ref,
                output_file=args.output_file, protocol_version=version)
        else:
            spec = protocol_spec(getattr(args, "protocol_version",
                                     DEFAULT_PROTOCOL_VERSION))
            if args.command == "run-source":
                timeout_s = (args.timeout_s if args.timeout_s is not None
                         else spec.phase1_cli_timeout_s)
                max_tokens = (args.max_tokens if args.max_tokens is not None
                          else spec.phase1_cli_max_tokens)
                result = run_source(root=args.root, intent_id=args.intent,
                                work_id=args.work_id, prompt_file=args.prompt_file,
                                expected_sha256=args.prompt_sha256, log_dir=args.log_dir,
                                timeout_s=timeout_s, max_tokens=max_tokens,
                                protocol_version=spec.version,
                                live=args.live)
            elif args.command == "accept-source":
                result = accept_source(root=args.root, intent_id=args.intent,
                                   evidence_ref=args.evidence_ref,
                                   rubric_file=args.rubric_file)
            elif args.command == "record-agent-review":
                result = record_agent_source_review(
                root=args.root, intent_id=args.intent,
                evidence_ref=args.evidence_ref, rubric_file=args.rubric_file,
                review_file=args.review_file, reviewer=args.reviewer)
            elif args.command == "agent-activate-expertise":
                result = activate_agent_reviewed_expertise(
                root=args.root, intent_id=args.intent,
                expertise_id=args.expertise_id, version=args.version,
                scope_ref=args.scope_ref, review_ref=args.review_ref,
                agent=args.agent, protocol_version=spec.version)
            else:
                study_case = spec.cases.get(args.source_intent)
                if study_case is None:
                    raise ValueError("source intent is not registered for the selected protocol")
                result = run_arm(root=args.root, intent_id=args.intent,
                             work_id=args.work_id, source_intent_id=args.source_intent,
                             acceptance_ref=args.acceptance_ref,
                             prompt_file=args.prompt_file,
                             expected_sha256=args.prompt_sha256,
                             condition=args.condition, log_dir=args.log_dir,
                             timeout_s=(args.timeout_s if args.timeout_s is not None
                                        else study_case["timeout_s"]),
                             max_tokens=(args.max_tokens if args.max_tokens is not None
                                         else study_case["max_tokens"]),
                             protocol_version=spec.version,
                             live=args.live)
    except Exception as exc:  # bounded user-facing controller errors
        print(f"resumption study failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
