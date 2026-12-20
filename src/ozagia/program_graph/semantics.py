"""Conservative semantic evidence for Rust Cargo and Python source.

Cargo metadata is supplied by the caller; this module never invokes Cargo or
imports a target project. Rust reference evidence may be supplied as SCIP-like
resolved occurrence records via ``rust_references``.
"""

from __future__ import annotations

import ast
import hashlib
import json
from typing import Any


def cargo_context(metadata: dict, *, target: str, features: list[str], toolchain: str) -> dict:
    """Project Cargo metadata into a deterministic context and resolved edges."""
    packages = {p["id"]: p for p in metadata.get("packages", [])}
    resolve = metadata.get("resolve") or {}
    nodes = {n["id"]: n for n in resolve.get("nodes", [])}
    members = metadata.get("workspace_members", [])
    roots = list(members)
    if not roots or any(i not in nodes or i not in packages for i in roots):
        raise ValueError("full Cargo metadata with resolved workspace members required")
    seen: set[str] = set()
    stack = list(roots)
    deps: dict[str, list[str]] = {}
    while stack:
        consumer = stack.pop()
        if consumer in seen:
            continue
        seen.add(consumer)
        suppliers = sorted({d["pkg"] for d in nodes[consumer]["deps"]})
        if any(i not in nodes or i not in packages for i in suppliers):
            raise ValueError("incomplete Cargo dependency graph")
        deps[consumer] = suppliers
        stack.extend(suppliers)
    payload = {
        "target": target,
        "features": sorted(set(features)),
        "toolchain": toolchain,
        "packages": [
            (i, packages[i].get("name"), packages[i].get("version")) for i in sorted(seen)
        ],
        "resolved_features": {i: sorted(nodes[i].get("features", [])) for i in seen},
        "dependencies": deps,
    }
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "fingerprint": fingerprint,
        "dependencies": {k: deps[k] for k in sorted(deps)},
        "target": target,
        "features": sorted(set(features)),
        "toolchain": toolchain,
    }


def rust_references(occurrences: list[dict[str, Any]], *, provenance: str) -> dict:
    """Import compiler/SCIP-resolved Rust occurrences, retaining unresolved ones.

    Each input has path, range, name and optional symbol. A symbol denotes a
    resolved target identity; absent symbols remain explicitly unresolved.
    """
    refs = []
    for item in occurrences:
        symbol = item.get("symbol")
        refs.append(
            {
                "identity": symbol if symbol else None,
                "path": item["path"],
                "range": item["range"],
                "name": item["name"],
                "resolved": bool(symbol),
                "confidence": "compiler" if symbol else "unresolved",
                "provenance": provenance,
            }
        )
    refs.sort(key=lambda r: (r["path"], r["range"], r["name"], r["identity"] or ""))
    return {"references": refs, "provenance": provenance}


def python_references(data: bytes) -> dict:
    """Extract import syntax. Completeness refers only to recognized imports."""
    try:
        tree = ast.parse(data.decode("utf-8"))
    except (UnicodeDecodeError, SyntaxError) as exc:
        return {
            "references": [],
            "unresolved": [{"kind": "parse", "reason": type(exc).__name__}],
            "complete": False,
        }
    refs = []
    unresolved = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            refs.extend(
                {"kind": "import", "name": alias.name, "line": node.lineno, "resolved": False}
                for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            refs.append(
                {"kind": "import_from", "name": name, "line": node.lineno, "resolved": False}
            )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__import__"
        ):
            unresolved.append({"kind": "dynamic_import", "line": node.lineno, "resolved": False})
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
        ):
            unresolved.append({"kind": "dynamic_import", "line": node.lineno, "resolved": False})
    refs.sort(key=lambda r: (r["line"], r["name"]))
    return {"references": refs, "unresolved": unresolved, "complete": not unresolved}
