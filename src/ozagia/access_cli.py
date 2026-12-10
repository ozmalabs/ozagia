"""``ozagia access``: who may see and change which projects on a signed-in console.

Principals are identified by their OpenID Connect issuer and subject. The
owner manages grants locally; nothing here contacts the identity provider.

Examples::

    ozagia access grant --issuer https://auth.example.org/application/o/ozagia/ \\
        --subject 6f1c... --project ozagia --role approver --label "Matt"
    ozagia access system --issuer ... --subject ... --allow
    ozagia access revoke --issuer ... --subject ... --project ozagia
    ozagia access list
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ozagia.config import repo_root
from ozagia.core import access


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
    return parser


def main(argv: list[str] | None = None, prog: str = "ozagia access") -> int:
    args = build_parser(prog).parse_args(argv)
    root = Path(args.root).expanduser().resolve() if args.root else repo_root()
    try:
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
    print(f"access registry revision {result['revision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
