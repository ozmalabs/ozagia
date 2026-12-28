"""Project assurance uses native verified results. Only a trusted host supplies reviews."""

import time
import json
import os
from pathlib import Path
import stat
from copy import deepcopy

from . import project_delta
from ._delta.intent_assurance import evaluate, subject


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate assurance field")
    return dict(pairs)


def host_provider(root, directory):
    """Read host-owned attestations. The directory is a trusted operator boundary."""
    directory = Path(directory)
    if not directory.is_absolute() or directory.is_relative_to(root):
        raise ValueError("Assurance directory must be external")

    def read(spec, pin):
        if subject(spec) != pin or directory.resolve(strict=True) != directory:
            raise ValueError("Unexpected assurance identity")
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Expected private assurance directory")
            try:
                item = os.open(
                    pin + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                )
            except FileNotFoundError:
                return dict(observations=[], reviews=[], delegation_current=False, capabilities=[])
            with os.fdopen(item, "rb") as stream:
                before = os.fstat(item)
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_uid != os.getuid()
                    or before.st_nlink != 1
                    or before.st_mode & 0o077
                    or before.st_size > 262144
                ):
                    raise ValueError("Unsafe assurance input")
                raw = stream.read(262145)
                after = os.stat(pin + ".json", dir_fd=fd, follow_symlinks=False)
                if (
                    not os.path.samestat(before, after)
                    or before.st_ctime_ns != after.st_ctime_ns
                    or len(raw) != before.st_size
                    or not os.path.samestat(info, directory.stat())
                ):
                    raise ValueError("Changed assurance input")
        finally:
            os.close(fd)
        data = json.loads(raw, object_pairs_hook=_unique)
        if (
            type(data) is not dict
            or set(data) != {"subject", "valid_from_ms", "expires_ms", "facts"}
            or data["subject"] != pin
            or type(data["valid_from_ms"]) is not int
            or type(data["expires_ms"]) is not int
            or not 0 <= data["valid_from_ms"] <= time.time_ns() // 1_000_000 < data["expires_ms"]
        ):
            raise ValueError("Stale or unbound assurance input")
        return data["facts"]

    return read


def validate(config):
    if type(config) is not dict or set(config) != {
        "why",
        "level",
        "requirements",
        "implementer",
        "delegation",
    }:
        raise ValueError("Invalid assurance policy")
    subject(
        dict.fromkeys(
            ("project", "intent", "revision", "work", "objective", "policy", "scope", "candidate"),
            "validation",
        )
        | dict(repair_limit=0, **config)
    )


def contract(runner, key, projection, detail):
    spec = project_delta.definition(runner, detail)
    if key not in runner.tasks or project_delta.fingerprint(spec) != projection["definition"]:
        raise ValueError("Unbound assurance work")
    config = runner.tasks[key]["assurance"]
    validate(config)
    if key not in projection["results"]:
        raise ValueError("Independent native verification is required first")
    request = spec["requests"][key]
    return dict(
        project=projection["scope"],
        intent=runner.intent,
        revision=runner.revision,
        work=key,
        objective=spec["plan"]["title"],
        policy=runner.policy["policy_id"],
        scope=project_delta.fingerprint(request),
        candidate=project_delta.fingerprint(projection["results"][key]),
        repair_limit=runner.policy["max_attempts"] - 1,
        **deepcopy(config),
    )


def inspect(runner, keys, *, provider=None, stamps=None):
    """Reconstruct a bounded assessment. No verdict can create a native success."""
    projection = project_delta.sync(runner)
    detail = runner.store.inspect(runner.intent)
    if not projection["workspace_matches"] or projection["cursor"] != detail["cursor"]:
        raise ValueError("Changed assurance workspace or journal")
    reports = {}
    for key in sorted(set(keys)):
        if "assurance" not in runner.tasks[key]:
            continue
        spec = contract(runner, key, projection, detail)
        pin = subject(spec)
        if stamps is not None:
            from ozagia.harness.assurance_wake import stamp
            stamps[pin] = stamp(Path(runner.policy['assurance_directory']) / (pin + '.json'))
        facts = (
            provider(deepcopy(spec), pin)
            if provider is not None
            else dict(observations=[], reviews=[], delegation_current=False, capabilities=[])
        )
        if type(facts) is not dict or set(facts) != {
            "observations",
            "reviews",
            "delegation_current",
            "capabilities",
        }:
            raise ValueError("Invalid host assurance facts")
        attempts = sum(a["work_id"] == key for a in detail["attempts"])
        reports[key] = (spec, deepcopy(facts), max(0, attempts - 1))
    final = project_delta.sync(runner)
    if not final["workspace_matches"] or any(
        final[k] != projection[k] for k in ("cursor", "definition", "results")
    ):
        raise ValueError("Assurance inputs changed during review")
    if provider is not None:
        for spec, facts, _ in reports.values():
            if project_delta.fingerprint(
                provider(deepcopy(spec), subject(spec))
            ) != project_delta.fingerprint(facts):
                raise ValueError("Assurance facts changed during review")
    paused = runner.is_paused()
    now = time.time_ns() // 1_000_000
    return {
        key: evaluate(spec, now_ms=now, repair_count=count, paused=paused, **facts)
        for key, (spec, facts, count) in reports.items()
    }


