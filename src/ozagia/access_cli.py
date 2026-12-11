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
    ozagia access policy set --project ozagia --runs-preset team
    ozagia access grant ... --project ozagia --role contributor --runs-preset team
    ozagia access policy set --project ozagia --runs-start contributor --runs-level physical --runs-quota-required
    ozagia access policy repair
    ozagia access policy decide [--project ozagia] [--dry-run]
    ozagia access keys list
    ozagia access keys remove --issuer ... --subject ... --credential CREDENTIAL_ID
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
from ozagia.core import auto_gates
from ozagia.core import gate_policy
from ozagia.core import webauthn
from ozagia.core.outcomes.project_workspace import ProjectRegistration
from ozagia.core.project_registry import active_registrations, read_registry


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
            command.add_argument("--runs-preset", choices=sorted(gate_policy.RUN_PRESETS), default=None,
                                 help="also set who may run agents on the project (e.g. team)")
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
    changed.add_argument("--runs-preset", choices=sorted(gate_policy.RUN_PRESETS), default=None,
                         help="set every run field to a preset; field flags below then override it. "
                              + "; ".join(f"{name}: {text}" for name, text in gate_policy.RUN_PRESET_TEXT.items()))
    changed.add_argument("--runs-start", choices=gate_policy.RUN_STARTS, default=None,
                         help="the lowest role that may start or continue runs from the site")
    changed.add_argument("--runs-approval", choices=gate_policy.RUN_APPROVALS, default=None,
                         help="approver: a start waits for an approver's decision")
    changed.add_argument("--runs-level", choices=gate_policy.RUN_LEVELS, default=None,
                         help="the assurance the starter (or the approver) meets to send a run")
    quota = changed.add_mutually_exclusive_group()
    quota.add_argument("--runs-quota-required", dest="runs_quota", action="store_const", const=True, default=None,
                       help="refuse site runs unless a quota window is active")
    quota.add_argument("--no-runs-quota-required", dest="runs_quota", action="store_const", const=False,
                       help="do not require an active quota window for site runs")
    policy_sub.add_parser("repair", help="rebuild the reference copy from the journal")
    decided = policy_sub.add_parser(
        "decide", help="approve pending gates whose policy is automatic and whose conditions hold; "
                       "needs no terminal, and only acts where the policy already says automatic")
    decided.add_argument("--project", default=None, help="only this registered project (default: all)")
    decided.add_argument("--dry-run", action="store_true", help="report what would be approved; record nothing")
    keys = sub.add_parser("keys", help="security keys registered for Physical approval")
    keys_sub = keys.add_subparsers(dest="keys_action", required=True)
    keys_list = keys_sub.add_parser("list", help="every principal's security keys")
    keys_list.add_argument("--json", action="store_true")
    removed = keys_sub.add_parser(
        "remove", help="remove a lost key; needs a terminal and a typed phrase")
    removed.add_argument("--issuer", required=True)
    removed.add_argument("--subject", required=True)
    removed.add_argument("--credential", required=True,
                         help="credential id, as shown by 'keys list'; write --credential=ID, "
                              "since an ID can start with '-'")
    return parser


