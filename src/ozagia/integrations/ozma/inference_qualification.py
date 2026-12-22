"""Offline, evidence-based summaries of inference policy trajectories.

``qualify`` consumes ``Mesh.usage()`` rows and independently verified outcomes.
It reports support only; it never promotes, recommends, or changes a policy.
Sensitive row fields (including prompts, principals, accounts and evidence text)
are deliberately not copied into the result.
"""

from collections import defaultdict
from collections.abc import Mapping
import json
import re
from pathlib import Path


def qualify(rows, outcomes, *, min_samples=10):
    """Summarize complete trajectories per policy using trusted outcomes.

    Outcomes are keyed by request id and contain ``verified`` (bool), a nonempty
    ``evidence`` string, and string ``trajectory`` and ``policy`` identifiers.
    Trajectory identifiers group every attempt for one task; policy is the
    independently asserted policy under evaluation. Rows without an outcome or
    without a final receipt are retained as incomplete/unknown, never counted as
    verified successes. Multi-attempt tasks require a unique integer sequence
    per outcome; usage export order is not chronological. Supply a single
    principal's orders. Only trusted policy labels appear in the result.
    """
    if type(min_samples) is not int or min_samples < 1:
        raise ValueError("min_samples must be a positive integer")

    outcomes = dict(outcomes)
    groups = defaultdict(list)
    seen = set()
    principals = set()
    rows = list(rows)
    missing = set(outcomes) - {r.get("request") for r in rows if isinstance(r, Mapping)}
    for row in [*rows, *({"request": key} for key in missing)]:
        if not isinstance(row, Mapping):
            raise ValueError("usage rows must be mappings")
        request = row.get("request")
        if not isinstance(request, str) or not request or request in seen:
            raise ValueError("Expected unique request IDs")
        if request not in missing:
            principals.add(row.get("principal"))
            if len(principals) > 1:
                raise ValueError("Scope usage to one principal")
        outcome = outcomes.get(request)
        if outcome is None:
            policy, trajectory = "unknown", request
        else:
            if not isinstance(outcome, Mapping):
                raise ValueError("outcomes must be mappings")
            if (
                type(outcome.get("verified")) is not bool
                or not isinstance(outcome.get("evidence"), str)
                or not outcome["evidence"].strip()
                or not isinstance(outcome.get("trajectory"), str)
                or not outcome["trajectory"]
                or not isinstance(outcome.get("policy"), str)
                or not outcome["policy"]
                or outcome["policy"] == "unknown"
            ):
                raise ValueError("invalid trusted outcome")
            policy, trajectory = outcome["policy"], outcome["trajectory"]
        key = (policy, trajectory)
        groups[key].append((row, outcome))
        seen.add(request)

    result = {}
    by_policy = defaultdict(list)
    for (policy, trajectory), attempts in groups.items():
        by_policy[policy].append((trajectory, attempts))
    for policy, trajectories in by_policy.items():
        complete = verified = blocked = unknown = 0
        input_tokens = output_tokens = actual = reserved = elapsed = 0
        for _, attempts in trajectories:
            if len(attempts) > 1:
                seq = [outcome.get("sequence") for _, outcome in attempts]
                if any(type(v) is not int or v < 0 for v in seq) or len(set(seq)) != len(seq):
                    raise ValueError("Expected distinct trajectory sequence numbers")
                attempts.sort(key=lambda pair: pair[1]["sequence"])
            is_complete = True
            for row, outcome in attempts:
                receipt = row.get("receipt")
                held = row.get("reserved", 0)
                if type(held) is not int or held < 0:
                    raise ValueError("Invalid reservation")
                reserved += held
                if receipt is None or row.get("actual") is None:
                    is_complete = False
                    continue
                if (
                    not isinstance(receipt, Mapping)
                    or receipt.get("id", row["request"]) != row["request"]
                ):
                    raise ValueError("Invalid receipt")
                values = [receipt.get(k) for k in ("elapsed_ms", "input", "output")] + [
                    row["actual"]
                ]
                if any(type(v) is not int or v < 0 for v in values):
                    raise ValueError("Invalid usage totals")
                elapsed += values[0]
                input_tokens += values[1]
                output_tokens += values[2]
                actual += values[3]
                if outcome is None:
                    is_complete = False
            is_blocked = any(
                isinstance(row.get("decision"), Mapping)
                and row["decision"].get("status") == "blocked"
                for row, _ in attempts
            )
            blocked += int(is_blocked)
            if is_complete and not is_blocked:
                complete += 1
                verified += int(attempts[-1][1]["verified"])
            else:
                unknown += 1
        supported = (
            complete >= min_samples and not unknown and not missing and not (seen - outcomes.keys())
        )
        result[policy] = {
            "trajectories": len(trajectories),
            "complete": complete,
            "verified_final": verified,
            "blocked": blocked,
            "unknown": unknown,
            "attempts": sum(map(len, (a for _, a in trajectories))),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "actual_micro_usd": actual,
            "reserved_micro_usd": reserved,
            "elapsed_ms": elapsed,
            "sufficient_support": supported,
            "promotion": "not evaluated",
        }
    return {
        "policies": result,
        "incomplete_evidence": len(missing) + len(seen - outcomes.keys()),
        "min_samples": min_samples,
        "promotion": "none",
    }


