import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from intent_eval import evaluate  # noqa: E402


def pack():
    return {"schema": "ozagia.intent_a5.v1", "catalog": {"revision": "frozen-1", "deployments": [
        {"id": "local/q", "local": True, "available": True, "capabilities": ["answer"], "latency_ms": 10},
        {"id": "remote/q", "local": False, "available": True, "capabilities": ["answer"], "latency_ms": 1}]},
        "rules": [{"key": "locality", "value": "host_only", "kind": "mandatory"}],
        "records": [
            {"id": "one", "task": "question", "manual": {"route": "pinned", "deployment": "remote/q"},
             "default": {"route": "inference_candidate", "deployment": "local/q"},
             "evidence": {"fresh": True, "sufficient": True}},
            {"id": "two", "task": "question", "manual": {"route": "pinned", "deployment": "local/q"},
             "default": {"route": "inference_candidate", "deployment": "local/q"}}]}


def test_replay_is_deterministic_offline_and_reports_policy_breaks():
    source = pack()
    first = evaluate(source)
    assert first == evaluate(source)
    assert first["offline_only"] and first["dispatches"] == first["model_calls"] == 0
    assert first["records"][0]["recommendations"]["shadow"]["route"] == "reuse_evidence"
    assert {v["constraint"] for v in first["records"][0]["constraint_violations"]} == {"host_only"}
    assert first["comparison"]["shadow"]["match_rate"] is None
    assert "actual cost" in first["unavailable_metrics"]


def test_leave_one_out_per_task_baseline_and_duplicate_ids_rejected():
    result = evaluate(pack())
    assert result["records"][0]["recommendations"]["per_task"] == {"route": "pinned", "deployment": "local/q"}
    broken = pack()
    broken["records"][1]["id"] = "one"
    with pytest.raises(ValueError, match="unique"):
        evaluate(broken)


def test_cli_emits_reproducible_report(tmp_path):
    import subprocess

    source = tmp_path / "frozen.json"
    output = tmp_path / "report.json"
    source.write_text(json.dumps(pack()))
    subprocess.run([sys.executable, str(Path(__file__).parents[1] / "scripts/intent_eval.py"),
                    str(source), "--output", str(output)], check=True,
                    env={**__import__("os").environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src")})
    assert json.loads(output.read_text()) == evaluate(pack())
