"""Durable ``ozagia outcomes`` views and host-authorized effects.

    ozagia outcomes show INTENT [--events-limit N]
    ozagia outcomes list [--limit N]
    ozagia outcomes events INTENT [--after SEQ] [--limit N]
    ozagia outcomes effect --intent ID --attempt ID --target PATH \
        --expected-base SHA256 --new-text-file FILE
    ozagia outcomes validate --intent ID --effect-key KEY
    ozagia outcomes validate --intent ID --effect-key KEY \
        --test-argv-json '["python", "-m", "pytest", "-q"]'

Every command takes ``--root R``, ``--state-dir DIR`` and ``--json``. Read
commands only inspect the durable journal. The explicit ``effect`` command
uses the configured host capability endpoint; only that host may perform the
authorized write.

Standalone use::

    python -m ozagia.outcomes_cli show INTENT --root R --state-dir DIR --json

The CLI command is registered in ``ozagia.cli``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from ozagia.config import repo_root
from ozagia.core.outcomes.errors import (
    OutcomeError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import (
    DEFAULT_ACTIVE,
    DEFAULT_EVENTS,
    DEFAULT_FOLLOW,
    OutcomeStore,
)
from ozagia.core.outcomes.effects import EffectRequest, recorded_effect_result
from ozagia.integrations.outcomes.dev_manager import (
    HOST_EFFECT_MAX_BYTES,
    AdapterConfigurationError,
    BindingError,
    HostEffectCapability,
)
from ozagia.integrations.outcomes.host_client import compose_host_backed_adapter
from ozagia.core.outcomes.view import (
    KIND_LIST,
    VIEW_SCHEMA,
    list_view,
    view,
)
from ozagia.core.outcomes.validation import validate_effect

PROG = "ozagia outcomes"


def _common(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--root", default=None, help="repository root")
    parser.add_argument("--state-dir", default=None,
                        help="explicit outcome state directory")
    parser.add_argument("--json", action="store_true",
                        help="print versioned JSON")
    return parser


def _add_commands(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    show = _common(sub.add_parser(
        "show", help="show one intent as ozagia.outcomes.view.v1"))
    show.add_argument("intent", help="intent id")
    show.add_argument("--events-limit", type=int, default=DEFAULT_EVENTS,
                      help=f"recent event rows (default {DEFAULT_EVENTS})")
    listing = _common(sub.add_parser(
        "list", help="list bounded intent rows"))
    listing.add_argument("--limit", type=int, default=DEFAULT_ACTIVE,
                         help=f"maximum rows (default {DEFAULT_ACTIVE})")
    events = _common(sub.add_parser(
        "events", help="read the journal event cursor for one intent"))
    events.add_argument("intent", help="intent id")
    events.add_argument("--after", type=int, default=0,
                        help="exclusive sequence cursor (default 0)")
    events.add_argument("--limit", type=int, default=DEFAULT_FOLLOW,
                        help=f"maximum records (default {DEFAULT_FOLLOW})")
    effect = _common(sub.add_parser(
        "effect", help="apply one exact edit through a host-issued capability"))
    effect.add_argument("--intent", required=True, help="bound outcome intent ID")
    effect.add_argument("--attempt", required=True, help="bound attempt ID")
    effect.add_argument("--target", required=True, help="workspace-relative target")
    effect.add_argument("--expected-base", required=True, help="expected target SHA-256")
    effect.add_argument("--new-text-file", required=True,
                        help="file containing exact replacement text")
    validation = _common(sub.add_parser(
        "validate", help="validate an applied Python effect"))
    validation.add_argument("--intent", required=True,
                            help="bound outcome intent ID")
    validation.add_argument("--effect-key", required=True,
                            help="effect key from the canonical journal receipt")
    validation.add_argument("--timeout", type=float, default=30.0,
                            help="per-check validation timeout in seconds (max 600)")
    validation.add_argument(
        "--test-argv-json", default=None,
        help=("optional JSON array of argv tokens for one acceptance test; "
              "executed without a shell in the repository root, with bounded "
              "time/output, and recorded in the validation evidence. The "
              "command runs with this user's privileges and is not sandboxed; "
              "the effect target hash is checked after it runs, but other "
              "workspace changes are not covered by that hash check."))
    validation.add_argument("--idempotency-key", default=None,
                            help="stable key for retrying the same validation run")
    validation.add_argument(
        "--observed-at", type=int, default=None,
        help="observation time in epoch milliseconds; pair with --idempotency-key")


def add_parser(sub: Any) -> None:
    """Register ``ozagia outcomes`` on a top-level subparser collection."""
    parser = sub.add_parser(
        "outcomes",
        help="inspect, validate or submit a host-authorized outcome",
        description=("Inspect the durable outcome journal, validate an applied "
                     "Python effect or submit one host-authorized edit."))
    _add_commands(parser)


def _root(value: str | None) -> Path:
    return (Path(value).expanduser().resolve()
            if value else repo_root())


def _events(store: OutcomeStore, intent_id: str, after: int,
            limit: int) -> dict[str, Any]:
    page = store.follow(after, intent_id=intent_id, limit=limit)
    result = {
        "schema": VIEW_SCHEMA,
        "kind": "events",
        "intent_id": intent_id,
        "after_seq": after,
    }
    result.update(page)
    return result


def _text_show(payload: dict[str, Any]) -> list[str]:
    intent = payload.get("intent") or {}
    lines = [
        f"{intent.get('intent_id')} [{payload.get('status')}] "
        f"revision {intent.get('revision')}: "
        f"{intent.get('requested_outcome')}",
    ]
    principal = intent.get("principal")
    if principal:
        lines.append(f"  principal: {principal}")
    criteria = payload.get("criteria") or []
    if criteria:
        lines.append("  criteria:")
        for row in criteria:
            lines.append(f"    [{row.get('status')}] {row.get('criterion')}")
    outcome = payload.get("outcome")
    if outcome:
        detail = outcome.get("summary") or outcome.get("detail") or ""
        lines.append(
            f"  outcome: {outcome.get('status')} ({outcome.get('record_id')})"
            + (f" - {detail}" if detail else ""))
    else:
        lines.append("  outcome: none")
    evidence = payload.get("evidence") or {}
    verified = evidence.get("verified") or []
    pending = evidence.get("pending") or []
    lines.append(
        f"  evidence: {len(verified)} verified, {len(pending)} pending")
    work = payload.get("current_work")
    if work:
        lines.append(
            f"  work: {work.get('work_id')} [{work.get('state')}] "
            f"{work.get('title')}"
            + ("" if work.get("revision_current") else " (stale revision)"))
    attempt = payload.get("current_attempt")
    if attempt:
        lines.append(
            f"  attempt: {attempt.get('attempt_id')} "
            f"[{attempt.get('state')}/{attempt.get('outcome') or '-'}]")
    pending_decision = payload.get("pending_decision")
    if pending_decision:
        lines.append(
            f"  pending decision: {pending_decision.get('gate_id')} "
            f"(required={pending_decision.get('required')})")
    blocker = payload.get("blocker")
    if blocker:
        lines.append(f"  blocker: {blocker.get('kind')}: "
                     f"{blocker.get('summary')}")
    operations = [
        item.get("id")
        for item in payload.get("operations") or []
        if item.get("enabled")
    ]
    lines.append("  operations: " + (", ".join(operations) or "-"))
    other = payload.get("other") or []
    if other:
        lines.append(f"  unrecognised records: {len(other)} (preserved)")
    lines.append(
        f"  last sequence: {payload.get('last_updated_seq')} "
        f"(cursor {payload.get('cursor')})")
    return lines


def _text_list(payload: dict[str, Any]) -> list[str]:
    rows = payload.get("intents") or []
    lines = [
        f"{payload.get('count')} intent(s), total {payload.get('total')}, "
        f"cursor {payload.get('cursor')}",
    ]
    for row in rows:
        work = row.get("current_work")
        work_text = (
            f" work={work.get('work_id')}[{work.get('state')}]"
            if work else " work=-")
        pending = row.get("pending_decision")
        decision_text = (
            f" decision={pending.get('gate_id')}" if pending else "")
        blocker = row.get("blocker")
        blocker_text = (
            f" blocker={blocker.get('kind')}" if blocker else "")
        outcome = row.get("outcome")
        outcome_text = (
            f" outcome={outcome.get('status')}" if outcome else "")
        lines.append(
            f"{row.get('intent_id')} [{row.get('state')}] "
            f"rev {row.get('revision')} seq {row.get('last_seq')}"
            f"{work_text}{decision_text}{blocker_text}{outcome_text}")
    if payload.get("truncated"):
        lines.append("  more rows omitted by --limit")
    return lines


def _text_events(payload: dict[str, Any]) -> list[str]:
    records = payload.get("records") or []
    lines = [
        f"{payload.get('intent_id')} events after "
        f"{payload.get('after_seq')}: {len(records)} record(s), "
        f"cursor {payload.get('cursor')}",
    ]
    for record in records:
        body = record.get("payload") or {}
        summary = (body.get("kind") or body.get("state")
                   or body.get("status") or body.get("outcome") or "")
        lines.append(
            f"  {record.get('seq'):>6} {record.get('event')} "
            f"{record.get('record_id')}"
            + (f" {summary}" if summary else ""))
    if payload.get("more"):
        lines.append(f"  more after {payload.get('cursor')}")
    if payload.get("tail_truncated"):
        lines.append("  journal has a torn tail; recover before writing")
    return lines


def render_text(payload: dict[str, Any]) -> str:
    """Render a view, list or event page as compact text."""
    kind = payload.get("kind")
    if kind == KIND_LIST:
        return "\n".join(_text_list(payload))
    if kind == "events":
        return "\n".join(_text_events(payload))
    return "\n".join(_text_show(payload))


def run(args: argparse.Namespace) -> int:
    """Execute one parsed command; returns a process exit code."""
    root = _root(args.root)
    try:
        store = OutcomeStore(root, state_dir=args.state_dir)
        if args.action == "show":
            payload = view(args.intent, store,
                           events_limit=args.events_limit)
        elif args.action == "list":
            payload = list_view(store, limit=args.limit)
        elif args.action == "events":
            payload = _events(store, args.intent, args.after, args.limit)
        elif args.action == "effect":
            payload = _apply_host_effect(store, args)
        elif args.action == "validate":
            payload = _validate_recorded_effect(store, args)
        else:  # pragma: no cover - argparse enforces the choices
            print(f"{PROG}: unknown action {args.action!r}", file=sys.stderr)
            return 2
    except OutcomeError as exc:
        print(f"{PROG}: {exc.code}: {exc}", file=sys.stderr)
        return 2
    except (AdapterConfigurationError, BindingError) as exc:
        print(f"{PROG}: host_effect_refused: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_text(payload))
    return 0


def _apply_host_effect(store: OutcomeStore, args: argparse.Namespace) -> dict[str, Any]:
    """Apply the CLI's explicit one-file operation through the host client."""
    raw_capability = os.environ.get("OZAGIA_OUTCOMES_HOST_GRANT")
    if not raw_capability or len(raw_capability) > 2048:
        raise BindingError("OZAGIA_OUTCOMES_HOST_GRANT is required")
    try:
        capability_value = json.loads(raw_capability)
    except (TypeError, ValueError):
        raise BindingError("host effect capability is invalid") from None
    capability = HostEffectCapability.from_host_response(capability_value)
    try:
        with Path(args.new_text_file).expanduser().open("rb") as handle:
            encoded_text = handle.read(HOST_EFFECT_MAX_BYTES + 1)
        if len(encoded_text) > HOST_EFFECT_MAX_BYTES:
            raise BindingError("new text file exceeds the 1 MiB limit")
        new_text = encoded_text.decode("utf-8")
    except (OSError, UnicodeError):
        raise BindingError("new text file is unavailable or invalid UTF-8") from None
    request = EffectRequest(
        intent_id=args.intent, attempt_id=args.attempt, target=args.target,
        expected_base=args.expected_base, new_text=new_text,
        grant_epoch=capability.grant_epoch)
    adapter = compose_host_backed_adapter(store)
    return adapter.apply(request, capability=capability)


