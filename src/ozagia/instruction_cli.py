"""`ozagia instruction`: a goal's instruction map (`ozagia.core.instruction_store`).

    ozagia instruction show --goal ID [--json]
    ozagia instruction set --goal ID --file MAP.json [--proposal] [--revision-hash H] [--idempotency-key K]
    ozagia instruction confirm --goal ID --digest D [--revision-hash H] [--idempotency-key K]
    ozagia instruction render [--goal ID] [--file MAP.json] [--json]
    ozagia instruction validate --file MAP.json [--proposal] [--json]
    ozagia instruction check (--file MAP.json | --goal ID) [--json]

``set`` records a map at the goal's current revision. Without ``--proposal`` the map is confirmed
at once and takes effect for runs and gate decisions. With ``--proposal`` it waits for
``confirm``, which takes the digest that ``show`` printed. ``--revision-hash`` pins the revision
the command applies to; by default it is the goal's current revision.

``validate`` needs no goal. ``render`` without ``--file`` renders the goal's confirmed map, the
text a run receives.

``show`` also reports a map carried forward from an earlier revision. It is a proposal that a
``confirm`` with its digest records and confirms in one step.

``check`` runs the dispatch checks (see ``ozagia.core.instruction_map.dispatch_check``) on a map file,
or on the map a goal is waiting to confirm, or on its confirmed map when none is waiting. Blocking
findings exit 1. Warnings are printed and exit 0.

Exit codes: 0 done (or only warnings), 1 the map is invalid or has blocking findings, 2 the request
was refused or could not be read.
Every command takes ``--root R`` (the owner repository) and ``--state-dir DIR``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from getpass import getuser
from pathlib import Path
from typing import Any

from ozagia.config import repo_root
from ozagia.core import instruction_map as imap
from ozagia.core import instruction_store as istore
from ozagia.core.outcomes.errors import OutcomeError, OutcomeNotFoundError
from ozagia.core.outcomes.store import OutcomeStore

MAX_FILE_BYTES = imap.MAX_MAP_BYTES


def add_parser(sub: Any) -> None:
    """Register ``ozagia instruction`` on a top-level subparser collection."""
    parser = sub.add_parser(
        "instruction",
        help="a goal's instruction map: show|set|confirm|render|validate",
        description="Show, set, confirm or render a goal's instruction map, or validate a map file.")
    _add_commands(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ozagia instruction")
    _add_commands(parser)
    return parser


def _add_commands(parser: argparse.ArgumentParser) -> None:
    def common(p: argparse.ArgumentParser, goal: bool = True) -> None:
        if goal:
            p.add_argument("--goal", required=True, metavar="ID", help="the goal (intent) ID")
        p.add_argument("--root", default=None, help="owner repository root")
        p.add_argument("--state-dir", default=None, help="journal directory (default: the root's state dir)")
        p.add_argument("--json", action="store_true", help="print JSON")

    sub = parser.add_subparsers(dest="action", required=True)
    common(sub.add_parser("show", help="the goal's map: status, digests and the text people read"))
    setp = sub.add_parser("set", help="record a map at the goal's current revision")
    common(setp)
    setp.add_argument("--file", required=True, help="the map, as JSON")
    setp.add_argument("--proposal", action="store_true",
                      help="record it as a proposal to confirm, not as the map in effect")
    setp.add_argument("--revision-hash", default=None, help="the revision it applies to (default: current)")
    setp.add_argument("--idempotency-key", default=None, help="default: derived from the request")
    conf = sub.add_parser("confirm", help="confirm the pending proposal by its digest")
    common(conf)
    conf.add_argument("--digest", required=True, help="the proposal's digest, as show prints it")
    conf.add_argument("--revision-hash", default=None, help="the revision it applies to (default: current)")
    conf.add_argument("--idempotency-key", default=None, help="default: derived from the request")
    ren = sub.add_parser("render", help="the requirements text a run receives, or of a map file")
    common(ren, goal=False)
    ren.add_argument("--goal", default=None, metavar="ID", help="the goal whose confirmed map to render")
    ren.add_argument("--file", default=None, help="render this map file instead of a goal's map")
    chk = sub.add_parser("check", help="run the dispatch checks on a map file or a goal's map")
    common(chk, goal=False)
    chk_src = chk.add_mutually_exclusive_group(required=True)
    chk_src.add_argument("--file", default=None, help="the map, as JSON")
    chk_src.add_argument("--goal", default=None, metavar="ID", help="the goal whose map to check")
    val = sub.add_parser("validate", help="check a map file against the schema, without a goal")
    common(val, goal=False)
    val.add_argument("--file", required=True, help="the map, as JSON")
    val.add_argument("--proposal", action="store_true", help="use the proposal rule (no check needed per criterion)")


def run(args: argparse.Namespace) -> int:
    """Execute one parsed command; returns a process exit code."""
    try:
        if args.action == "validate":
            return _validate(args)
        if args.action == "check" and args.file is not None:
            return _check_file(args)
        root = Path(args.root).expanduser().resolve() if args.root else repo_root()
        store = OutcomeStore(root, state_dir=args.state_dir, actor=_actor())
        if args.action == "show":
            return _show(store, args)
        if args.action == "render":
            return _render(store, args)
        if args.action == "check":
            return _check_goal(store, args)
        if args.action == "set":
            return _set(store, args)
        return _confirm(store, args)
    except istore.InstructionError as exc:
        return _fail(exc.code, str(exc), args)
    except imap.InstructionMapError as exc:
        return _fail("invalid_instruction_map", str(exc), args)
    except OutcomeNotFoundError as exc:
        return _fail("goal_not_found", str(exc), args)
    except (OutcomeError, OSError, ValueError) as exc:
        return _fail("instruction_failed", str(exc), args)


def _actor() -> str:
    return f"local-tty-user:{getuser()}"


def _fail(code: str, message: str, args: argparse.Namespace) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"error": code, "message": message}, indent=2))
    else:
        print(f"error ({code}): {message}", file=sys.stderr)
    return 2


def _read_map(path: str) -> Any:
    """The JSON map in a file. Bounded in size, and a parse error names the file."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise imap.InstructionMapError(f"cannot read {path}: {exc.strerror or exc}") from None
    if len(data) > MAX_FILE_BYTES:
        raise imap.InstructionMapError(f"{path} is larger than {MAX_FILE_BYTES} bytes")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise imap.InstructionMapError(f"{path} is not JSON: {exc}") from None


