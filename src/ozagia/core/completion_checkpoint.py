"""Bounded completion batches using independently re-read durable work records."""

import json
import re

from ozagia.core.bootstrap_review import read_record
from ozagia.core.round_loop import save
from ozagia.core.work_generation import StartHistory
from ozagia.core.renewal_checks import renewal_attention
from ozagia.core.candidate_history import candidate_attention


def guarded(state, stage, check):
    """Keep the watcher available for operator recovery after evidence errors."""
    if stage not in ("startup", "checkpoint", "drain"):
        raise ValueError("unknown checkpoint stage")
    try:
        return check()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError) as error:
        try:
            with (state / "PAUSE").open("x") as marker:
                marker.write(
                    f"Completion guard refused {stage}: {type(error).__name__}; inspect events.log before resuming.\n"
                )
        except FileExistsError:
            pass
        import traceback

        traceback.print_exc()
        return None


def escalations(state, snapshot):
    """Summarize held work without suppressing unrelated deadlines or retrying it."""
    renewals = {**renewal_attention(state,snapshot), **candidate_attention(state,snapshot)}
    path = state / "worklist.json"
    if not path.exists():
        return renewals
    report = json.loads(path.read_bytes())
    if report["snapshot"] != snapshot:
        return renewals
    held = {
        key: job["status"]
        for key, job in report["jobs"].items()
        if job["status"] in ("blocked", "interrupted")
    }
    if report.get("attention"):
        held["allocation"] = "stalled"
    return {**held,**renewals}


class CompletionGuard:
    """Only a successful completion event consumes a round; waiting consumes none."""

    def __init__(self, state, snapshot, runtime):
        self.state = state
        self.snapshot = snapshot
        self.runtime = runtime
        self.before = observed(state, snapshot)
        self.count = 0
        self.batches = 0

    def drained(self):
        """Recheck the final partial batch, including a no-work restart."""
        return observed(self.state, self.snapshot)

    def completed(self, snapshot):
        if snapshot != self.snapshot:
            raise ValueError("changed portfolio during batch")
        self.count += 1
        if self.count < 128:
            return False
        if self.batches >= 31:
            raise ValueError("completion batch budget exhausted")
        self.before = checkpoint(self.state, self.snapshot, self.before, self.runtime)
        self.count = 0
        self.batches += 1
        return True


def observed(state, snapshot):
    if not re.fullmatch("[0-9a-f]{64}", snapshot):
        raise ValueError("invalid snapshot")
    if (state / ("starts-" + snapshot + ".initialized")).exists():
        StartHistory(state, snapshot).audit(state / ("generated-" + snapshot))
    path = state / "worklist.json"
    if not path.exists():
        return {}
    report = json.loads(path.read_bytes())
    if report["snapshot"] != snapshot:
        return {}
    if report["approval"] is not None or report["dispatch_authorized"] is not False:
        raise ValueError("unexpected authority")
    folder = state / ("generated-" + snapshot)
    results = {}
    dependencies = {}
    for key, job in report["jobs"].items():
        if job["status"] != "observed":
            continue
        record = read_record(folder, key, snapshot)
        if any(record["scope"][k] != job[k] for k in ("kind", "project")):
            raise ValueError("changed observation identity")
        results[key] = record["digest"]
        dependencies[key] = record["scope"]["parents"]
    for key, parents in dependencies.items():
        if not isinstance(parents, dict) or any(
            parent not in results or results[parent] != expected
            for parent, expected in parents.items()
        ):
            raise ValueError("missing or changed parent for " + key)
    return results


def checkpoint(state, snapshot, before, runtime):
    """Permit one further batch only after a strict, bounded increase in observations."""
    current = observed(state, snapshot)
    if not before.items() < current.items() or len(current) > 4096:
        raise ValueError("missing or excessive durable progress")
    if not re.fullmatch("[0-9a-f]{40}", runtime):
        raise ValueError("invalid runtime pin")
    path = state / ("completion-" + snapshot + "-" + runtime + ".json")
    if path.exists():
        previous = json.loads(path.read_bytes())
        if (
            previous["snapshot"] != snapshot
            or previous["runtime"] != runtime
            or not previous["observed"].items() < current.items()
            or previous["dispatch_authorized"] is not False
            or previous["approval"] is not None
        ):
            raise ValueError("repeated or changed checkpoint")
    save(
        path,
        dict(
            snapshot=snapshot,
            runtime=runtime,
            observed=current,
            approval=None,
            dispatch_authorized=False,
        ),
    )
    return current