def summary(reports):
    """CLI disclosure omits raw evidence, reviewer identities and authority references."""
    return {key: {k: report[k] for k in ('subject', 'status', 'actions', 'next_id', 'dispatch_authorized')}
            for key, report in reports.items()}


class AssuranceHold(ValueError):
    """Only the dependent scope is held."""


def require_parents(runner, key):
    if not any("assurance" in item for item in runner.tasks.values()):
        return
    spec = project_delta.definition(runner, runner.store.inspect(runner.intent))
    parents = spec["plan"]["nodes"][key]["parents"]
    required = [p for p in parents if "assurance" in runner.tasks[p]]
    if not required:
        return
    try:
        reports = inspect(runner, required, provider=runner.assurance_provider,
                          stamps=runner.assurance_stamps)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise AssuranceHold("Assurance input unavailable or invalid") from exc
    held = None
    for parent, report in reports.items():
        if report["status"] == "paused":
            raise AssuranceHold("Assurance paused")
        # Journal a private, idempotent work proposal, never an authorization.
        # Exclude wall time so inspecting the same decision does not create work.
        data = dict(
            work_id=parent,
            subject=report["subject"],
            status=report["status"],
            next_id=report["next_id"],
            actions=report["actions"],
            review={k: report['review'][k] for k in ('status', 'reasons')},
            policy=runner.policy["policy_id"],
            evidence=sorted(
                k for k, n in report["nodes"].items() if n["kind"] in ("observation", "review")
            ),
            approval=None,
            dispatch_authorized=False,
        )
        previous = [item for item in runner.events("assurance") if item.get("work_id") == parent]
        if not previous or previous[-1] != data:
            runner.store.append_event(
                runner.intent,
                "project.runner.assurance",
                data,
                expected_revision_hash=runner.revision,
                idempotency_key="assurance:" + project_delta.fingerprint([len(previous), data]),
            )
        if report["status"] != "evidence_satisfied":
            action = next((a for a in report["actions"] if a["id"] == report["next_id"]), None)
            reason = action["action"] if action else report["status"]
            held = AssuranceHold(f"Assurance follow-up for {parent}: {reason}")
    if held is not None:
        raise held


def publication_readiness(candidate, *, worker, reviewers, approvers, review, approval):
    """Report publication readiness from independently authenticated decisions.

    The caller must independently authenticate ``review`` and ``approval``
    and establish their freshness before calling this function. This
    function performs no authentication, freshness check beyond exact
    binding to ``candidate``, execution, recording, or push, and grants
    no authority; it only reports whether a review and an approval are
    still required, whether the supplied decisions are held, or whether
    both decisions are valid for this exact candidate.
    """
    def _is_identity(value):
        return type(value) is str and bool(value) and value.strip() == value and value.isprintable()

    def _is_hex(value, length):
        return (
            type(value) is str
            and len(value) == length
            and all(char in "0123456789abcdef" for char in value)
        )

    def _is_trusted(value):
        return type(value) in (set, frozenset) and all(
            _is_identity(item) for item in value
        )

    def _is_valid_candidate(value):
        return (
            type(value) is dict
            and set(value) == {"repository", "base", "tree", "generation", "report"}
            and _is_identity(value["repository"])
            and _is_hex(value["base"], 40)
            and _is_hex(value["tree"], 40)
            and _is_hex(value["generation"], 64)
            and _is_hex(value["report"], 64)
        )

    def _is_valid_decision(decision, trusted):
        return (
            type(decision) is dict
            and set(decision) == {"actor", "candidate", "accepted"}
            and _is_identity(decision["actor"])
            and decision["accepted"] is True
            and _is_valid_candidate(decision["candidate"])
            and decision["candidate"] == candidate
            and decision["actor"] in trusted
        )

    if (
        not _is_valid_candidate(candidate)
        or not _is_identity(worker)
        or not _is_trusted(reviewers)
        or not _is_trusted(approvers)
    ):
        return "held"
    if review is None:
        return "review_required" if approval is None else "held"
    if not _is_valid_decision(review, reviewers) or review["actor"] == worker:
        return "held"
    if approval is None:
        return "approval_required"
    if (
        not _is_valid_decision(approval, approvers)
        or approval["actor"] == worker
        or approval["actor"] == review["actor"]
    ):
        return "held"
    return "ready"