def _emit(payload: dict[str, Any], args: argparse.Namespace, lines: list[str]) -> None:
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print("\n".join(lines))


def _show(store: OutcomeStore, args: argparse.Namespace) -> int:
    current = istore.status(store, args.goal)
    shown = current.pending or current.confirmed
    shown_digest = shown.digest if shown is not None else (current.carry.digest if current.carry else None)
    prose = None
    if shown_digest is not None:
        prose = imap.render_prose(istore.read_map(store, shown_digest))
    lines = [f"Goal {args.goal} at revision {current.revision_hash}"]
    if current.confirmed is not None:
        lines.append(f"Confirmed: {current.confirmed.digest} by {current.confirmed.actor}"
                     + ("" if current.pending is None else " (runs use this map)"))
    else:
        lines.append("Confirmed: none (runs have no instruction map)")
    if current.pending is not None:
        lines.append(f"Proposal awaiting confirmation: {current.pending.digest} by {current.pending.actor}")
        lines.append(f"Confirm with: ozagia instruction confirm --goal {args.goal} "
                     f"--digest {current.pending.digest}")
    if current.carry is not None and not current.carry.recorded:
        lines.append(f"Carried forward from revision {current.carry.source_revision} "
                     f"(digest {current.carry.digest}): a proposal, not in effect yet.")
        lines.append(f"Confirm with: ozagia instruction confirm --goal {args.goal} "
                     f"--digest {current.carry.digest}")
    elif current.carry is not None and current.pending is not None:
        lines.append(f"The proposal above was carried forward from revision {current.carry.source_revision}.")
    if current.carry is not None:
        lines += [f"  - {change}" for change in current.carry.changes]
    if prose:
        lines += ["", prose.rstrip()]
    _emit({"schema": "ozagia.instruction.show.v1", **current.public(), "shown_prose": prose},
          args, lines)
    return 0


def _findings_lines(findings: list[dict[str, Any]]) -> list[str]:
    if not findings:
        return ["  no findings"]
    return [f"  {item['severity']}: {item['code']}: {item['message']}" for item in findings]


def _check_result(source: str, digest: str | None, findings: list[dict[str, Any]],
                  args: argparse.Namespace, *, extra: dict[str, Any] | None = None) -> int:
    blocks = imap.blocking(findings)
    lines = [f"{source}: {'blocked' if blocks else 'ok'}"
             + (f" (digest {digest})" if digest else "")]
    lines += _findings_lines(findings)
    payload = {"schema": "ozagia.instruction.check.v1", "source": source, "digest": digest,
               "ok": not blocks, "findings": findings, **(extra or {})}
    _emit(payload, args, lines)
    return 1 if blocks else 0