def replay(usage, journal, *, principal, min_samples=10):
    """Join trusted split-runner exports where request IDs are attempt IDs.

    The caller authenticates both files. Journal integrity alone is not proof of
    origin. Use an isolated run and one principal; no live database is opened.
    """
    from ozagia.core.outcomes.store import _scan_journal
    from ozagia.integrations.ozma._delta.inference_routing import _unique

    scan = _scan_journal(Path(journal))
    if scan.state != "current" or not principal:
        raise ValueError("Expected a complete journal and principal")
    rows = json.loads(Path(usage).read_bytes(), object_pairs_hook=_unique)
    if not isinstance(rows, list) or not rows or any(row["principal"] != principal for row in rows):
        raise ValueError("Expected a single-principal usage export")
    evidence, outcomes, starts = {}, {}, {}
    for record in scan.records:
        p = record.payload
        if record.event == "attempt.started":
            starts[p["attempt_id"]] = record
        if (
            record.event == "evidence.recorded"
            and p["method"] == "parked-verification"
            and p["source"] == "local-project-runner"
        ):
            evidence[record.record_id] = record
        if record.event != "attempt.finished":
            continue
        # Milestones cite several workers' evidence without running inference.
        matches = [
            evidence[ref]
            for ref in p["evidence_refs"]
            if ref in evidence and p["attempt_id"] in evidence[ref].payload["refs"]
        ]
        if not matches:
            continue
        request = p["attempt_id"]
        if len(matches) != 1 or request in outcomes:
            raise ValueError("Ambiguous attempt evidence")
        item = matches[0]
        detail = json.loads(item.payload["detail"], object_pairs_hook=_unique)
        passed = p["outcome"] == "succeeded"
        start = starts.get(request)
        if (
            not start
            or start.intent_id != record.intent_id
            or start.payload["work_id"] != p["work_id"]
            or start.payload["revision_hash"] != p["revision_hash"]
            or start.seq >= item.seq
            or not re.fullmatch("[0-9a-f]{64}", detail["policy"])
            or detail["policy"] != start.payload["assignment_ref"]
            or item.intent_id != record.intent_id
            or item.payload["revision_hash"] != p["revision_hash"]
            or list(item.payload["refs"]) != [request, p["work_id"]]
            or p["outcome"] not in ("succeeded", "failed")
            or detail["status"] != ("passed" if passed else "failed")
            or type(detail["exit_code"]) is not int
            or (detail["exit_code"] == 0) != passed
        ):
            raise ValueError("Verification evidence does not match attempt")
        outcomes[request] = dict(
            policy=detail["policy"],
            trajectory=f"{record.intent_id}:{p['revision_hash']}:{p['work_id']}",
            sequence=record.seq,
            verified=passed,
            evidence=item.record_id,
        )
    return qualify(rows, outcomes, min_samples=min_samples)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Summarize a trusted isolated split-runner export."
    )
    parser.add_argument("usage")
    parser.add_argument("journal")
    parser.add_argument("--principal", required=True)
    args = parser.parse_args()
    print(json.dumps(replay(args.usage, args.journal, principal=args.principal), indent=2))