def _validate_recorded_effect(store: OutcomeStore,
                              args: argparse.Namespace) -> dict[str, Any]:
    """Validate only the exact applied effect named by the journal key."""
    if args.idempotency_key and args.observed_at is None:
        raise OutcomeValidationError(
            "--observed-at is required with --idempotency-key")
    effect = recorded_effect_result(store, args.intent, args.effect_key)
    if effect is None:
        raise OutcomeNotFoundError("applied effect receipt was not found")
    if not effect.applied:
        raise OutcomeTransitionError(
            "validation requires an applied or reconciled-applied effect")
    current_intent = store.materialize().intent(args.intent)
    if effect.revision_hash != current_intent.current_revision.revision_hash:
        raise OutcomeStaleError(
            "the effect receipt belongs to an older intent revision")
    test_argv = None
    if args.test_argv_json is not None:
        try:
            parsed_argv = json.loads(args.test_argv_json)
        except (TypeError, ValueError):
            raise OutcomeValidationError(
                "--test-argv-json must be a JSON array of strings") from None
        if (not isinstance(parsed_argv, list)
                or any(not isinstance(part, str) for part in parsed_argv)):
            raise OutcomeValidationError(
                "--test-argv-json must be a JSON array of strings")
        test_argv = parsed_argv
    result = validate_effect(
        store, effect, timeout_s=args.timeout,
        idempotency_key=args.idempotency_key,
        observed_at=args.observed_at,
        require_current_revision=True,
        test_argv=test_argv)
    return {
        "schema": "ozagia.outcomes.validation_result.v1",
        **result.to_dict(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=("Inspect durable outcomes, validate an applied Python "
                     "effect or submit one explicit host-authorized effect."))
    _add_commands(parser)
    return run(parser.parse_args(argv))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
