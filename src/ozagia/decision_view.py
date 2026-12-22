"""Export a read-only project decision snapshot from a trusted local registry."""
from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path

from .config import repo_root
from .core.interface_intent import SCHEMA
from .core.outcomes import OutcomeStore
from .core.outcomes.gates import gate_status
from .core.project_registry import active_registrations
from .intent_views import project_intent_views


def snapshot(root: Path, project: str, intent_id: str, gate_id: str) -> dict:
    registration = next((r for r in active_registrations(root) if r.project_id == project), None)
    if registration is None:
        raise ValueError("project is not active in this registry")
    store = OutcomeStore(registration.root, state_dir=registration.state_dir)
    state = store.materialize()
    if not any(link.payload.get("project_id") == project for link in state.project_links_for(intent_id)):
        raise ValueError("intent is not linked to this project")
    intent = state.intent(intent_id)
    status = gate_status(store, intent_id, gate_id)
    if status.revision_hash != intent.revision_hash or store.materialize().cursor != state.cursor:
        raise ValueError("decision snapshot is stale; inspect the current revision")
    return {
        "schema": SCHEMA, "application": "ozagia.project", "task": "project.decision.record",
        "target": gate_id, "revision": str(intent.revision),
        "guards": ["pending_current_gate", "active_project_link", "authorized_approver", "exact_review_binding"],
        "context": [{"role": name, "required": True} for name in ("scope", "target", "decision", "consequences")],
        "phases": ["inspect"], "outcomes": [status.status],
        "cases": {"admitted_for_presentation": {
            "stable_identity": True, "accessible_context": False, "controls_visible": False,
            "keyboard_path": False, "operation_state": status.status}},
        "snapshot": {"project": project, "intent": intent_id, "required": status.required,
                     "evidence_count": len(status.evidence_refs), "cursor": state.cursor},
    }


def render_html(document: dict) -> str:
    view = project_intent_views(document, "leptos")
    meta = document["snapshot"]
    fields = [("Project", meta["project"]), ("Intent", meta["intent"]), ("Decision gate", view["target"]),
              ("Revision", view["revision"]), ("Required", "Yes" if meta["required"] else "No"),
              ("Evidence references", meta["evidence_count"])]
    rows = "".join(f"<dt>{label}</dt><dd>{escape(str(value))}</dd>" for label, value in fields)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Project decision · Ozagia</title><style>
body{{font:1rem/1.55 system-ui;margin:0;background:#f4f7fa;color:#162b3a}}
main{{max-width:40rem;margin:auto;padding:clamp(1rem,5vw,3rem);overflow-wrap:anywhere}}
header{{color:#16665d;font-weight:700}}h1{{line-height:1.15}}dl{{background:white;padding:1.25rem;border-radius:.6rem}}
dt{{font-weight:600}}dd{{margin:0 0 .8rem}}summary{{cursor:pointer;font-weight:600}}
@media(min-width:36rem){{dl{{display:grid;grid-template-columns:42% 1fr}}}}
</style></head><body><main><header>Ozagia · Read-only snapshot</header>
<h1>Project decision: {escape(view['outcomes'][0])}</h1><dl>{rows}</dl>
<details><summary>What this snapshot shows</summary>
<p>Journal position {int(meta['cursor'])}. This page does not refresh. Evidence counts do not establish verification.
Inspect the current action and its consequences in the authorized console before deciding.</p>
</details></main></body></html>'''


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="local registry root")
    parser.add_argument("--project", required=True)
    parser.add_argument("--intent", required=True)
    parser.add_argument("--gate", required=True)
    parser.add_argument("--html", action="store_true", help="emit standalone HTML instead of JSON")
    args = parser.parse_args(argv)
    try:
        document = snapshot(args.root or repo_root(), args.project, args.intent, args.gate)
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
    print(render_html(document) if args.html else json.dumps(document, sort_keys=True))


if __name__ == "__main__":
    main()
