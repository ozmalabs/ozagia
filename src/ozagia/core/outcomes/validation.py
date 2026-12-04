"""Deterministic validation evidence for the Stage 1 outcome slice.

The outcome journal stores an ``EvidenceReference``; the durable evidence
record itself is written through :mod:`ozagia.core.evidence_store` so there is
still one evidence journal.  A worker's success response is not validation:
this module runs ``git diff --check`` and parses the Python target, records
their commands and exit codes, and binds the evidence to the target digest and
intent revision.
"""

from __future__ import annotations

import ast
import hashlib
import math
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from ozagia.core import evidence_store as ES
from ozagia.core import contracts as C
from ozagia.edit import txn

from . import records as R
from .effects import (
    DEFAULT_MAX_BYTES,
    EffectResult,
    resolve_target,
    sha256_bytes,
    sha256_file,
)
from .errors import OutcomeStaleError, OutcomeValidationError
from .store import OutcomeStore

VALIDATION_SOURCE = "ozagia.outcomes.validation"
VALIDATION_METHOD = "git_diff_check+python_ast_parse"
VALIDATION_COVERAGE = "diff_whitespace+syntax"
DEFAULT_TIMEOUT_S = 30.0
MAX_OUTPUT_BYTES = 1_048_576
MAX_TEST_ARGC = 128
MAX_TEST_ARG_BYTES = 16_384
MAX_TEST_TIMEOUT_S = 600.0


@dataclass(frozen=True)
class ValidationCheck:
    name: str
    command: str
    exit_code: int
    state: str
    output_digest: str | None = None
    stdout: str = ""
    stderr: str = ""
    output_bytes: int | None = None
    output_truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        result = {
            "name": self.name,
            "command": self.command,
            "exit_code": self.exit_code,
            "state": self.state,
            "output_digest": self.output_digest,
        }
        if self.output_bytes is not None:
            result["output_bytes"] = self.output_bytes
            result["output_truncated"] = self.output_truncated
        return result


@dataclass(frozen=True)
class ValidationResult:
    intent_id: str
    revision_hash: str
    target: str
    artifact_digest: str | None
    evidence_ref: str
    evidence_record_id: str
    evidence_record_hash: str | None
    evidence_id: str | None
    passed: bool
    method: str
    coverage: str
    freshness: str
    checks: tuple[ValidationCheck, ...] = ()
    duplicate: bool = False
    effect_ref: str | None = None
    record: dict[str, Any] = field(default_factory=dict)

    @property
    def current(self) -> bool:
        return self.freshness == "current"

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent_id": self.intent_id,
            "revision_hash": self.revision_hash,
            "target": self.target,
            "artifact_digest": self.artifact_digest,
            "evidence_ref": self.evidence_ref,
            "evidence_record_id": self.evidence_record_id,
            "evidence_record_hash": self.evidence_record_hash,
            "evidence_id": self.evidence_id,
            "passed": self.passed,
            "method": self.method,
            "coverage": self.coverage,
            "freshness": self.freshness,
            "duplicate": self.duplicate,
            "effect_ref": self.effect_ref,
            "checks": [check.to_dict() for check in self.checks],
        }


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _digest_output(stdout: bytes, stderr: bytes) -> str:
    return C.content_hash({
        "stdout_sha256": sha256_bytes(stdout),
        "stderr_sha256": sha256_bytes(stderr),
    })