def _keys_main(args: argparse.Namespace, root: Path) -> int:
    if args.keys_action == "list":
        rows = webauthn.listing(root)
        if args.json:
            print(json.dumps(rows, indent=2, sort_keys=True))
            return 0
        if not rows:
            print("No security keys are registered.")
        for row in rows:
            print(f"{row['subject']} @ {row['issuer']}:")
            for key in row["credentials"]:
                print(f"  {key['credential_id']}  {key['label']}  {key['alg']}")
        return 0
    # The owner's way out when someone has lost every key: the site needs a
    # registered key to approve a removal, so a lost last key ends here.
    if webauthn.find_credential(root, args.issuer, args.subject, args.credential) is None:
        raise webauthn.WebAuthnError("security_key_not_found", "no such security key is registered for that principal")
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise webauthn.WebAuthnError("terminal_required", "removing a key needs an interactive terminal; nothing was removed")
    phrase = f"REMOVE KEY {args.credential[:12]}"
    print(f"Type exactly {phrase!r} to remove this security key: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise webauthn.WebAuthnError("confirmation_mismatch", "confirmation did not match; nothing was removed")
    remaining = webauthn.remove_credential(root, args.issuer, args.subject, args.credential)
    print(f"removed; {remaining} key(s) left for that principal")
    return 0


def _describe(row: gate_policy.Effective, *, label: str | None = None) -> str:
    policy = row.policy
    gates = ", ".join(f"{gate}={level}" for gate, level in policy.gates.items()) or "none"
    head = label if label is not None else f"{row.project_id} {row.policy_version}"
    runs = policy.runs
    return (f"{head}: decision={policy.decision} evidence={policy.evidence} "
            f"gate overrides: {gates}; runs: start={runs.start} approval={runs.approval} "
            f"level={runs.level} quota_required={'yes' if runs.quota_required else 'no'}")


def _second_person(root: Path, project_id: str) -> bool:
    """Whether a project now has two or more people while its runs are still single-user."""
    data = access.read_registry(root)
    holders = {(row["issuer"], row["subject"]) for row in data["principals"] if project_id in row["projects"]}
    return (len(holders) >= 2
            and gate_policy.effective(root, project_id).runs == gate_policy.RUN_PRESETS["single-user"])


def _apply_runs_preset(root: Path, project_id: str, preset: str) -> str:
    """Write a runs preset as the owner at this terminal; return the new policy version."""
    current = gate_policy.effective(root, project_id)
    proposed = current.policy.to_dict()
    proposed["runs"] = gate_policy.RUN_PRESETS[preset].to_dict()
    uid = getattr(os, "getuid", None)
    actor = f"local-tty-uid:{uid()}" if uid is not None else f"local-tty-user:{getuser()}"
    result = gate_policy.change(root, project_id, proposed, changed_by=actor, assurance="terminal",
                                expected_policy_version=current.policy_version)
    return result["policy_version"]


def _offer_team(root: Path, project_id: str) -> None:
    """Offer, at the terminal, to switch a project that just gained a second person to team runs."""
    if not _second_person(root, project_id):
        return
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print(f"Runs on {project_id} still start only from the owner (single-user). "
              f"Pass --runs-preset team to grant to switch in the same step.")
        return
    print(f"{project_id} now has more than one person, but runs still start only from the owner.\n"
          f"Switch to team: {gate_policy.RUN_PRESET_TEXT['team']} [y/N] ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().lower() in {"y", "yes"}:
        version = _apply_runs_preset(root, project_id, "team")
        print(f"runs on {project_id} now use the team preset ({version})")
    else:
        print(f"runs on {project_id} stay single-user")


def _after_grant(root: Path, args: argparse.Namespace) -> bool:
    """The runs step that follows a grant: a preset, or the offer of team runs.

    The grant is already recorded when this runs. A failed offer is only
    reported. A preset the caller asked for explicitly that could not be
    written returns False, so the command exits non-zero (the grant stands).
    """
    try:
        if args.runs_preset:
            if gate_policy.effective(root, args.project).runs != gate_policy.RUN_PRESETS[args.runs_preset]:
                version = _apply_runs_preset(root, args.project, args.runs_preset)
                print(f"runs on {args.project} now use the {args.runs_preset} preset ({version})")
        else:
            _offer_team(root, args.project)
    except (access.AccessError, gate_policy.GatePolicyError, OSError) as exc:
        print(f"warning: the grant was recorded, but runs on {args.project} were not changed: {exc}",
              file=sys.stderr)
        if args.runs_preset:
            print(f"to retry: ozagia access policy set --project {args.project} "
                  f"--runs-preset {args.runs_preset} --root {root}", file=sys.stderr)
            return False
    return True


def _decide_main(args: argparse.Namespace, root: Path) -> int:
    if not read_registry(root)["present"]:
        raise gate_policy.GatePolicyError("no projects are registered; nothing to decide")
    projects: list[ProjectRegistration] = active_registrations(root)
    if args.project is not None:
        projects = [row for row in projects if row.project_id == args.project]
        if not projects:
            raise gate_policy.GatePolicyError(f"project {args.project!r} is not registered")
    rows = auto_gates.evaluate(projects, root, dry_run=args.dry_run)
    approved = pending = errors = 0
    for row in rows:
        where = f"{row['project_id']} {row['intent_id']} {row['gate_id']}"
        if row["error"]:
            errors += 1
            print(f"error: {where}: {row['error']}")
        elif row["decided"]:
            approved += 1
            print(f"approved {where} as {auto_gates.actor_for(row['project_id'], row['policy_version'])}")
        elif row["eligible"]:
            approved += 1
            print(f"would approve {where} as {auto_gates.actor_for(row['project_id'], row['policy_version'])}"
                  " (dry run)")
        else:
            pending += 1
            print(f"left pending {where}: {'; '.join(row['unmet'])}")
    if not rows:
        print("No pending gates on automatic policies.")
    print(f"{approved} {'would be ' if args.dry_run else ''}approved, {pending} left pending, {errors} error(s)")
    return 2 if errors else 0


def _policy_main(args: argparse.Namespace, root: Path) -> int:
    if args.policy_action == "decide":
        return _decide_main(args, root)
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
    runs = (gate_policy.RUN_PRESETS[args.runs_preset] if args.runs_preset else current.policy.runs).to_dict()
    if args.runs_start:
        runs["start"] = args.runs_start
    if args.runs_approval:
        runs["approval"] = args.runs_approval
    if args.runs_level:
        runs["level"] = args.runs_level
    if args.runs_quota is not None:
        runs["quota_required"] = args.runs_quota
    proposed["runs"] = runs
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
        raise gate_policy.GatePolicyError(
            "nothing to change: pass --decision, --evidence, --gate, --clear-gate or a --runs option")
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
        if args.action == "keys":
            return _keys_main(args, root)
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
            if not _after_grant(root, args):
                print(f"access registry revision {result['revision']}")
                return 1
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
    except (webauthn.WebAuthnError, webauthn.WebAuthnStoreError) as exc:
        print(f"error: {getattr(exc, 'message', exc)}", file=sys.stderr)
        return 2
    print(f"access registry revision {result['revision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
