"""``ozagia access``: who may see and change which projects on a signed-in console.

Principals are identified by their OpenID Connect issuer and subject. The
owner manages grants locally; nothing here contacts the identity provider.

It also holds each project's gate assurance policy (`ozagia access policy`).

Examples::

    ozagia access grant --issuer https://auth.example.org/application/o/ozagia/ \\
        --subject 6f1c... --project ozagia --role approver --label "Matt"
    ozagia access system --issuer ... --subject ... --allow
    ozagia access revoke --issuer ... --subject ... --project ozagia
    ozagia access list
    ozagia access policy show --project ozagia
    ozagia access policy set --project ozagia --decision reauthenticate --gate gate-release=terminal
    ozagia access policy repair
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from getpass import getuser
from pathlib import Path

from ozagia.config import repo_root
from ozagia.core import access
from ozagia.core import gate_policy


def build_parser(prog: str = "ozagia access") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=None, help="owner repository (default: this checkout)")
    sub = parser.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list", help="show principals, their roles and recent changes")
    listing.add_argument("--json", action="store_true")
    for name, text in (("grant", "give a principal a role on a project"),
                       ("revoke", "remove a principal's role on a project, or everything"),
                       ("system", "allow or deny operator (system) views")):
        command = sub.add_parser(name, help=text)
        command.add_argument("--issuer", required=True)
        command.add_argument("--subject", required=True)
        if name == "grant":
            command.add_argument("--project", required=True)
            command.add_argument("--role", required=True, choices=access.ROLES)
            command.add_argument("--label", default=None, help="a name to recognise this principal by")
        elif name == "revoke":
            command.add_argument("--project", default=None,
                                 help="omit to remove every grant for the principal")
        else:
            toggle = command.add_mutually_exclusive_group(required=True)
            toggle.add_argument("--allow", action="store_true")
            toggle.add_argument("--deny", action="store_true")
    policy = sub.add_parser("policy", help="gate assurance levels per project")
    policy_sub = policy.add_subparsers(dest="policy_action", required=True)
    shown = policy_sub.add_parser("show", help="the policy in force, for one project or all")
    shown.add_argument("--project", default=None)
    shown.add_argument("--json", action="store_true")
    changed = policy_sub.add_parser(
        "set", help="change a project's policy; needs a terminal and a typed phrase")
    changed.add_argument("--project", required=True)
    changed.add_argument("--decision", choices=gate_policy.LEVELS, default=None,
                         help="level for gate decisions")
    changed.add_argument("--evidence", choices=gate_policy.LEVELS, default=None,
                         help="level for evidence records")
    changed.add_argument("--gate", action="append", default=[], metavar="GATE=LEVEL",
                         help="override the level for one gate (repeatable)")
    changed.add_argument("--clear-gate", action="append", default=[], metavar="GATE",
                         help="remove a gate's override (repeatable)")
    policy_sub.add_parser("repair", help="rebuild the reference copy from the journal")
    return parser


def _describe(row: gate_policy.Effective, *, label: str | None = None) -> str:
    policy = row.policy
    gates = ", ".join(f"{gate}={level}" for gate, level in policy.gates.items()) or "none"
    head = label if label is not None else f"{row.project_id} {row.policy_version}"
    return (f"{head}: decision={policy.decision} evidence={policy.evidence} "
            f"gate overrides: {gates}")


def _policy_main(args: argparse.Namespace, root: Path) -> int:
    if args.policy_action == "show":
        rows = ([gate_policy.effective(root, args.project)] if args.project
                else gate_policy.listing(root))
        if args.json:
            print(json.dumps([row.to_dict() for row in rows], indent=2, sort_keys=True))
            return 0
        if not rows:
            print("No gate policy has been set. Every project uses the defaults: "
                  "decision confirm, evidence confirm, no gate overrides.")
        for row in rows:
            print(_describe(row))
        return 0
    if args.policy_action == "repair":
        result = gate_policy.repair(root)
        print(f"gate policy reference: {result['status']} ({result['projects']} project(s))")
        for row in result["changes"]:
            print(f"  {row['project_id']}: {row['before'] or '-'} -> {row['after'] or '-'}")
        return 0
    return _policy_set(args, root)


def _policy_set(args: argparse.Namespace, root: Path) -> int:
    current = gate_policy.effective(root, args.project)
    proposed = current.policy.to_dict()
    if args.decision:
        proposed["decision"] = args.decision
    if args.evidence:
        proposed["evidence"] = args.evidence
    for item in args.gate:
        gate, separator, level = item.partition("=")
        if not separator or not gate or not level:
            raise gate_policy.GatePolicyError("--gate takes GATE=LEVEL")
        proposed["gates"][gate] = level
    for gate in args.clear_gate:
        if gate not in proposed["gates"]:
            raise gate_policy.GatePolicyError(f"gate {gate!r} has no override to clear")
        del proposed["gates"][gate]
    new = gate_policy.normalize_policy(proposed)
    if new == current.policy:
        raise gate_policy.GatePolicyError("nothing to change: pass --decision, --evidence, --gate or --clear-gate")
    print(_describe(current, label=f"current policy for {args.project} ({current.policy_version})"), file=sys.stderr)
    proposed_view = gate_policy.Effective(args.project, current.policy_version, new)
    print(_describe(proposed_view, label=f"proposed for {args.project}"), file=sys.stderr)
    print(f"required assurance for this change: {gate_policy.required_level(current.policy, new)} "
          "(your typed phrase counts as terminal, which meets every level)", file=sys.stderr)
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise gate_policy.GatePolicyError(
            "policy changes need an interactive terminal; no change was recorded")
    phrase = f"CHANGE POLICY {args.project}"
    print(f"Type exactly {phrase!r} to record this policy change: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise gate_policy.GatePolicyError("confirmation did not match; no change was recorded")
    uid = getattr(os, "getuid", None)
    actor = f"local-tty-uid:{uid()}" if uid is not None else f"local-tty-user:{getuser()}"
    result = gate_policy.change(root, args.project, new.to_dict(), changed_by=actor,
                                assurance="terminal", expected_policy_version=current.policy_version)
    print(f"gate policy for {args.project} is now {result['policy_version']}")
    return 0


def main(argv: list[str] | None = None, prog: str = "ozagia access") -> int:
    args = build_parser(prog).parse_args(argv)
    root = Path(args.root).expanduser().resolve() if args.root else repo_root()
    try:
        if args.action == "policy":
            return _policy_main(args, root)
        if args.action == "list":
            data = access.read_registry(root)
            if args.json:
                print(json.dumps({key: data[key] for key in ("revision", "principals", "history")},
                                 indent=2, sort_keys=True))
                return 0
            if not data["principals"]:
                print("No principals have access. Signed-in users see nothing until granted.")
            for row in data["principals"]:
                roles = ", ".join(f"{pid}={role}" for pid, role in sorted(row["projects"].items())) or "no projects"
                label = f" ({row['label']})" if row["label"] else ""
                system = "; system" if row["system"] else ""
                print(f"{row['subject']}{label} @ {row['issuer']}: {roles}{system}")
            return 0
        if args.action == "grant":
            result = access.grant(root, args.issuer, args.subject, args.project, args.role, label=args.label)
        elif args.action == "revoke":
            result = access.revoke(root, args.issuer, args.subject, args.project)
        else:
            result = access.set_system(root, args.issuer, args.subject, bool(args.allow))
    except access.AccessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except gate_policy.GatePolicyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"access registry revision {result['revision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