def _bounded_output(value: bytes) -> str:
    text = value[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    return " ".join(text.split())[:R.MAX_DETAIL]


def _run(argv: Sequence[str], *, cwd: Path, timeout_s: float) -> ValidationCheck:
    display = " ".join(shlex.quote(part) for part in argv)
    try:
        completed = subprocess.run(
            list(argv), cwd=str(cwd), capture_output=True,
            timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or b""
        stderr = exc.stderr or b"timed out"
        return ValidationCheck(
            name="command", command=display, exit_code=124, state="failed",
            output_digest=_digest_output(stdout, stderr),
            stdout=_bounded_output(stdout), stderr=_bounded_output(stderr))
    except OSError as exc:
        return ValidationCheck(
            name="command", command=display, exit_code=127, state="failed",
            output_digest=None, stderr=str(exc)[:R.MAX_DETAIL])
    code = completed.returncode
    return ValidationCheck(
        name="command", command=display, exit_code=code,
        state="passed" if code == 0 else "failed",
        output_digest=_digest_output(completed.stdout, completed.stderr),
        stdout=_bounded_output(completed.stdout),
        stderr=_bounded_output(completed.stderr))


def _git_diff_check(root: Path, target: str, *,
                    timeout_s: float) -> ValidationCheck:
    argv = ["git", "--no-pager", "diff", "--check", "--", target]
    check = _run(argv, cwd=root, timeout_s=timeout_s)
    return ValidationCheck(**{**check.__dict__, "name": "git_diff_check"})


def _python_ast_check(root: Path, target: str, *,
                      timeout_s: float) -> ValidationCheck:
    del timeout_s  # parsing is in-process and bounded by the read limit
    code = (
        "import ast,sys; p=sys.argv[1]; "
        "ast.parse(open(p, encoding='utf-8').read(), p)"
    )
    display = " ".join(shlex.quote(part) for part in
                       [sys.executable, "-c", code, target])
    try:
        source = txn.read_source(
            root, target, suffixes=(".py", ".pyi"),
            max_bytes=DEFAULT_MAX_BYTES, error_cls=OutcomeValidationError)
    except Exception as exc:
        return ValidationCheck(
            name="python_ast_parse", command=display, exit_code=1,
            state="failed", output_digest=None,
            stderr=str(exc)[:R.MAX_DETAIL])
    try:
        ast.parse(source.text, filename=target)
    except SyntaxError as exc:
        detail = f"{exc.msg} (line {exc.lineno})"
        return ValidationCheck(
            name="python_ast_parse", command=display, exit_code=1,
            state="failed", output_digest=None, stderr=detail)
    return ValidationCheck(
        name="python_ast_parse", command=display, exit_code=0,
        state="passed", output_digest=None)


def _test_argv_check(root: Path, argv: Sequence[str], *,
                     timeout_s: float) -> ValidationCheck:
    """Run one explicit argv vector without a shell and bound runtime/output."""
    if (not isinstance(argv, (list, tuple)) or not argv
            or len(argv) > MAX_TEST_ARGC
            or any(not isinstance(part, str) or not part or "\x00" in part
                   for part in argv)):
        raise OutcomeValidationError(
            "test_argv must be a bounded non-empty argv vector")
    try:
        arg_bytes = sum(len(part.encode("utf-8")) for part in argv)
    except UnicodeEncodeError:
        raise OutcomeValidationError("test_argv contains invalid Unicode") from None
    if arg_bytes > MAX_TEST_ARG_BYTES:
        raise OutcomeValidationError(
            f"test_argv exceeds {MAX_TEST_ARG_BYTES} UTF-8 bytes")
    if (not math.isfinite(timeout_s) or timeout_s <= 0
            or timeout_s > MAX_TEST_TIMEOUT_S):
        raise OutcomeValidationError(
            f"test timeout must be in (0, {MAX_TEST_TIMEOUT_S:g}] seconds")
    display = " ".join(shlex.quote(part) for part in argv)
    digest = hashlib.sha256()
    captured = bytearray()
    output_size = 0
    read_error: list[BaseException] = []
    try:
        process = subprocess.Popen(
            list(argv), cwd=str(root), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, shell=False, start_new_session=True)
    except OSError as exc:
        return ValidationCheck(
            name="argv_test", command=display, exit_code=127,
            state="failed", stderr=str(exc)[:R.MAX_DETAIL])

    def drain() -> None:
        nonlocal output_size
        assert process.stdout is not None
        try:
            while True:
                chunk = process.stdout.read(64 * 1024)
                if not chunk:
                    return
                digest.update(chunk)
                output_size += len(chunk)
                room = MAX_OUTPUT_BYTES - len(captured)
                if room > 0:
                    captured.extend(chunk[:room])
        except BaseException as exc:  # preserve reader failure as failed check
            read_error.append(exc)

    reader = threading.Thread(target=drain, name="outcomes-test-output",
                              daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout_s
    timed_out = False
    try:
        return_code = process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if os.name == "posix" and hasattr(os, "killpg"):
                os.killpg(process.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            else:  # pragma: no cover - Windows fallback
                process.kill()
        except ProcessLookupError:
            pass
        return_code = process.wait()
    reader.join(timeout=max(0.0, deadline - time.monotonic()))
    if reader.is_alive():
        # The direct command may have exited while a descendant still holds
        # the captured pipe. Tear down the command's process group as well.
        try:
            if os.name == "posix" and hasattr(os, "killpg"):
                os.killpg(process.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            elif process.poll() is None:  # pragma: no cover - Windows fallback
                process.kill()
        except ProcessLookupError:
            pass
        reader.join(timeout=1)
        if reader.is_alive():
            process.stdout.close()  # type: ignore[union-attr]
            reader.join(timeout=1)
        read_error.append(RuntimeError("test output reader did not finish"))
    output = bytes(captured).decode("utf-8", errors="replace")
    suffix = (f" [output truncated; {output_size} bytes total]"
              if output_size > len(captured) else "")
    state = "passed" if return_code == 0 and not timed_out and not read_error \
        else "failed"
    code = 124 if timed_out else (return_code if return_code >= 0 else 128 - return_code)
    return ValidationCheck(
        name="argv_test", command=display, exit_code=code, state=state,
        output_digest=digest.hexdigest(), stdout=(output + suffix)[:R.MAX_DETAIL],
        output_bytes=output_size,
        output_truncated=output_size > len(captured),
        stderr=("timed out" if timed_out else
                "test output collection failed" if read_error else ""))


def _evidence_key(effect: EffectResult, artifact_digest: str | None,
                  passed: bool, observed_at: int | str) -> str:
    digest = C.content_hash({
        "effect_key": effect.effect_key,
        "revision_hash": effect.revision_hash,
        "artifact_digest": artifact_digest,
        "passed": passed,
        "observed_at": observed_at,
    })
    return f"validation-{digest[:40]}"


def validate_effect(store: OutcomeStore, effect: EffectResult, *,
                    target: str | None = None,
                    evidence_id: Any = None,
                    actor: Any = None,
                    idempotency_key: str | None = None,
                    observed_at: int | str | None = None,
                    now_ms: int | None = None,
                    timeout_s: float = DEFAULT_TIMEOUT_S,
                    require_current_revision: bool = True,
                    test_argv: Sequence[str] | None = None) -> ValidationResult:
    """Run the Stage 1 checks and record durable evidence.

    ``test_argv`` is one explicit command vector, never a shell string. It
    executes with the caller's privileges in the repository root; it is not
    a sandbox. The command is time/output bounded, and its output digest and
    observed byte count are recorded. When supplied, the effect target hash
    is checked again after the command so a test that mutates its target
    cannot pass validation.

    The evidence record is appended to the evidence store first, then an
    ``EvidenceReference`` is appended to the outcome journal.  The outcome
    reference names the evidence-store record id and digest; it does not copy
    the evidence payload into the work journal. By default, the effect must
    belong to the current intent revision both before checks and when the
    outcome evidence reference is appended.
    """
    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    if not isinstance(effect, EffectResult):
        raise OutcomeValidationError("effect must be an EffectResult")
    if (not math.isfinite(timeout_s) or timeout_s <= 0
            or (test_argv is not None and timeout_s > MAX_TEST_TIMEOUT_S)):
        raise OutcomeValidationError(
            f"timeout_s must be positive and finite; argv tests are capped at "
            f"{MAX_TEST_TIMEOUT_S:g} seconds")
    state = store.materialize()
    intent = state.intent(effect.intent_id)
    state.revision(intent.intent_id, effect.revision_hash)
    if (require_current_revision
            and effect.revision_hash != intent.current_revision.revision_hash):
        raise OutcomeStaleError(
            "the effect belongs to an older intent revision")
    if effect.target and target is not None and target != effect.target:
        raise OutcomeValidationError(
            "validation target does not match the effect target")
    target_value = R.ref(target or effect.target, "target")
    assert target_value is not None
    path = resolve_target(store.root, target_value)
    if path.suffix.lower() not in (".py", ".pyi"):
        raise OutcomeValidationError(
            "Stage 1 validation requires a Python (.py/.pyi) target")
    artifact = sha256_file(path)
    expected = effect.new_hash
    freshness = "current" if artifact is not None and artifact == expected \
        else "stale"
    moment = _now_ms() if now_ms is None else R.timestamp(now_ms, "now_ms")
    observed = moment if observed_at is None else observed_at
    diff_check = _git_diff_check(store.root, target_value,
                                 timeout_s=timeout_s)
    ast_check = _python_ast_check(store.root, target_value,
                                  timeout_s=timeout_s)
    check_list = [diff_check, ast_check]
    if test_argv is not None:
        check_list.append(_test_argv_check(
            store.root, test_argv, timeout_s=timeout_s))
        after_test_artifact = sha256_file(path)
        unchanged = after_test_artifact == artifact
        check_list.append(ValidationCheck(
            name="target_unchanged_after_test",
            command="sha256(target) before/after argv_test",
            exit_code=0 if unchanged else 1,
            state="passed" if unchanged else "failed",
            output_digest=after_test_artifact))
        if not unchanged:
            freshness = "stale"
    after_validation_artifact = sha256_file(path)
    unchanged_after_validation = after_validation_artifact == artifact
    check_list.append(ValidationCheck(
        name="target_unchanged_after_validation",
        command="sha256(target) before/after validation checks",
        exit_code=0 if unchanged_after_validation else 1,
        state="passed" if unchanged_after_validation else "failed",
        output_digest=after_validation_artifact))
    if not unchanged_after_validation:
        freshness = "stale"
    checks = tuple(check_list)
    passed = bool(
        all(check.state == "passed" and check.exit_code == 0
            for check in checks)
        and freshness == "current")
    command = diff_check.command
    overall_exit = 0 if passed else 1
    method = (VALIDATION_METHOD + "+argv_test"
              if test_argv is not None else VALIDATION_METHOD)
    coverage = (VALIDATION_COVERAGE + "+test_command"
                if test_argv is not None else VALIDATION_COVERAGE)
    if freshness != "current":
        coverage = "diff_whitespace+syntax+drifted_artifact"
    notes = "; ".join(
        f"{check.name}={check.state}:{check.exit_code}" for check in checks)
    detail = f"{notes}; artifact={artifact or 'absent'}; " \
             f"freshness={freshness}"

    evidence_key = idempotency_key or _evidence_key(
        effect, artifact, passed, observed)
    refs: dict[str, Any] = {}
    if effect.expected_base:
        refs["source_hash"] = effect.expected_base
    if artifact:
        refs["output_digest"] = artifact
    evidence = ES.record_validation(
        store.root, source=VALIDATION_SOURCE, command=command,
        exit_code=overall_exit, target=target_value,
        method=method, passed=passed, observed_at=observed,
        expected_base=effect.expected_base, observed_base=effect.observed_base,
        artifact_digest=artifact, coverage=coverage,
        checks=[check.to_dict() for check in checks], refs=refs,
        now_ms=moment, idempotency_key=evidence_key)
    evidence_record = evidence["record"]
    evidence_record_id = evidence_record["record_id"]
    evidence_record_hash = evidence_record.get("record_hash")
    result_refs = [
        f"evidence:{evidence_record_id}",
        f"evidence_hash:{evidence_record_hash}",
        f"target:{target_value}",
    ]
    if effect.effect_ref:
        result_refs.append(f"effect:{effect.effect_ref}")
    elif effect.effect_key:
        result_refs.append(f"effect_key:{effect.effect_key}")
    outcome_key = idempotency_key or _evidence_key(
        effect, artifact, passed, observed)
    outcome = store.record_evidence(
        intent.intent_id, source=VALIDATION_SOURCE, evidence_id=evidence_id,
        artifact_digest=artifact, method=VALIDATION_METHOD,
        coverage=coverage, freshness=freshness, refs=result_refs,
        detail=detail, revision_hash=effect.revision_hash, actor=actor,
        idempotency_key=outcome_key, now_ms=moment,
        require_current_revision=require_current_revision)
    return ValidationResult(
        intent_id=intent.intent_id,
        revision_hash=effect.revision_hash,
        target=target_value,
        artifact_digest=artifact,
        evidence_ref=outcome["record_id"],
        evidence_record_id=evidence_record_id,
        evidence_record_hash=evidence_record_hash,
        evidence_id=outcome.get("evidence_id"),
        passed=passed,
        method=method,
        coverage=coverage,
        freshness=freshness,
        checks=checks,
        duplicate=bool(outcome.get("duplicate")),
        effect_ref=effect.effect_ref,
        record=outcome["record"],
    )


def read_validation_record(root: str | Path,
                           record_id: str) -> dict[str, Any] | None:
    """Read one validation record from the evidence journal, or ``None``."""
    value = R.identifier(record_id, "record_id")
    view = ES.read_store(root, limit=ES.MAX_RECORDS, kind="validation")
    for record in view["records"]:
        if record.get("record_id") == value:
            return record
    return None


def validation_record_for_ref(root: str | Path,
                              evidence_ref: str) -> dict[str, Any] | None:
    """Resolve the evidence-store record named by an outcome evidence ref."""
    if not isinstance(evidence_ref, str):
        return None
    marker = "evidence:"
    if not evidence_ref.startswith(marker):
        return None
    return read_validation_record(root, evidence_ref[len(marker):])


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "MAX_OUTPUT_BYTES",
    "VALIDATION_COVERAGE",
    "VALIDATION_METHOD",
    "VALIDATION_SOURCE",
    "ValidationCheck",
    "ValidationResult",
    "read_validation_record",
    "validate_effect",
    "validation_record_for_ref",
]
