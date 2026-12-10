"""Exchange advisory plans and platform receipts as local artifacts."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree

from ozagia.core.bounded_read import read_bytes
from ozagia.core.process_interop import _read_local

_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_PROVIDERS = {"github-actions", "gitlab-ci", "generic"}
_KINDS = {"integration", "release", "test"}


def _digest(value: dict) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def handoff(plan: dict, provider: str) -> dict:
    """Emit a deterministic platform input without checkout-local paths or commands."""
    if provider not in _PROVIDERS:
        raise ValueError("unsupported platform provider")
    source = plan["source"]
    hotfix = plan.get("hotfix")
    if hotfix is not None:
        local = hotfix.get("local_evidence", {})
        if local.get("status") != "resolved":
            raise ValueError("handoff requires an exactly resolved hotfix ref")
        commit = local["commit"]
        if commit != source.get("head"):
            raise ValueError("check out the hotfix source before exporting its plan")
    else:
        commit = source.get("head")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError("handoff requires a committed checkout")
    fields = ("id", "disposition", "depends_on", "effect", "expected_evidence")
    payload = {
        "schema_version": 1, "type": "ozagia.process-handoff", "advisory": True,
        "provider": provider, "commit": commit, "intent": plan["intent"], "component": plan["component"],
        "library_digest": plan["library_digest"], "organisation_digest": plan["organisation_digest"],
        "stages": [{key: stage[key] for key in fields} for stage in plan["stages"]],
        "requirements": [item["id"] for stage in plan["stages"] for item in stage.get("requirements", [])],
    }
    return {**payload, "handoff_digest": _digest(payload)}


def _read_handoff(path: Path) -> dict:
    _, data = _read_local(path)
    if (not isinstance(data, dict) or data.get("type") != "ozagia.process-handoff"
            or type(data.get("schema_version")) is not int or data["schema_version"] != 1
            or data.get("advisory") is not True):
        raise ValueError("expected an Ozagia process handoff v1")
    digest = data.pop("handoff_digest", None)
    if digest != _digest(data):
        raise ValueError("handoff digest does not match its contents")
    provider, commit, stages = (data.get(key) for key in ("provider", "commit", "stages"))
    if (not isinstance(provider, str) or provider not in _PROVIDERS or not isinstance(commit, str)
            or not _COMMIT.fullmatch(commit) or not isinstance(stages, list)
            or any(not isinstance(stage, dict) or not isinstance(stage.get("id"), str) for stage in stages)):
        raise ValueError("invalid handoff provider, commit, or stages")
    return {**data, "handoff_digest": digest}


def _receipt(path: Path, exchange: dict) -> dict:
    pin, data = _read_local(path)
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError(f"{path}: expected a platform receipt v1")
    keys = ("provider", "commit", "handoff_digest")
    if any(data.get(key) != exchange[key] for key in keys):
        raise ValueError(f"{path}: receipt provider, commit, or handoff digest does not match")
    kind, stage, run_id, conclusion = (data.get(key) for key in ("kind", "stage", "run_id", "conclusion"))
    if (not isinstance(kind, str) or kind not in _KINDS
            or stage not in [item["id"] for item in exchange["stages"]]
            or not isinstance(run_id, str) or not re.fullmatch(r"[\w./:@-]{1,160}", run_id, flags=re.ASCII)
            or conclusion not in ("passed", "failed", "pending", "unknown")):
        raise ValueError(f"{path}: invalid receipt kind, stage, run ID, or conclusion")
    artifact_digest = data.get("artifact_digest")
    if artifact_digest is not None and (not isinstance(artifact_digest, str) or not _DIGEST.fullmatch(artifact_digest)):
        raise ValueError(f"{path}: invalid artifact SHA-256")
    return {"source": pin, "kind": kind, "stage": stage, "run_id": run_id,
            "reported_conclusion": conclusion, "artifact_digest": artifact_digest}


def _junit(path: Path) -> dict:
    path = path.absolute()
    raw = read_bytes(path.parent, path, 2 * 1024 * 1024)
    text = raw.decode("utf-8-sig")
    if "\x00" in text or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        raise ValueError(f"{path}: JUnit DTDs and entities are unsupported")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise ValueError(f"{path}: invalid JUnit XML: {exc}") from exc
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"{path}: expected a JUnit testsuite or testsuites element")
    counts = dict.fromkeys(("tests", "failed", "errors", "skipped"), 0)
    for case in root.iter("testcase"):
        counts["tests"] += 1
        for tag, key in (("failure", "failed"), ("error", "errors"), ("skipped", "skipped")):
            counts[key] += case.find(tag) is not None
    return {"source": {"path": str(path), "digest": hashlib.sha256(raw).hexdigest()}, "counts": counts}


def _native_run(path: Path, exchange: dict) -> dict:
    pin, data = _read_local(path)
    provider = exchange["provider"]
    if provider == "generic" or not isinstance(data, dict):
        raise ValueError(f"{path}: native runs require a GitHub Actions or GitLab CI handoff and a JSON object")
    if provider == "github-actions":
        commit = data.get("head_sha")
        status = data.get("status")
        if status == "completed":
            status = data.get("conclusion")
        elif status not in ("requested", "waiting", "pending", "queued", "in_progress"):
            status = "unknown"
    else:
        commit = data.get("sha")
        status = data.get("status")
    if commit != exchange["commit"] or type(data.get("id")) is not int or data["id"] <= 0:
        raise ValueError(f"{path}: native run requires a positive run ID and the handoff commit")
    if not isinstance(status, str):
        status = "unknown"
    conclusion = {"success": "passed", "failure": "failed", "failed": "failed", "pending": "pending",
                  "running": "pending", "created": "pending", "queued": "pending", "in_progress": "pending",
                  "requested": "pending", "waiting": "pending"}.get(status, "unknown")
    return {"source": pin, "kind": "integration", "run_id": str(data["id"]),
            "reported_conclusion": conclusion, "correlation": "commit-only"}


def observations(path: Path, receipts: list[Path], junit: list[Path], native_runs: list[Path]) -> dict:
    if not receipts and not junit and not native_runs:
        raise ValueError("provide at least one --receipt, --junit, or --native-run artifact")
    exchange = _read_handoff(path)
    records = [_receipt(receipt, exchange) for receipt in receipts]
    reports = [_junit(report) for report in junit]
    test_digests = {record["artifact_digest"] for record in records if record["kind"] == "test"}
    for report in reports:
        report["receipt_match"] = report["source"]["digest"] in test_digests
    return {"schema_version": 1, "status": "reported", "handoff_digest": exchange["handoff_digest"],
            "provider": exchange["provider"], "commit": exchange["commit"], "receipts": records,
            "native_runs": [_native_run(run, exchange) for run in native_runs],
            "junit": reports, "independently_verified": False}
