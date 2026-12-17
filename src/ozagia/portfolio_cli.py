"""Read-only explicit portfolio planning graph and bounded task briefs."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("graph", "brief", "impact"):
        item = sub.add_parser(command)
        if command == "brief":
            item.add_argument("task_id")
        elif command == "impact":
            item.add_argument("query")
        item.add_argument("--manifest", required=True, help="explicit local portfolio JSON manifest")
        item.add_argument("--json", action="store_true", help="emit JSON (default output is also JSON)")
    return parser


def run(argv: list[str] | None = None, *, prog: str = "ozagia portfolio") -> int:
    args = _parser(prog).parse_args(argv)
    from ozagia.core import portfolio

    graph = portfolio.load(Path(args.manifest))
    if not graph.get("ok"):
        result: Any = graph
    elif args.command == "graph":
        result = graph
    elif args.command == "brief":
        result = portfolio.brief(graph, args.task_id)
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
