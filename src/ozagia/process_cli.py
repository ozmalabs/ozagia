"""Read-only development and release process commands."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from ozagia.config import repo_root

PROCESS_ACTIONS = frozenset({"catalog", "discover", "plan", "profile", "profile-diff", "import-backstage",
                             "export-handoff", "import-results"})


def add_profile_arguments(parser, *, required: bool) -> None:
    parser.add_argument("--manifest", type=Path, required=required,
                        help="explicitly selected organisation profile TOML")
    parser.add_argument("--project", help="existing or proposed project ID")
    parser.add_argument("--organisation", help="organisation ID")
    parser.add_argument("--unit", help="organisation unit ID")
    parser.add_argument("--project-type", help="project type ID")


def resolve_profile(args, *, manifest=None):
    from ozagia.core import process_organisation

    selectors = {name: getattr(args, name) for name in ("project", "organisation", "unit", "project_type")}
    path = manifest if manifest is not None else args.manifest
    if path:
        return process_organisation.resolve(process_organisation.load(path), **selectors)
    if any(value is not None for value in selectors.values()):
        raise ValueError("Organisation and project selectors require an explicit --manifest.")
    return None


def add_commands(subparsers) -> None:
    for action, help_text in (
        ("catalog", "list reusable development and release process cards"),
        ("discover", "inspect existing development and release practices"),
        ("plan", "propose a development, release, or hotfix process"),
        ("profile", "explain organisation, type, and ownership defaults"),
        ("profile-diff", "compare two pinned organisation profiles"),
        ("import-backstage", "preview typed relationships from a local Backstage descriptor"),
        ("export-handoff", "emit a commit-pinned advisory plan for a platform"),
        ("import-results", "read platform receipts and JUnit reports for a handoff"),
    ):
        parser = subparsers.add_parser(action, help=help_text)
        parser.add_argument("--json", action="store_true", help="emit the complete JSON report")
        if action in {"discover", "plan", "export-handoff"}:
            parser.add_argument("--root", type=Path, help="repository to inspect (defaults to the current repo)")
        if action in {"profile", "plan", "profile-diff", "export-handoff"}:
            add_profile_arguments(parser, required=action in {"profile", "profile-diff"})
        if action in {"profile", "plan"}:
            parser.add_argument("--host-evidence", type=Path, help="local evidence of host rule enforcement")
        if action == "profile-diff":
            parser.add_argument("--previous", required=True, type=Path, help="previous organisation profile TOML")
        if action == "import-backstage":
            parser.add_argument("descriptor", type=Path)
        if action in {"plan", "export-handoff"}:
            parser.add_argument("--intent", choices=("update", "release", "hotfix", "research"), default="update")
            parser.add_argument("--release-line", help="maintenance branch or tag to consider for a hotfix")
            parser.add_argument("--component", help="repository-relative component path, e.g. packages/cli")
        if action == "plan":
            parser.add_argument("--new", action="store_true", help="plan before a repository exists")
            parser.add_argument("--backstage", type=Path, help="local Backstage descriptor to include as observations")
            parser.add_argument("--research-history", type=Path, help="chronological local experiment evidence JSON")
        if action == "export-handoff":
            parser.add_argument("--provider", required=True, choices=("github-actions", "gitlab-ci", "generic"))
        if action == "import-results":
            parser.add_argument("--handoff", required=True, type=Path, help="the exported handoff JSON")
            parser.add_argument("--receipt", type=Path, action="append", default=[], help="platform receipt JSON")
            parser.add_argument("--junit", type=Path, action="append", default=[], help="JUnit XML artifact")
            parser.add_argument("--native-run", type=Path, action="append", default=[],
                                help="saved GitHub Actions workflow run or GitLab pipeline JSON")


def run(args: argparse.Namespace, *, extra: list[str]) -> int:
    from ozagia.core import process_discovery, process_interop, process_planner, process_platform

    try:
        if extra:
            raise ValueError("Advisory process commands do not accept a command after --.")
        if args.action == "catalog":
            result = process_planner.catalog()
        elif args.action == "discover":
            result = process_discovery.discover(args.root if args.root is not None else repo_root())
        elif args.action == "import-backstage":
            result = process_interop.read_backstage(args.descriptor)
        elif args.action == "import-results":
            result = process_platform.observations(args.handoff, args.receipt, args.junit, args.native_run)
        else:
            profile = resolve_profile(args)
            if args.action == "profile-diff":
                result = process_interop.compare_profiles(resolve_profile(args, manifest=args.previous), profile)
            elif args.action == "profile":
                result = profile
            else:
                new = getattr(args, "new", False)
                if new and args.root:
                    raise ValueError("Choose either --new or --root.")
                if args.release_line and args.intent != "hotfix":
                    raise ValueError("--release-line is only used with --intent hotfix.")
                discovery = None
                if not new:
                    root = args.root if args.root is not None else repo_root()
                    discovery = process_discovery.discover(root, release_line=args.release_line)
                if args.action == "export-handoff":
                    discovery["observations"] = [item for item in discovery["observations"] if item["scope"] == "head"]
                history_path = getattr(args, "research_history", None)
                history_source, history = process_interop.read_research_history(history_path) if history_path else (None, None)
                result = process_planner.plan(discovery, intent=args.intent, organisation=profile,
                                              release_line=args.release_line, component=args.component,
                                              research_history=history)
                if history_source:
                    result["research_history_source"] = history_source
                if args.action == "export-handoff":
                    result = process_platform.handoff(result, args.provider)
                elif args.backstage:
                    result["backstage"] = process_interop.read_backstage(args.backstage)
            if args.action in {"plan", "profile"}:
                if args.host_evidence and profile is None:
                    raise ValueError("--host-evidence requires an explicit --manifest.")
                if profile and (profile["requirements"] or args.host_evidence):
                    result["host_enforcement"] = process_interop.compare_enforcement(profile, args.host_evidence)
    except (OSError, ValueError) as exc:
        print(f"error: {_printable(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=True))
    else:
        _display(args.action, result)
    return 0


def _printable(value):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", lambda match: repr(match[0])[1:-1], str(value))


def _display(action, result):
    if action == "discover":
        print(f"Process signals in {_printable(result['root'])} (read-only)")
        _show_workflows(result.get("workflows", []))
        for record in result["observations"]:
            detail = record["detail"]
            if isinstance(detail, dict):
                detail = ", ".join(f"{key}: {value}" for key, value in detail.items())
            locator = record['path']
            if record.get('line'):
                locator += f":{record['line']}"
            print(_printable(f"- {record['kind']} ({record['scope']}): {locator} — {detail}"))
        if not result["observations"]:
            print("No supported process signals found.")
    elif action == "plan":
        _show_workflows(result.get("observed_workflows", []))
        print(f"Proposed {result['intent']} process (read-only)")
        if research := result.get("research_recommendation"):
            print(_printable(f"Research recommended: {research['reason']}"))
        if result["component"]:
            print(_printable(f"Component: {result['component']}"))
        if result["organisation"]:
            assignment = result["organisation"]["selection"]
            if owner := assignment.get("owner") or assignment.get("owner_principal"):
                print(_printable(f"Declared owner: {owner}"))
            elif owner := assignment.get("suggested_owner"):
                print(_printable(f"Suggested owner: {owner}"))
        for stage in result["stages"]:
            print(_printable(f"- {stage['id']} [{stage['disposition']}]: {stage['summary']}"))
        for item in result["recommendations"]:
            print(_printable(f"- {item['key']} [{item['disposition']}]: {item['value']} — {item['summary']}"))
        if result["hotfix"] and result["hotfix"]["requested"]:
            print(_printable(f"Requested maintenance line: {result['hotfix']['requested']}"))
            local = result["source"].get("release_line")
            if local and local["status"] == "resolved":
                print(_printable(f"Local ref: {local['ref']} at {local['commit']}"))
        if result.get("backstage") or result.get("host_enforcement"):
            print("Supplied catalogue or host observations are available in --json output.")
        print(_printable(result["confidence"]["summary"]))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return
    for item in result.get("unknowns", []):
        print(f"? {_printable(item)}")


def _show_workflows(workflows):
    if not workflows:
        return
    print("Observed workflows (static inventory)")
    for workflow in workflows:
        print(_printable(f"- {workflow['path']} ({workflow.get('scope', 'local')})"))
        for trigger in workflow.get("triggers", []):
            filters = trigger.get("filters", {})
            suffix = f" {json.dumps(filters, ensure_ascii=True)}" if filters else ""
            print(_printable(f"  Trigger: {trigger['event']}{suffix}"))
        for job in workflow.get("jobs", []):
            needs = job.get("needs") or []
            suffix = f" needs {', '.join(needs)}" if needs else ""
            print(_printable(f"  Job: {job['id']}{suffix}"))
