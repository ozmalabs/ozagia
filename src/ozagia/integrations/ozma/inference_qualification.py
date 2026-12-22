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
            "attempts": sum(
                len({(outcome or {}).get("attempt", row["request"]) for row, outcome in attempts})
                for _, attempts in trajectories
            ),
            "invocations": sum(len(attempts) for _, attempts in trajectories),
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


def _load_run(usage, journal, *, principal, mesh=None):
    """Join trusted project-runner exports or a read-only mesh ledger.

    The caller authenticates both files. Journal integrity alone is not proof of
    origin. Use an isolated run and one principal. Supplying mesh selects an
    existing SQLite database instead of an exported JSON array.
    """
    from ozagia.core.outcomes.store import _scan_journal
    from ozagia.integrations.ozma._delta.inference_routing import _unique

    scan = _scan_journal(Path(journal))
    if scan.state != "current" or not principal:
        raise ValueError("Expected a complete journal and principal")
    if mesh is None:
        rows = json.loads(Path(usage).read_bytes(), object_pairs_hook=_unique)
    else:
        import sqlite3
        from contextlib import closing

        uri = Path(usage).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            rows = [
                dict(
                    principal=principal,
                    request=req,
                    reserved=reserved,
                    actual=actual,
                    decision=json.loads(body, object_pairs_hook=_unique),
                    receipt=json.loads(receipt, object_pairs_hook=_unique) if receipt else None,
                )
                for req, reserved, actual, receipt, body in db.execute(
                    "SELECT request,reserved,actual,receipt,body FROM inference_orders WHERE mesh=? AND principal=?",
                    (mesh, principal),
                )
            ]
    if not isinstance(rows, list) or not rows or any(row["principal"] != principal for row in rows):
        raise ValueError("Expected a single-principal usage export")
    evidence, outcomes, starts = {}, {}, {}
    finished = set()
    for record in scan.records:
        p = record.payload
        if record.event == "attempt.started":
            if p["attempt_id"] in starts:
                raise ValueError("Duplicate attempt start")
            starts[p["attempt_id"]] = record
        if (
            record.event == "evidence.recorded"
            and p["method"] in ("parked-verification", "independent-test-exit")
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
        if len(matches) != 1 or request in finished:
            raise ValueError("Ambiguous attempt evidence")
        finished.add(request)
        item = matches[0]
        detail = json.loads(item.payload["detail"], object_pairs_hook=_unique)
        passed = p["outcome"] == "succeeded"
        if item.payload["method"] == "independent-test-exit":
            if (
                detail.get("attempt_id") != request
                or detail.get("work_id") != p["work_id"]
                or detail.get("passed") is not passed
            ):
                raise ValueError("Independent test evidence does not match attempt")
        elif detail.get("status") != ("passed" if passed else "failed"):
            raise ValueError("Verification evidence does not match attempt")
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
            or type(detail["exit_code"]) is not int
            or (detail["exit_code"] == 0) != passed
        ):
            raise ValueError("Verification evidence does not match attempt")
        telemetry = detail.get("worker_telemetry")
        if telemetry is not None and not isinstance(telemetry, dict):
            raise ValueError("Invalid worker telemetry")
        if telemetry and telemetry.get("mesh_requests_invalid"):
            raise ValueError("Invalid worker request IDs")
        ids = (telemetry or {}).get("mesh_requests", [request])
        if telemetry and "mesh_requests" in telemetry:
            from ozagia.harness.project_runner import mesh_requests

            if mesh_requests(ids) is None:
                raise ValueError("Invalid worker request IDs")
            if not ids:
                ids = [request]
        for ident in ids:
            if ident in outcomes:
                raise ValueError("Duplicate worker request")
            outcomes[ident] = dict(
                policy=detail["policy"],
                attempt=request,
                work=p["work_id"],
                trajectory=f"{record.intent_id}:{p['revision_hash']}:{p['work_id']}",
                sequence=len(outcomes),
                verified=passed,
                evidence=item.record_id,
            )
    return rows, outcomes


