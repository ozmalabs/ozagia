"""Read-only portfolio graph and bounded task briefs from explicit local plans.

Briefs distinguish direct same-plan ``consumers`` from transitive and
cross-project ``impact_consumers``. Impact visibility never asserts a blocking
dependency or changes task readiness; use the exact snapshot for follow-up.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("graph", "brief", "impact", "delta"):
        item = sub.add_parser(command)
        if command == "brief":
            item.add_argument("task_id")
        elif command == "impact":
            item.add_argument("query")
        elif command == 'delta':
            item.add_argument('--sdk', required=True, type=Path, help='local SDK repository containing the reviewed revision')
        item.add_argument("--manifest", required=True, help="explicit local portfolio JSON manifest")
        item.add_argument("--access-root", help="state root containing the access registry")
        item.add_argument("--issuer", help="principal issuer; requires --subject and --access-root")
        item.add_argument("--subject", help="principal subject; requires --issuer and --access-root")
        item.add_argument("--json", action="store_true", help="emit JSON (default output is also JSON)")
    return parser


def run(argv: list[str] | None = None, *, prog: str = "ozagia portfolio") -> int:
    args = _parser(prog).parse_args(argv)
    from ozagia.core import portfolio

    identity = (args.access_root, args.issuer, args.subject)
    if any(identity) and not all(identity):
        raise ValueError("--access-root, --issuer and --subject must be supplied together")
    allowed_projects = None
    if all(identity):
        from ozagia.core import access

        grants = access.grants_for(args.access_root, args.issuer, args.subject)
        if grants.everything:
            allowed_projects = None
        else:
            allowed_projects = set(grants.visible(list(grants.roles)))
    graph = portfolio.load(Path(args.manifest), allowed_projects=allowed_projects)
    if not graph.get("ok"):
        result: Any = graph
    elif args.command == "graph":
        result = graph
    elif args.command == "brief":
        result = portfolio.brief(graph, args.task_id)
    elif args.command == 'delta':
        from ozagia.core.delta_portfolio import project
        result = dict(ok=True, **project(args.sdk, graph))
    else:
        result = portfolio.impact(graph, args.query)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok", False) else 2


def main(argv: list[str] | None = None, *, prog: str = "ozagia portfolio") -> int:
    try:
        return run(argv, prog=prog)
    except (OSError, ValueError) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
