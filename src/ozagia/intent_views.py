"""Independent read-only intent presentation adapters and trace comparison.

Adapters consume canonical owner projections; this module never invents work
state, authorizes a decision, or enables a writer.
"""
from __future__ import annotations

from typing import Any, Mapping


def project_intent_views(intent: Mapping[str, Any], host: str) -> dict[str, Any]:
    """Adapt one validated U1 intent into host-native presentation records."""
    from .core.interface_intent import admit_host

    admission = admit_host(intent, intent.get("cases", {}).get("admitted_for_presentation", {}))
    common = {
        "schema": "ozagia.intent_view.v1",
        "task": intent.get("task"), "target": intent.get("target"),
        "revision": intent.get("revision"), "phases": list(intent.get("phases", [])),
        "outcomes": list(intent.get("outcomes", [])),
        "context": [dict(item) for item in intent.get("context", [])],
        "admitted_for_presentation": admission.admitted,
        "writable": False,
    }
    if host == "ozma-widget-ir":
        # Deliberately data-only: no SDK is pinned/admitted in this repository.
        return {**common, "host": host, "native_contract": False,
                "widgets": [{"role": item["role"], "required": item.get("required", False)}
                            for item in common["context"]],
                "refusal": "SDK profile is draft; native Ozma output unverified"}
    if host == "ratatui":
        return {**common, "host": host, "layout": "terminal-sections",
                "sections": ["scope", "target", "decision", "consequences", "phase", "outcome"]}
    if host == "leptos":
        return {**common, "host": host, "layout": "accessible-static-dom",
                "landmarks": ["main", "scope", "target", "decision", "consequences", "phase", "outcome"]}
    if host == "cli":
        return {**common, "host": host, "layout": "typed-status",
                "interactive_confirmation": False}
    raise ValueError(f"unsupported host: {host}")


def compare_intent_trace(events: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Normalize host-independent local/read-only trace fields for parity."""
    allowed = {"phase", "target", "revision", "outcome", "effect_count"}
    trace = [{key: event[key] for key in sorted(allowed) if key in event} for event in events]
    return {"schema": "ozagia.intent_trace.v1", "trace": trace,
            "effect_count": sum(event.get("effect_count", 0) for event in trace),
            "writable": False}