def replay(usage, journal, *, principal, min_samples=10, mesh=None, timing=False):
    """Qualify a single trusted run, optionally including invocation timing errors."""
    rows, outcomes = _load_run(usage, journal, principal=principal, mesh=mesh)
    report = qualify(rows, outcomes, min_samples=min_samples)
    if timing:
        from .inference_timing import timing_report

        report["timing"] = timing_report(rows, min_samples=min_samples)
    return report


def compare_runs(manifest):
    """Pair explicitly matched tasks from operator-authenticated, isolated runs.

    Input paths are relative to the trusted manifest. Each run must pin one
    runner policy and map every verified work ID to an operator-defined case.
    """
    from .inference_comparison import compare
    from ._delta.inference_routing import _unique

    path = Path(manifest).resolve(strict=True)
    spec = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    samples = []
    if (
        not isinstance(spec, dict)
        or set(spec) - {"baseline", "runs", "min_pairs"}
        or not isinstance(spec.get("runs"), list)
    ):
        raise ValueError("Invalid comparison manifest")
    for run in spec["runs"]:
        if not isinstance(run, dict) or set(run) - {
            "usage",
            "journal",
            "principal",
            "mesh",
            "policy",
            "cases",
        }:
            raise ValueError("Invalid comparison run")
        rows, outcomes = _load_run(
            path.parent / run["usage"],
            path.parent / run["journal"],
            principal=run["principal"],
            mesh=run.get("mesh"),
        )
        summary = qualify(rows, outcomes)
        if set(summary["policies"]) != {run["policy"]} or set(run["cases"]) != {
            o["work"] for o in outcomes.values()
        }:
            raise ValueError("Expected one pinned policy and complete case mapping")
        grouped = defaultdict(dict)
        for ident, outcome in outcomes.items():
            grouped[outcome["work"]][ident] = outcome
        by_id = {r["request"]: r for r in rows}
        for work, group in grouped.items():
            if len({o["trajectory"] for o in group.values()}) != 1:
                raise ValueError("Case spans multiple revisions")
            totals = qualify([by_id[k] for k in group if k in by_id], group)["policies"][
                run["policy"]
            ]
            samples.append(
                dict(
                    policy=run["policy"],
                    case=run["cases"][work],
                    verified=bool(totals["verified_final"]) if totals["complete"] else None,
                    **{
                        key: totals[key]
                        for key in (
                            "input_tokens",
                            "output_tokens",
                            "elapsed_ms",
                            "actual_micro_usd",
                        )
                    },
                )
            )
    policies = {s["policy"] for s in samples}
    if spec.get("baseline") not in policies or len(policies) < 2:
        raise ValueError("Expected a baseline and at least one candidate policy")
    return compare(samples, baseline=spec["baseline"], min_pairs=spec.get("min_pairs", 10))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Summarize a trusted project-runner journal and mesh usage."
    )
    parser.add_argument("usage", nargs="?")
    parser.add_argument("journal", nargs="?")
    parser.add_argument("--principal")
    parser.add_argument(
        "--timing",
        action="store_true",
        help="Compare recorded latency forecasts with settled durations",
    )
    parser.add_argument(
        "--compare", metavar="MANIFEST", help="Compare explicitly paired case exports"
    )
    parser.add_argument(
        "--mesh", help="Read this mesh from an existing SQLite ledger instead of a JSON export"
    )
    args = parser.parse_args()
    if args.compare:
        if any((args.usage, args.journal, args.principal, args.mesh, args.timing)):
            parser.error("Use --compare alone")
        result = compare_runs(args.compare)
    else:
        if not all((args.usage, args.journal, args.principal)):
            parser.error("Supply usage, journal and --principal")
        result = replay(
            args.usage, args.journal, principal=args.principal, mesh=args.mesh, timing=args.timing
        )
    print(json.dumps(result, indent=2))
