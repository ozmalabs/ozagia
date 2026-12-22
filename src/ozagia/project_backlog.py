"""Read-only local command for the canonical registered-project backlog.

Run ``python -m ozagia.project_backlog [--root ROOT] [--project ID]``.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

from ozagia.config import repo_root
from ozagia.core.project_backlog import project_backlog
from ozagia.core.project_registry import active_registrations


def _safe(value: Any) -> str:
    """Escape terminal control/format characters while retaining readable text."""
    text = str(value)
    return "".join(ch if unicodedata.category(ch) not in {"Cc", "Cf", "Cs"}
                   else f"\\u{ord(ch):04x}" for ch in text)


def _plain(value: Any) -> Any:
    if isinstance(value, str):
        return _safe(value)
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def render_text(data: dict[str, Any]) -> str:
    lines = [f"Project backlog — {data['item_count']} item(s)"]
    for project in data["projects"]:
        metadata = project.get("project", {})
        name = _safe(metadata.get("name", metadata.get("project_id", "Project")))
        lines.append(f"\n{name}")
        if project.get("error"):
            lines.append(f"  Unavailable: {_safe(project['error'])}")
            continue
        if project.get("stale_snapshot"):
            lines.append("  Warning: work changed while reading. Refresh before acting.")
        omitted = project.get("work_omitted", 0)
        if omitted:
            lines.append(f"  Partial results: {omitted} work item(s) omitted before filtering.")
        groups = project.get("groups", {})
        if not groups:
            lines.append("  No matches in the displayed snapshot.")
        for group, items in groups.items():
            lines.append(f"  {project.get('group_by', 'state')}: {_safe(group) if group else '(unassigned)'}")
            for item in items:
                desc = f" — {_safe(item['description'])}" if item.get("description") else ""
                human = []
                for key in ("assignee", "priority", "blocker"):
                    if item.get(key):
                        human.append(f"{key}: {_safe(item[key])}")
                human.extend(f"evidence: {_safe(ref)}" for ref in item.get("evidence_refs", []))
                human.extend(f"depends on: {_safe(ref)}" for ref in item.get("blocked_by", []))
                suffix = f" ({'; '.join(human)})" if human else ""
                lines.append(f"    [{_safe(item['kind'])}] {_safe(item['title'])}{desc}{suffix}")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Show canonical work for active local project registrations.")
    parser.add_argument("--root", type=Path, default=None, help="registry owner root (default: current project root)")
    parser.add_argument("--project", help="restrict to a registered project ID")
    parser.add_argument("--group-by", choices=("state", "kind", "assignee", "priority", "blocked"), default="state")
    parser.add_argument("--assignee", help="exact person reference")
    parser.add_argument("--priority", choices=("urgent", "high", "normal", "low"))
    parser.add_argument("--blocked", action=argparse.BooleanOptionalAction,
                        help="filter by recorded human blockers or unmet dependencies")
    parser.add_argument("--state")
    parser.add_argument("--kind")
    parser.add_argument("--query", help="case-insensitive title/description substring")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        registrations = active_registrations(args.root or repo_root())
        data = project_backlog(registrations, project_id=args.project,
                               group_by=args.group_by, state=args.state,
                               kind=args.kind, query=args.query, assignee=args.assignee,
                               priority=args.priority, blocked=args.blocked)
    except (OSError, ValueError, KeyError) as exc:
        print(f"project_backlog: {_safe(exc)}", file=sys.stderr)
        return 2
    safe_data = _plain(data)
    if args.json:
        summary = {**safe_data, "projects": [
            {key: value for key, value in project.items()
             if key not in {"linked_intents", "standalone_intents"}}
            for project in safe_data["projects"]]}
        print(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True))
    else:
        print(render_text(safe_data), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
