"""Pinned Stage 3 paired-study protocols, including historical v4 replay."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit

V4_MANIFEST_SHA256 = "7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80"
V4_PACKAGE_RELATIVE = Path("docs/results/intent_to_outcomes_stage3_v4")
V5_MANIFEST_SHA256 = "374dadf84a6bb502d3dc11bcf80a672158bba210af50202bdc601548d35ceab0"
V6_MANIFEST_SHA256 = "a12e9ae2278e8bef17f1dac581afe2cf4fa0b0859e16c7f648c93f5a7b2dca30"
V7_MANIFEST_SHA256 = "dd35e60bf4b86f8485bd6627ac2e942f27ec968cc2c1dca84d74d2f940a61616"
STAGE3_V5_EXACT_REVIEW_FILES = (
    "docs/results/intent_to_outcomes_stage3_v5_qwen4_exact_review_request_2026-12-05.md",
    "docs/results/intent_to_outcomes_stage3_v5_qwen4_exact_review_request_2026-12-05.SHA256SUMS.txt",
    "docs/results/intent_to_outcomes_stage3_v5/SHA256SUMS.txt",
    "src/ozagia/core/outcomes/study_protocol_v4.py",
    "src/ozagia/eval/resumption.py",
    "src/ozagia/core/outcomes/store.py",
    "src/ozagia/core/outcomes/state.py",
    "src/ozagia/core/outcomes/records.py",
    "src/ozagia/harness/native.py",
    "src/ozagia/eval/agent.py",
    "tests/test_eval_resumption.py",
    "tests/test_stage3_v5_task_fit.py",
    "tests/test_harness_native.py",
)
STAGE3_V5_EXACT_REVIEW_REQUEST = STAGE3_V5_EXACT_REVIEW_FILES[0]
STAGE3_V6_LEGACY_EXACT_REVIEW_FILES = (
    "docs/results/intent_to_outcomes_stage3_v6_exact_review_request_2026-12-05.md",
    "docs/results/intent_to_outcomes_stage3_v6_exact_review_request_2026-12-05.SHA256SUMS.txt",
    "docs/results/intent_to_outcomes_stage3_v6/SHA256SUMS.txt",
    "src/ozagia/core/outcomes/study_protocol_v4.py",
    "src/ozagia/eval/resumption.py",
    "src/ozagia/core/outcomes/store.py",
    "src/ozagia/core/outcomes/state.py",
    "src/ozagia/core/outcomes/records.py",
    "src/ozagia/harness/native.py",
    "src/ozagia/eval/agent.py",
)
STAGE3_V6_EXACT_REVIEW_FILES = (
    "docs/results/intent_to_outcomes_stage3_v6_exact_review_request_2026-12-06.md",
    "docs/results/intent_to_outcomes_stage3_v6_exact_review_request_2026-12-06.SHA256SUMS.txt",
    "docs/results/intent_to_outcomes_stage3_v6/SHA256SUMS.txt",
    "src/ozagia/core/outcomes/study_protocol_v4.py",
    "src/ozagia/eval/resumption.py",
    "src/ozagia/core/outcomes/store.py",
    "src/ozagia/core/outcomes/state.py",
    "src/ozagia/core/outcomes/records.py",
    "src/ozagia/harness/native.py",
    "src/ozagia/eval/agent.py",
)
STAGE3_V6_EXACT_REVIEW_REQUEST = STAGE3_V6_EXACT_REVIEW_FILES[0]
STAGE3_V7_EXACT_REVIEW_FILES = (
    "docs/results/intent_to_outcomes_stage3_v7_exact_review_request_2026-12-06.md",
    "docs/results/intent_to_outcomes_stage3_v7_exact_review_request_2026-12-06.SHA256SUMS.txt",
    "docs/results/intent_to_outcomes_stage3_v7/SHA256SUMS.txt",
    "src/ozagia/core/outcomes/study_protocol_v4.py",
    "src/ozagia/eval/resumption.py",
    "src/ozagia/core/outcomes/store.py",
    "src/ozagia/core/outcomes/state.py",
    "src/ozagia/core/outcomes/records.py",
    "src/ozagia/harness/native.py",
    "src/ozagia/eval/agent.py",
)
STAGE3_V7_EXACT_REVIEW_REQUEST = STAGE3_V7_EXACT_REVIEW_FILES[0]
V5_PACKAGE_FILE_MAX_BYTES = 64 * 1024
V6_PACKAGE_FILE_MAX_BYTES = 64 * 1024
V4_PROCEDURE_SHA256 = "d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590"
V4_EXPERTISE_ID = "resume-canonical-state"
V4_EXPERTISE_VERSION = 3
V4_CASES = ("CASE_A", "CASE_B")
V4_ROLES = {
    *((case, "phase1", "source") for case in V4_CASES),
    *((case, "phase2", condition) for case in V4_CASES
      for condition in ("baseline", "expertise")),
}


@dataclass(frozen=True)
class PairedStudyProtocol:
    version: int
    manifest_sha256: str
    max_completion_tokens: int
    live_dispatch_allowed: bool
    model_provider: str
    model_id: str
    chat_template_kwargs: dict[str, object] | None = None

    @property
    def package_relative(self) -> Path:
        return Path(f"docs/results/intent_to_outcomes_stage3_v{self.version}")

    @property
    def randomization_prefix(self) -> bytes:
        return f"ozagia-stage3-v{self.version}\0".encode("ascii")

    @property
    def call_ceiling(self) -> dict[str, int]:
        return {"phase1_calls": 2, "phase2_attempts": 4, "total_calls": 6,
                "completion_tokens": 6 * self.max_completion_tokens,
                "requested_seconds": 1800}


_PROTOCOLS = {
    4: PairedStudyProtocol(4, V4_MANIFEST_SHA256, 2048, True,
                           "HyperQwen local", "qwen3.8-27b"),
    5: PairedStudyProtocol(5, V5_MANIFEST_SHA256, 8192, True,
                           "Qwen4 local", "qwen4-35b-a3b",
                           {"enable_thinking": False}),
    6: PairedStudyProtocol(6, V6_MANIFEST_SHA256, 8192, True,
                           "Qwen4 local", "qwen4-35b-a3b",
                           {"enable_thinking": False}),
    7: PairedStudyProtocol(7, V7_MANIFEST_SHA256, 8192, True,
                           "Qwen4 local", "qwen4-35b-a3b",
                           {"enable_thinking": False}),
}


def study_protocol(version: object) -> PairedStudyProtocol:
    if type(version) is not int or version not in _PROTOCOLS:
        raise ValueError("unsupported paired study protocol version")
    return _PROTOCOLS[version]


def is_paired_study_version(version: object) -> bool:
    return type(version) is int and version in _PROTOCOLS


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _protocol_read(path: Path, protocol_version: int) -> bytes:
    """Read v5/v6 package material as bounded no-follow files; retain v4 reads."""
    if protocol_version == 4:
        return path.read_bytes()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > V6_PACKAGE_FILE_MAX_BYTES:
                raise ValueError("paired-study package artifact is not a bounded regular file")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(V6_PACKAGE_FILE_MAX_BYTES + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ValueError("v5 package artifact is missing or unsafe") from exc
    if len(data) > V6_PACKAGE_FILE_MAX_BYTES:
        raise ValueError("paired-study package artifact exceeds its byte limit")
    return data


def build_request(protocol_version: int, *, endpoint: str, system: bytes,
                  user: bytes) -> tuple[dict[str, object], bytes, bytes]:
    """Serialize both the frozen envelope and the native HTTP request body."""
    protocol = study_protocol(protocol_version)
    messages = [{"role": "system", "content": system.decode("utf-8", errors="strict")},
                {"role": "user", "content": user.decode("utf-8", errors="strict")}]
    envelope = {
        "schema_version": "1.0", "provider": protocol.model_provider,
        "model": protocol.model_id,
        "endpoint": endpoint, "messages": messages, "temperature": 0,
        "max_completion_tokens": protocol.max_completion_tokens,
        "timeout_seconds": 300, "tools": [], "stream": False,
    }
    if protocol.chat_template_kwargs is not None:
        envelope["chat_template_kwargs"] = protocol.chat_template_kwargs
    canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False).encode("utf-8")
    transport = json.dumps({
        "model": envelope["model"], "messages": messages,
        "max_tokens": protocol.max_completion_tokens, "stream": False, "temperature": 0,
        **({"chat_template_kwargs": protocol.chat_template_kwargs}
           if protocol.chat_template_kwargs is not None else {}),
    }).encode("utf-8")
    return envelope, canonical, transport


def validate_static_package(root: Path, expected_digest: str, *,
                            protocol_version: int = 4,
                            full_verification: bool = False,
                            allowed_prompt_mismatch_names: set[str] | None = None
                            ) -> tuple[Path, dict[str, object]]:
    """Check the manifest and worker-facing pins without opening score keys.

    Full checksum verification is reserved for explicit pre-study package
    review or the post-terminal scoring phase. Dispatch-time checks hash only
    worker inputs and settings; they never open Phase 2 rubrics or derivations.
    """
    protocol = study_protocol(protocol_version)
    if expected_digest != protocol.manifest_sha256:
        raise ValueError("study manifest differs from the controller-reviewed pin")
    package = root / protocol.package_relative
    manifest = package / "SHA256SUMS.txt"
    if package.is_symlink() or manifest.is_symlink() or not manifest.is_file():
        raise ValueError("reviewed v4 package or manifest is missing")
    manifest_bytes = _protocol_read(manifest, protocol.version)
    if _digest(manifest_bytes) != expected_digest:
        raise ValueError("reviewed v4 package manifest digest changed")
    entries: dict[str, str] = {}
    for line in manifest_bytes.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        if (not re.fullmatch(r"[0-9a-f]{64}", digest)
                or Path(name).name != name or name in entries):
            raise ValueError("v4 package manifest entry is malformed")
        entries[name] = digest
    files = {item.name for item in package.iterdir()
             if item.is_file() and not item.is_symlink()
             and item.name != "SHA256SUMS.txt"}
    allowed = {
        "worker-system.txt", "worker-settings.json", "return-card.template.txt",
        "treatment-procedure-reference.json", "worker-input-allowlist.json",
        "phase2-runtime-binding.schema.json", "request-envelope.schema.json",
        "case-a-phase1-rubric.json", "case-b-phase1-rubric.json",
        "case-a-phase1-prompt.txt", "case-b-phase1-prompt.txt",
        "case-a-phase2-prompt.txt", "case-b-phase2-prompt.txt",
    }
    prompt_names = {
        f"case-{case}-phase{phase}-prompt.txt"
        for case in ("a", "b") for phase in (1, 2)
    }
    allowed_mismatches = allowed_prompt_mismatch_names or set()
    if not allowed_mismatches <= prompt_names:
        raise ValueError("only exact registered task prompt mismatches may be tolerated")
    missing_allowed = {name for name in allowed_mismatches
                       if not (package / name).exists() or (package / name).is_symlink()}
    if files != set(entries) - missing_allowed:
        raise ValueError("v4 package contains missing or unlisted files")
    names = set(entries) if full_verification else allowed
    for name in names:
        if name not in entries:
            raise ValueError(f"v4 package artifact is not listed: {name}")
        if name in allowed_mismatches:
            continue
        if _digest(_protocol_read(package / name, protocol.version)) != entries[name]:
            raise ValueError(f"v4 package artifact changed: {name}")
    settings_bytes = _protocol_read(package / "worker-settings.json", protocol.version)
    procedure_bytes = _protocol_read(
        package / "treatment-procedure-reference.json", protocol.version)
    if (_digest(settings_bytes) != entries["worker-settings.json"]
            or _digest(procedure_bytes)
            != entries["treatment-procedure-reference.json"]):
        raise ValueError("v4 runtime configuration changed after package verification")
    settings = json.loads(settings_bytes)
    procedure = json.loads(procedure_bytes)
    if protocol.version == 7:
        allowlist_bytes = _protocol_read(
            package / "worker-input-allowlist.json", protocol.version)
        allowlist = json.loads(allowlist_bytes)
        phase1 = allowlist.get("phase1") if isinstance(allowlist, dict) else None
        baseline = allowlist.get("phase2_baseline") if isinstance(allowlist, dict) else None
        expertise = allowlist.get("phase2_expertise") if isinstance(allowlist, dict) else None
        expected_phase1 = {
            "user_message": "exact selected case Phase 1 prompt file bytes",
            "allowed_context": ["worker-system.txt", "selected case Phase 1 prompt bytes"],
            "forbidden_context": [
                "all Phase 1/Phase 2 rubrics", "all Phase 2 prompts", "derivations.md",
                "source-license-attribution.md", "phase1-review.schema.json",
                "phase2-score.schema.json", "phase2-blind-packet.schema.json",
                "condition-key.schema.json", "randomization.template.json",
                "other case or arm content", "journal/filesystem/network/tools"],
        }
        expected_baseline = {
            "user_message_assembly": (
                r'return_card_bytes + b"\n" + exact selected Phase 2 prompt file bytes '
                r'+ b"\n" + raw accepted Phase 1 response bytes; no stripping or normalization'),
            "allowed_context": ["worker-system.txt", "substituted return-card bytes",
                                "selected Phase 2 prompt bytes", "raw accepted continuation bytes"],
            "forbidden_context": [
                "all Phase 1 and Phase 2 rubrics", "derivations.md",
                "phase1-review record/report", "phase2-score output", "blind packet",
                "condition key", "randomization data", "Phase 1 prompt",
                "other case/arm content", "journal/filesystem/network/tools"],
        }
        expected_expertise = {
            "user_message_assembly": (
                r'exact Phase 2 baseline user bytes as defined in phase2_baseline.user_message_assembly '
                r'+ b"\n" + exact pinned procedure bytes from treatment-procedure-reference.json'),
            "allowed_context": ["worker-system.txt", "substituted return-card bytes",
                                "selected Phase 2 prompt bytes", "raw accepted continuation bytes",
                                f"{protocol.package_relative.as_posix()}/treatment-procedure.txt "
                                f"with candidate SHA-256 {V4_PROCEDURE_SHA256}"],
            "forbidden_context": [
                "all Phase 1 and Phase 2 rubrics", "derivations.md",
                "phase1-review record/report", "phase2-score output", "blind packet",
                "condition key", "randomization data", "Phase 1 prompt",
                "other case/arm content", "journal/filesystem/network/tools"],
            "treatment_procedure_gate": (
                "Include the candidate procedure only after fresh independent task-fit review passes "
                "and registration pins the same digest; otherwise Phase 2 expertise dispatch is not ready."),
        }
        if (not isinstance(allowlist, dict)
                or allowlist.get("schema_version") != "1.1"
                or allowlist.get("status") != "controller_enforced_context_contract"
                or allowlist.get("system_message") != "exact worker-system.txt bytes in every call"
                or allowlist.get("model_settings") != (
                    "worker-settings.json values passed as API/runtime parameters; not included in prompt messages")
                or phase1 != expected_phase1 or baseline != expected_baseline
                or expertise != expected_expertise
                or set(allowlist) != {"schema_version", "status", "system_message",
                                     "model_settings", "phase1", "phase2_baseline",
                                     "phase2_expertise"}):
            raise ValueError("v7 worker-input allowlist differs from enforced request assembly")
    procedure_path = root / str(procedure.get("path", ""))
    if (not procedure_path.is_file() or procedure_path.is_symlink()
            or _digest(_protocol_read(procedure_path, protocol.version)) != procedure.get("sha256")
            or procedure_path.stat().st_size != procedure.get("bytes")):
        raise ValueError("v4 treatment procedure bytes differ from the reviewed pin")
    if (settings.get("model_provider") != protocol.model_provider
            or settings.get("model_id") != protocol.model_id
            or settings.get("chat_template_kwargs") != protocol.chat_template_kwargs
            or settings.get("temperature") != 0
            or settings.get("max_completion_tokens_per_request") != protocol.max_completion_tokens
            or settings.get("timeout_seconds_per_request") != 300
            or settings.get("tools_enabled") is not False
            or settings.get("call_ceiling") != protocol.call_ceiling
            or procedure.get("sha256") != V4_PROCEDURE_SHA256):
        raise ValueError("v4 package runtime limits or treatment pin changed")
    return package, settings


def randomization_draws(seed_hex: str, *, protocol_version: int = 4) -> dict[str, object]:
    protocol = study_protocol(protocol_version)
    if not isinstance(seed_hex, str) or not re.fullmatch(r"[0-9a-f]{64}", seed_hex):
        raise ValueError("v4 seed must be 32 bytes in lowercase hex")
    seed = bytes.fromhex(seed_hex)

    def bit(domain: str) -> int:
        return hashlib.sha256(protocol.randomization_prefix + domain.encode("ascii")
                              + b"\0" + seed).digest()[31] & 1
    cases = list(V4_CASES if bit("case-order-v1") == 0 else reversed(V4_CASES))
    expert_first = "CASE_A" if bit("condition-order-v1") == 0 else "CASE_B"
    orders = {case: (["expertise", "baseline"] if case == expert_first
                     else ["baseline", "expertise"]) for case in V4_CASES}
    labels = {}
    for case in V4_CASES:
        baseline = "X" if bit(f"label-v1:{case}") == 0 else "Y"
        labels[case] = {"baseline": baseline,
                        "expertise": "Y" if baseline == "X" else "X"}
    return {"case_order": cases, "condition_order_by_case": orders,
            "neutral_label_by_case": labels}


def validate_registration(registration: dict[str, object],
                          package: Path, *,
                          allowed_prompt_mismatch_names: set[str] | None = None,
                          verify_prompt_bytes: bool = True,
                          ) -> dict[str, object]:
    """Strictly validate the complete six-work preregistration record."""
    keys = {"schema_version", "protocol_version", "study_id",
            "registration_intent_id", "registration_intent_revision_hash",
            "static_manifest_sha256", "worker_settings_sha256",
            "treatment_procedure_sha256", "seed_hex", "case_order",
            "condition_order_by_case", "neutral_label_by_case", "endpoint",
            "model_id", "planned_works", "registration_created_utc",
            "call_ceiling"}
    protocol = study_protocol(registration.get("protocol_version"))
    if protocol.version in {5, 6, 7}:
        keys.add("phase1_request_hashes")
        # Review evidence is attached by the registration controller after
        # independent review; preparation may produce an unreviewed draft.
        if "exact_hash_review" in registration:
            keys.add("exact_hash_review")
    if set(registration) != keys:
        raise ValueError("v4 registration has missing, extra, or wrong-version fields")
    if protocol.version in {5, 6, 7} and registration.get("schema_version") != "1.0":
        raise ValueError("paired-study registration schema version is unsupported")
    if (registration.get("static_manifest_sha256") != protocol.manifest_sha256
            or registration.get("treatment_procedure_sha256") != V4_PROCEDURE_SHA256
            or registration.get("model_id") != protocol.model_id):
        raise ValueError("v4 registration does not match reviewed package pins")
    settings = json.loads(_protocol_read(package / "worker-settings.json", protocol.version))
    settings_digest = _digest(json.dumps(
        settings, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8"))
    if (registration.get("worker_settings_sha256") != settings_digest
            or registration.get("call_ceiling") != protocol.call_ceiling
            or settings["call_ceiling"] != protocol.call_ceiling):
        raise ValueError("v4 registration runtime settings differ from package")
    if protocol.version in {5, 6, 7}:
        review = registration.get("exact_hash_review")
        if review is not None and (
                not isinstance(review, dict)
                or set(review) != {"evidence_ref", "review_request_sha256"}
                or not isinstance(review.get("evidence_ref"), str)
                or not review["evidence_ref"].strip()
                or not re.fullmatch(r"[0-9a-f]{64}",
                                    str(review.get("review_request_sha256")))):
            raise ValueError("v5 exact-hash review pin is malformed")
        expected_cases = {"CASE_A", "CASE_B"}
        phase1_hashes = registration.get("phase1_request_hashes")
        if (not isinstance(phase1_hashes, dict)
                or set(phase1_hashes) != expected_cases):
            raise ValueError("v5 registration must pin Phase 1 request hashes for both cases")
        for case in expected_cases:
            hashes = phase1_hashes.get(case)
            if (not isinstance(hashes, dict)
                    or set(hashes) != {"request_envelope_sha256", "request_body_sha256"}
                    or any(not re.fullmatch(r"[0-9a-f]{64}", str(value))
                           for value in hashes.values())):
                raise ValueError(f"v5 registration Phase 1 request hash pin is malformed: {case}")
            mismatches = allowed_prompt_mismatch_names or set()
            prompt_name = f"case-{case[-1].lower()}-phase1-prompt.txt"
            if verify_prompt_bytes and prompt_name not in mismatches:
                system = _protocol_read(package / "worker-system.txt", protocol.version)
                prompt = _protocol_read(
                    package / f"case-{case[-1].lower()}-phase1-prompt.txt", protocol.version)
                _, envelope, body = build_request(
                    protocol.version, endpoint=str(registration.get("endpoint")), system=system,
                    user=prompt)
                expected = {"request_envelope_sha256": _digest(envelope),
                            "request_body_sha256": _digest(body)}
                if hashes != expected:
                    raise ValueError(f"v5 registration Phase 1 request hashes differ: {case}")
    endpoint = registration.get("endpoint")
    parsed = urlsplit(endpoint if isinstance(endpoint, str) else "")
    try:
        loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        loopback = parsed.hostname == "localhost"
    if (not loopback or parsed.scheme != "http" or parsed.port is None
            or parsed.query or parsed.fragment or parsed.username or parsed.password
            or not parsed.path.endswith("/chat/completions")):
        raise ValueError("v4 registration endpoint is not direct loopback")
    draws = randomization_draws(str(registration.get("seed_hex", "")),
                                protocol_version=protocol.version)
    for key in ("case_order", "condition_order_by_case", "neutral_label_by_case"):
        if registration.get(key) != draws[key]:
            raise ValueError(f"v4 registration randomization differs: {key}")
    prompts = {}
    allowed_mismatches = allowed_prompt_mismatch_names or set()
    manifest_entries = {}
    manifest_bytes = _protocol_read(package / "SHA256SUMS.txt", protocol.version)
    if protocol.version in {5, 6, 7} and _digest(manifest_bytes) != protocol.manifest_sha256:
        raise ValueError("paired-study registration manifest bytes differ from the pin")
    for line in manifest_bytes.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        manifest_entries[name] = digest
    for case, slug in (("CASE_A", "a"), ("CASE_B", "b")):
        prompts[case] = {}
        for phase in ("phase1", "phase2"):
            name = f"case-{slug}-{phase}-prompt.txt"
            digest = manifest_entries[name]
            if (verify_prompt_bytes and name not in allowed_mismatches
                    and _digest(_protocol_read(package / name, protocol.version)) != digest):
                raise ValueError(f"v4 prompt changed outside a closed mismatch: {name}")
            prompts[case][phase] = digest
    works = registration.get("planned_works")
    if not isinstance(works, list) or len(works) != 6:
        raise ValueError("v4 registration must enumerate six planned works")
    seen_ids: set[str] = set()
    roles: set[tuple[str, str, str]] = set()
    for row in works:
        if not isinstance(row, dict) or set(row) != {
                "case_token", "phase", "condition", "intent_id", "work_id",
                "revision_hash", "prompt_sha256"}:
            raise ValueError("v4 planned work fields are malformed")
        case, phase, condition = row["case_token"], row["phase"], row["condition"]
        role = (case, phase, condition)
        prompt_phase = "phase1" if phase == "phase1" else "phase2"
        if (role not in V4_ROLES or row["work_id"] in seen_ids
                or row["prompt_sha256"] != prompts[case][prompt_phase]
                or not re.fullmatch(r"[0-9a-f]{64}", str(row["revision_hash"]))
                or not isinstance(row["intent_id"], str) or not row["intent_id"]
                or not isinstance(row["work_id"], str) or not row["work_id"]):
            raise ValueError("v4 planned work identity, role, or digest is invalid")
        seen_ids.add(row["work_id"])
        roles.add(role)
    if roles != V4_ROLES:
        raise ValueError("v4 registration must cover each planned case/phase/condition once")
    if not re.fullmatch(r"[0-9a-f]{64}", str(registration.get("registration_intent_revision_hash", ""))):
        raise ValueError("v4 registration owner revision digest is invalid")
    if not isinstance(registration.get("study_id"), str) or not registration["study_id"]:
        raise ValueError("v4 registration study ID is invalid")
    if not isinstance(registration.get("registration_intent_id"), str) or not registration["registration_intent_id"]:
        raise ValueError("v4 registration owner intent ID is invalid")
    try:
        created = datetime.fromisoformat(
            str(registration.get("registration_created_utc", "")).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("v4 registration timestamp is invalid") from None
    if created.utcoffset() is None or created.utcoffset().total_seconds() != 0:
        raise ValueError("v4 registration timestamp must be UTC")
    return registration


def validate_registration_for_replay(registration: dict[str, object]
                                     ) -> dict[str, object]:
    """Validate the historical registration contract during journal replay.

    Registration fields are bound to the content-addressed registration
    artifact in the journal event. Do not compare its prompt pins with mutable
    working-tree prompt bytes here: replay must remain possible so dispatch can
    record a preclaim failure when those bytes changed after registration.
    """
    root = Path(__file__).resolve().parents[4]
    protocol = study_protocol(registration.get("protocol_version"))
    return validate_registration(
        registration, root / protocol.package_relative,
        verify_prompt_bytes=protocol.version == 4)


def validate_phase1_review(package: Path, *, case_token: str,
                           output: bytes, source_revision: str,
                           review_bytes: bytes, report: bytes,
                           protocol_version: int = 4,
                           allowed_prompt_mismatch_names: set[str] | None = None
                           ) -> dict[str, object]:
    """Validate complete Phase 1 review bytes, including rejected reviews."""
    if case_token not in V4_CASES or not output or not report:
        raise ValueError("Phase 1 review inputs are empty or misbound")
    protocol = study_protocol(protocol_version)
    pinned_package, _ = validate_static_package(
        package.parents[2], protocol.manifest_sha256, protocol_version=protocol.version,
        full_verification=False,
        allowed_prompt_mismatch_names=allowed_prompt_mismatch_names)
    if package.resolve() != pinned_package.resolve():
        raise ValueError("Phase 1 review package path differs from the reviewed package")
    prefix = "a" if case_token == "CASE_A" else "b"
    current_prompt_name = f"case-{prefix}-phase1-prompt.txt"
    if current_prompt_name in (allowed_prompt_mismatch_names or set()):
        raise ValueError("current Phase 1 prompt cannot use a prior mismatch allowance")
    prompt = _protocol_read(
        package / f"case-{prefix}-phase1-prompt.txt", protocol.version)
    rubric_bytes = _protocol_read(
        package / f"case-{prefix}-phase1-rubric.json", protocol.version)
    rubric = json.loads(rubric_bytes)
    try:
        output.decode("utf-8", errors="strict")
        report.decode("utf-8", errors="strict")
        review = json.loads(review_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Phase 1 review artifacts must be strict UTF-8 JSON/text") from None
    expected_keys = {
        "schema_version", "case_token", "prompt_sha256", "rubric_sha256",
        "output_sha256", "source_revision_id_sha256", "reviewer",
        "reviewer_type", "verdict", "criteria", "report_sha256",
        "phase2_material_seen", "phase2_outputs_seen",
    }
    if not isinstance(review, dict) or set(review) != expected_keys:
        raise ValueError("Phase 1 review fields differ from reviewed schema")
    expected_ids = [row["criterion_id"] for row in rubric["criteria"]]
    criteria = review.get("criteria")
    if (not isinstance(criteria, list) or len(criteria) != len(expected_ids)
            or any(not isinstance(row, dict) or set(row) != {
                "criterion_id", "verdict", "evidence"} for row in criteria)
            or sorted(row["criterion_id"] for row in criteria) != sorted(expected_ids)
            or len({row["criterion_id"] for row in criteria}) != len(expected_ids)
            or any(row["verdict"] not in {"pass", "fail"}
                   or not isinstance(row["evidence"], str)
                   or not row["evidence"].strip() for row in criteria)):
        raise ValueError("Phase 1 review criteria are incomplete or malformed")
    verdict = "passed" if all(row["verdict"] == "pass" for row in criteria) else "rejected"
    bindings = {
        "schema_version": "1.0", "case_token": case_token,
        "prompt_sha256": _digest(prompt),
        "rubric_sha256": _digest(rubric_bytes),
        "output_sha256": _digest(output),
        "source_revision_id_sha256": source_revision,
        "report_sha256": _digest(report),
        "phase2_material_seen": False, "phase2_outputs_seen": False,
    }
    if (any(review.get(key) != value for key, value in bindings.items())
            or review.get("reviewer_type") not in {
                "independent_human", "independent_agent"}
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("verdict") != verdict):
        raise ValueError("Phase 1 review binding or aggregate verdict is invalid")
    return {**bindings, "reviewer": review["reviewer"],
            "reviewer_type": review["reviewer_type"],
            "verdict": verdict, "criteria": criteria}


def validate_expertise_task_fit(state: object, *, intent_id: str,
                                revision_hash: str,
                                registration: dict[str, object],
                                case_token: str,
                                pins: list[dict[str, object]]) -> dict[str, object]:
    """Bind treatment to a current review and activation for this protocol."""
    protocol = study_protocol(registration.get("protocol_version", 4))
    definitions = getattr(state, "expertise_definitions")
    activations = getattr(state, "expertise_activation_latest")
    evidence = getattr(state, "evidence")
    key = (intent_id, V4_EXPERTISE_ID, V4_EXPERTISE_VERSION)
    definition = definitions.get(key)
    activation = activations.get(key)
    if (len(pins) != 1 or definition is None or activation is None
            or pins[0].get("expertise_id") != V4_EXPERTISE_ID
            or pins[0].get("version") != V4_EXPERTISE_VERSION
            or pins[0].get("content_sha256") != V4_PROCEDURE_SHA256
            or pins[0].get("definition_ref") != definition.record_id
            or pins[0].get("activation_ref") != activation.record_id
            or definition.payload.get("content_sha256") != V4_PROCEDURE_SHA256
            or definition.payload.get("scope_ref") != intent_id
            or definition.payload.get("revision_hash") != revision_hash
            or activation.payload.get("action") != "activate"
            or activation.payload.get("revision_hash") != revision_hash
            or activation.payload.get("definition_ref") != definition.record_id):
        raise ValueError("v4 expertise pin is not the exact active procedure definition")
    prompts = {
        row["case_token"]: row["prompt_sha256"]
        for row in registration["planned_works"]
        if row["phase"] == "phase2" and row["condition"] == "expertise"
    }
    required_prompts = {
        row["case_token"]: row["prompt_sha256"]
        for row in registration["planned_works"] if row["phase"] == "phase2"
    }
    if set(required_prompts) != set(V4_CASES) or prompts.get(case_token) != required_prompts.get(case_token):
        raise ValueError("v4 expertise review prompt pins are malformed")
    reviews = []
    for record in evidence.values():
        if (record.intent_id != intent_id
                or record.payload.get("source") != f"study_v{protocol.version}_expertise_task_fit_review"
                or record.payload.get("revision_hash") != revision_hash):
            continue
        try:
            detail = json.loads(record.payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if (protocol.version in {5, 6, 7}
                and (detail.get("protocol_version") != protocol.version
                     or detail.get("static_manifest_sha256")
                     != registration.get("static_manifest_sha256"))):
            continue
        report_digest = detail.get("review_report_sha256")
        if (detail.get("study_id") == registration["study_id"]
                and detail.get("case_token") == case_token
                and detail.get("verdict") == "pass"
                and detail.get("reviewer_type") in {"independent_human", "independent_agent"}
                and detail.get("reviewer")
                and detail.get("expertise_id") == V4_EXPERTISE_ID
                and detail.get("version") == V4_EXPERTISE_VERSION
                and detail.get("scope_ref") == intent_id
                and detail.get("expertise_content_sha256") == V4_PROCEDURE_SHA256
                and detail.get("phase2_prompt_sha256") == required_prompts
                and isinstance(report_digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", report_digest)
                and record.payload.get("artifact_digest") == report_digest
                and definition.record_id in record.payload.get("refs", [])
                and f"study/sha256/{V4_PROCEDURE_SHA256}" in record.payload.get("refs", [])
                and f"study/sha256/{report_digest}" in record.payload.get("refs", [])):
            reviews.append(record)
    if not reviews:
        raise ValueError("v4 expertise lacks a current exact task-fit review")
    review = max(reviews, key=lambda item: item.seq)
    if activation.seq <= review.seq:
        raise ValueError("v4 expertise must be activated after its current task-fit review")
    return {"definition": definition, "activation": activation,
            "review": review}


def validate_runtime_binding(registration: dict[str, object],
                             binding: dict[str, object], package: Path,
                             continuation: bytes, review_bytes: bytes,
                             report_bytes: bytes, *,
                             allowed_prompt_mismatch_names: set[str] | None = None
                             ) -> dict[str, object]:
    """Recompute the reviewed Phase 1 review, continuation, and both envelopes."""
    protocol = study_protocol(registration.get("protocol_version"))
    pinned_package, _ = validate_static_package(
        package.parents[2], protocol.manifest_sha256, protocol_version=protocol.version,
        full_verification=False,
        allowed_prompt_mismatch_names=allowed_prompt_mismatch_names)
    if package.resolve() != pinned_package.resolve():
        raise ValueError("runtime binding package path differs from the reviewed package")
    schema = json.loads(_protocol_read(
        package / "phase2-runtime-binding.schema.json", protocol.version))
    if set(binding) != set(schema["properties"]):
        raise ValueError("runtime binding fields differ from reviewed schema")
    case = binding.get("case_token")
    if case not in V4_CASES:
        raise ValueError("runtime binding case token is invalid")
    slug = "a" if case == "CASE_A" else "b"
    if binding.get("static_manifest_sha256") != protocol.manifest_sha256:
        raise ValueError("runtime binding manifest pin differs")
    source_row = next(row for row in registration["planned_works"]
                      if row["case_token"] == case and row["phase"] == "phase1")
    if binding.get("source_revision_id_sha256") != source_row["revision_hash"]:
        raise ValueError("runtime binding source revision differs from registration")
    if binding.get("endpoint") != registration.get("endpoint"):
        raise ValueError("runtime binding endpoint differs from registration")
    prompt1 = _protocol_read(package / f"case-{slug}-phase1-prompt.txt", protocol.version)
    prompt2 = _protocol_read(package / f"case-{slug}-phase2-prompt.txt", protocol.version)
    rubric1 = _protocol_read(package / f"case-{slug}-phase1-rubric.json", protocol.version)
    procedure_ref = json.loads(_protocol_read(
        package / "treatment-procedure-reference.json", protocol.version))
    procedure = _protocol_read(
        package.parents[2] / str(procedure_ref.get("path", "")), protocol.version)
    if (_digest(procedure) != procedure_ref.get("sha256")
            or len(procedure) != procedure_ref.get("bytes")):
        raise ValueError("runtime binding procedure bytes differ from package pin")
    system = _protocol_read(package / "worker-system.txt", protocol.version)
    settings = json.loads(_protocol_read(package / "worker-settings.json", protocol.version))
    if not continuation or _digest(continuation) != binding.get("phase1_output_sha256"):
        raise ValueError("runtime binding output digest differs from raw continuation")
    if _digest(review_bytes) != binding.get("phase1_review_record_sha256"):
        raise ValueError("runtime binding review record digest differs")
    try:
        review = json.loads(review_bytes.decode("utf-8", errors="strict"))
        report_bytes.decode("utf-8", errors="strict")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("runtime binding review/report bytes are malformed") from None
    review_keys = {
        "schema_version", "case_token", "prompt_sha256", "rubric_sha256",
        "output_sha256", "source_revision_id_sha256", "reviewer",
        "reviewer_type", "verdict", "criteria", "report_sha256",
        "phase2_material_seen", "phase2_outputs_seen",
    }
    if (not isinstance(review, dict) or set(review) != review_keys
            or review.get("schema_version") != "1.0"
            or review.get("reviewer_type") not in {"independent_human", "independent_agent"}
            or not isinstance(review.get("reviewer"), str)
            or not review["reviewer"].strip()
            or review.get("case_token") != case
            or review.get("prompt_sha256") != _digest(prompt1)
            or review.get("rubric_sha256") != _digest(rubric1)
            or review.get("output_sha256") != _digest(continuation)
            or review.get("source_revision_id_sha256") != source_row["revision_hash"]
            or review.get("report_sha256") != _digest(report_bytes)
            or review.get("verdict") != "passed"
            or review.get("phase2_material_seen") is not False
            or review.get("phase2_outputs_seen") is not False):
        raise ValueError("runtime binding Phase 1 review does not accept exact source output")
    required_ids = [item["criterion_id"] for item in json.loads(rubric1)["criteria"]]
    criteria = review.get("criteria")
    criterion_ids = ([item.get("criterion_id") for item in criteria
                      if isinstance(item, dict)]
                     if isinstance(criteria, list) else [])
    if (not isinstance(criteria, list)
            or len(criterion_ids) != len(criteria)
            or sorted(criterion_ids) != sorted(required_ids)
            or len(set(criterion_ids)) != len(required_ids)
            or any(set(item) != {"criterion_id", "verdict", "evidence"}
                   for item in criteria)
            or any(item.get("verdict") != "pass"
                   or not isinstance(item.get("evidence"), str)
                   or not item["evidence"].strip() for item in criteria)):
        raise ValueError("runtime binding review criteria are incomplete or not passing")
    if (binding.get("phase1_prompt_sha256") != _digest(prompt1)
            or binding.get("phase2_prompt_sha256") != _digest(prompt2)
            or binding.get("accepted_continuation_raw_sha256") != _digest(continuation)
            or binding.get("worker_system_bytes_sha256") != _digest(system)
            or binding.get("worker_settings_sha256") != _digest(json.dumps(
                settings, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False).encode("utf-8"))
            or binding.get("treatment_procedure_sha256") != _digest(procedure)
            or binding.get("arm_order") != registration["condition_order_by_case"][case]
            or binding.get("phase1_attempt_status") != "succeeded"
            or binding.get("phase1_review_verdict") != "passed"
            or binding.get("continuation_status") != "accepted"
            or binding.get("before_any_phase2_dispatch") is not True):
        raise ValueError("runtime binding static pins or gate statuses differ")
    card_template = _protocol_read(package / "return-card.template.txt", protocol.version)
    card = card_template.replace(b"{{CASE_TOKEN}}", case.encode("ascii"))
    baseline_user = card + b"\n" + prompt2 + b"\n" + continuation
    expertise_user = baseline_user + b"\n" + procedure
    if (binding.get("return_card_bytes_sha256") != _digest(card)
            or binding.get("baseline_user_message_bytes_sha256") != _digest(baseline_user)
            or binding.get("expertise_user_message_bytes_sha256") != _digest(expertise_user)):
        raise ValueError("runtime binding exact worker input bytes differ")
    endpoint = binding.get("endpoint")
    output: dict[str, object] = {}
    for condition, user_bytes in (("baseline", baseline_user),
                                   ("expertise", expertise_user)):
        _, canonical, body = build_request(
            protocol.version, endpoint=endpoint, system=system, user=user_bytes)
        output[f"{condition}_canonical_request_envelope_sha256"] = _digest(canonical)
        if protocol.version in {5, 6, 7}:
            output[f"{condition}_canonical_request_body_sha256"] = _digest(body)
    for key, value in output.items():
        if binding.get(key) != value:
            raise ValueError(f"runtime binding envelope digest differs: {key}")
    return {"baseline_user_message": baseline_user,
            "expertise_user_message": expertise_user,
            **output}


def validate_score(score: object, *, answer_bytes: bytes, rubric_bytes: bytes,
                   report_bytes: bytes,
                   protocol_version: int = 4) -> dict[str, object]:
    """Pure schema and arithmetic validation for a released blinded score."""
    if not isinstance(score, dict):
        raise ValueError("score must be a JSON object")
    rubric = json.loads(rubric_bytes.decode("utf-8", errors="strict"))
    required = {"schema_version", "case_token", "blinded_label", "answer_sha256",
                "rubric_sha256", "criteria", "continuation_use", "total_awarded",
                "max_points", "passed", "mandatory_completeness_gate_passed",
                "treatment_inference_limits", "scorer", "report_sha256"}
    if set(score) != required:
        raise ValueError("score fields differ from frozen schema")
    rubric_criteria = rubric["criteria"]
    score_rows = score["criteria"]
    if not isinstance(score_rows, list) or len(score_rows) != len(rubric_criteria):
        raise ValueError("score must include every criterion exactly once")
    expected_ids = [row["criterion_id"] for row in rubric_criteria]
    if [row.get("criterion_id") for row in score_rows] != expected_ids:
        raise ValueError("score criterion IDs/order differ from rubric")
    for row in score_rows:
        if (set(row) != {"criterion_id", "points_awarded", "finding"}
                or type(row["points_awarded"]) is not int
                or row["points_awarded"] not in (0, 1)
                or not isinstance(row["finding"], str) or not row["finding"].strip()):
            raise ValueError("score criterion row is malformed")
    total = sum(row["points_awarded"] for row in score_rows)
    gate = score["mandatory_completeness_gate_passed"]
    continuation = score["continuation_use"]
    if (protocol_version in {4, 5} and score.get("case_token") == "CASE_B"
            and score.get("passed") is True
            and next(row for row in score_rows
                     if row["criterion_id"] == "b2_solved_acceleration")["points_awarded"] != 1):
        raise ValueError("Case B pass requires solved acceleration")
    passed = total >= rubric["pass_threshold"] and gate is True
    if (score["schema_version"] != "1.0"
            or score["case_token"] != rubric["case_token"]
            or score["blinded_label"] not in {"X", "Y"}
            or score["answer_sha256"] != _digest(answer_bytes)
            or score["rubric_sha256"] != _digest(rubric_bytes)
            or score["report_sha256"] != _digest(report_bytes)
            or score["total_awarded"] != total
            or score["max_points"] != rubric["total_points"]
            or not isinstance(gate, bool)
            or score["passed"] is not passed
            or not isinstance(score["treatment_inference_limits"], str)
            or not score["treatment_inference_limits"].strip()
            or not isinstance(score["scorer"], str) or not score["scorer"].strip()
            or not isinstance(continuation, dict)
            or set(continuation) != {"finding", "evidence", "excluded_from_numeric_total"}
            or continuation.get("finding") not in {"supported", "not_supported", "not_assessable"}
            or not isinstance(continuation.get("evidence"), str)
            or continuation.get("excluded_from_numeric_total") is not True):
        raise ValueError("score identity, arithmetic, pass gate or artifact pins differ")
    if protocol_version in {4, 5} and score["case_token"] == "CASE_B":
        solved = next(row for row in score_rows
                      if row["criterion_id"] == "b2_solved_acceleration")
        if score["passed"] and solved["points_awarded"] != 1:
            raise ValueError("Case B pass requires solved acceleration")
    return score