def _check_file(args: argparse.Namespace) -> int:
    doc = _read_map(args.file)
    errors = imap.validate(doc, "proposal")
    if errors:
        lines = [f"{args.file}: invalid (proposal rule)"] + [f"  {error}" for error in errors]
        _emit({"schema": "ozagia.instruction.check.v1", "source": args.file, "digest": None,
               "ok": False, "findings": [], "errors": errors}, args, lines)
        return 1
    findings = imap.dispatch_check(doc)
    return _check_result(args.file, imap.digest(doc), findings, args)


def _check_goal(store: OutcomeStore, args: argparse.Namespace) -> int:
    current = istore.status(store, args.goal)
    slot = current.pending or current.confirmed
    if slot is not None:
        doc = istore.read_map(store, slot.digest)
        which = "pending" if slot is current.pending else "confirmed"
    elif current.carry is not None:
        doc = istore.read_map(store, current.carry.digest)
        which = "carried forward (not recorded)"
    else:
        return _fail("no_map", "this goal has no instruction map to check", args)
    digest = imap.digest(doc)
    findings = imap.dispatch_check(doc, scope_root=str(store.root))
    return _check_result(f"goal {args.goal} ({which} map)", digest, findings, args,
                         extra={"goal": args.goal, "status": which})


def _render(store: OutcomeStore, args: argparse.Namespace) -> int:
    if (args.file is None) == (args.goal is None):
        return _fail("usage", "render needs either --file or --goal", args)
    if args.file is not None:
        doc = _read_map(args.file)
        digest = imap.digest(doc)
    else:
        current = istore.status(store, args.goal)
        if current.confirmed is None:
            return _fail("no_confirmed_map", "this goal has no confirmed instruction map", args)
        doc = istore.read_map(store, current.confirmed.digest)
        digest = current.confirmed.digest
    rendered = imap.render_requirements(doc)
    payload = {"schema": "ozagia.instruction.render.v1", "digest": digest, **rendered}
    lines = [f"Digest: {digest}", "", rendered["text"]]
    if rendered["omitted"]:
        lines += ["", "Omitted (rationale only, not sent): " + ", ".join(rendered["omitted"])]
    _emit(payload, args, lines)
    return 0


def _validate(args: argparse.Namespace) -> int:
    doc = _read_map(args.file)
    mode = "proposal" if args.proposal else "strict"
    errors = imap.validate(doc, mode)
    incomplete = imap.incomplete_acceptance(doc)
    ok = not errors
    lines = [f"{args.file}: {'valid' if ok else 'invalid'} ({mode} rule)"]
    lines += [f"  {error}" for error in errors]
    if incomplete and mode == "proposal":
        lines.append("  acceptance without a check (must be fixed before confirming): " + ", ".join(incomplete))
    if ok:
        lines.append(f"  digest {imap.digest(doc)}")
    _emit({"schema": "ozagia.instruction.validate.v1", "valid": ok, "mode": mode, "errors": errors,
           "incomplete_acceptance": incomplete, "digest": imap.digest(doc) if ok else None}, args, lines)
    return 0 if ok else 1


def _key(action: str, goal: str, revision: str, digest: str, actor: str, extra: str = "") -> str:
    """A stable key for one request, so a retry of the same request is recognised."""
    raw = "\n".join([action, goal, revision, digest, actor, extra])
    return f"instruction-{action}-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _set(store: OutcomeStore, args: argparse.Namespace) -> int:
    doc = _read_map(args.file)
    mode = istore.PROPOSAL if args.proposal else istore.CONFIRMED
    revision = args.revision_hash or istore.status(store, args.goal).revision_hash
    digest = imap.digest(doc)
    key = args.idempotency_key or _key("set", args.goal, revision, digest, store.actor, mode)
    result = istore.set_map(store, args.goal, doc, mode=mode, expected_revision_hash=revision,
                            idempotency_key=key, actor=store.actor, scope_root=str(store.root))
    verb = "recorded" if result["changed"] else "already recorded"
    lines = [f"{verb}: {mode} map {digest} at revision {revision}"]
    if mode == istore.PROPOSAL:
        lines.append(f"Confirm with: ozagia instruction confirm --goal {args.goal} --digest {digest}")
    _emit(result, args, lines)
    return 0


def _confirm(store: OutcomeStore, args: argparse.Namespace) -> int:
    revision = args.revision_hash or istore.status(store, args.goal).revision_hash
    key = args.idempotency_key or _key("confirm", args.goal, revision, args.digest, store.actor)
    result = istore.confirm(store, args.goal, digest=args.digest, expected_revision_hash=revision,
                            idempotency_key=key, actor=store.actor, scope_root=str(store.root))
    verb = "confirmed" if result["changed"] else "already confirmed"
    _emit(result, args, [f"{verb}: map {args.digest} at revision {revision}"])
    return 0
