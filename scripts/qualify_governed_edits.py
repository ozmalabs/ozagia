"""Exercise a real two-step Ozagia project against an isolated Git checkout."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import time

from ozagia.core.outcomes import OutcomeStore
from ozagia.edit.dispatch import apply_edit_script
from ozagia.edit.representations import inspect
from ozagia.harness.project_runner import ACTOR, ProjectRunner, UNIT, candidate


def qualify(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    root = directory / "checkout"
    os.environ["OZAGIA_STATE_DIR"] = str(directory / "state")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    file = root / "status.md"
    file.write_text("# Status\nDraft\n")
    subprocess.run(["git", "add", file.name], cwd=root, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Qualification",
            "-c",
            "user.email=qualification@example.invalid",
            "commit",
            "-qm",
            "Base",
        ],
        cwd=root,
        check=True,
    )
    store = OutcomeStore(root, state_dir=directory / "outcomes", actor=ACTOR)
    intent = store.submit_intent("Qualify native governed edits")["intent_id"]
    first = store.add_work(intent, "Reviewed")["work_id"]
    second = store.add_work(intent, "Approved", depends_on=[first])["work_id"]
    milestone = store.add_work(
        intent, "Verify history", kind="milestone", depends_on=[first, second]
    )["work_id"]
    now = time.time_ns() // 1_000_000
    policy = {
        "revision": store.inspect(intent)["intent"]["revision_hash"],
        "baseline": candidate(root),
        "policy_id": "local-qualification",
        "milestone": milestone,
        "max_attempts": 1,
        "verify_sha256": "local-byte-check",
        "tasks": {
            k: {"paths": [file.name], "edit_seconds": 10, "verify_seconds": 5}
            for k in (first, second)
        },
        "window": {
            "window_id": "qualification",
            "starts_at_ms": now - 1000,
            "ends_at_ms": now + 300000,
            "limit_units": 90,
            "consumed_units": 0,
            "uncertainty_units": 0,
            "settled_units_included": 0,
            "source_ref": "operator",
            "unit": UNIT,
            "mode": "hard",
            "enforcement": "local_admission",
        },
    }
    store.append_event(intent, "project.runner.authorization", {"policy": policy["policy_id"]})

    def execute(row, _config, _paused):
        script = {
            "file": file.name,
            "ops": [{"op": "replace_section_body", "section": "Status", "text": row["title"]}],
        }
        preview = apply_edit_script(root, script)
        result = apply_edit_script(
            root,
            {**script, "base_sha256": preview["base_sha256"], "review": preview["review"]},
            write=True,
        )
        if not result["verified"]:
            raise RuntimeError("readback failed")

    def verify(row, _config):
        expected = ("# Status\n" + row["title"] + "\n").encode()
        record = inspect(root, file.name, "history")["history"][0]
        ok = (
            file.read_bytes() == expected
            and record["project"]["work"] == row["work_id"]
            and record["verified"]
        )
        return (0 if ok else 1), json.dumps(record)

    runner = ProjectRunner(store, intent, policy, execute, verify)
    states = [runner.tick() for _ in range(3)]
    rows = inspect(root, file.name, "history")["history"]
    if len(rows) != 2 or not all(w["state"] == "completed" for w in store.inspect(intent)["work"]):
        raise RuntimeError(states)
    print(
        json.dumps(
            {
                "intent": intent,
                "point": store.delta_head(intent),
                "states": states,
                "receipts": [r["point"] for r in rows],
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new evidence directory")
    qualify(parser.parse_args().directory.resolve())
