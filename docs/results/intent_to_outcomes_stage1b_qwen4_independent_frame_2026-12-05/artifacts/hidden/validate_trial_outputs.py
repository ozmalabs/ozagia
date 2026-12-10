"""Apply the frozen hidden validator to each completed trial worktree."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parents[1]
RUN = Path("/tmp/ozagia-stage1b-qwen4-independent-frame-2026-12-05/run")
TRIALS = (
    ("state-01-a", "A"), ("state-04-a", "A"),
    ("state-02-b", "B"), ("state-06-a", "A"),
    ("state-03-b", "B"), ("state-05-b", "B"),
)

spec = importlib.util.spec_from_file_location(
    "hidden_project_state",
    ARTIFACTS / "hidden" / "validate_project_state.py")
if spec is None or spec.loader is None:
    raise SystemExit("could not load the frozen hidden validator")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

results = []
for task_id, frame in TRIALS:
    source = RUN / "work" / f"{task_id}-graph_intent-r1" / "src" / "project_state.py"
    try:
        validator.validate(source)
    except AssertionError as exc:
        results.append({"task_id": task_id, "frame": frame,
                        "source": str(source), "passed": False,
                        "failure": str(exc) or "hidden assertion failed"})
    else:
        results.append({"task_id": task_id, "frame": frame,
                        "source": str(source), "passed": True})

report = {
    "schema": "ozagia.stage1b.hidden_trial_validation.v1",
    "registration": "registration.json",
    "hidden_validator_sha256": "423f555cb51a0a75bc297b743ec9829510ae581bbf1fa63f60f517ea6d9c25b4",
    "results": results,
    "summary": {
        "A": {"passed": sum(r["passed"] for r in results if r["frame"] == "A"),
              "total": sum(r["frame"] == "A" for r in results)},
        "B": {"passed": sum(r["passed"] for r in results if r["frame"] == "B"),
              "total": sum(r["frame"] == "B" for r in results)},
    },
}
(ARTIFACTS / "hidden-validation.json").write_text(
    json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps(report["summary"], sort_keys=True))
