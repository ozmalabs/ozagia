"""Read-only bridge from Ozagia symbol facts to program-graph syntax nodes.

This adapter does not refresh indexes or read source files. The caller supplies
both the syntax tree and its current bytes, so stale index evidence is reported
rather than silently treated as authoritative. Line spans are 1-based inclusive.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any, Mapping

from .syntax import project, validate


def _spans(tree: dict) -> dict[str, tuple[int, int]]:
    """Compute spans in ownership order, independent of JSON key order."""
    nodes = tree["nodes"]
    spans: dict[str, tuple[int, int]] = {}
    offset = 0
    stack = [tree["root"]]
    containers = []
    while stack:
        node_id = stack.pop()
        node = nodes[node_id]
        children = node["children"]
        if children:
            containers.append(node_id)
            stack.extend(reversed(children))
        else:
            data = base64.b64decode(node["data"], validate=True)
            spans[node_id] = (offset, offset + len(data))
            offset += len(data)
    # A container's span is the ordered union of its descendant leaves.
    for node_id in reversed(containers):
        children = nodes[node_id]["children"]
        spans[node_id] = (spans[children[0]][0], spans[children[-1]][1])
    return spans


def bridge(tree: dict, source: bytes, facts: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Map indexed symbol records to exact syntax spans, retaining uncertainty.

    Each fact needs ``path`` and either zero-based half-open ``start_byte`` /
    ``end_byte`` or 1-based inclusive ``start_line`` / ``end_line``. Optional
    ``id``, ``name`` and ``kind`` fields are copied. Results are explicit
    ``matched``, ``ambiguous``, ``stale`` or ``unmatched`` records. A location
    is matched only when exactly one non-gap syntax node has the same span;
    broad line-only ranges are not guessed. Line offsets
    are computed from supplied bytes. No identity is inferred from names.
    """
    validate(tree)
    if not isinstance(source, bytes):
        raise TypeError("source must be bytes")
    path = tree["path"]
    current = project(tree)
    digest = hashlib.sha256(source).hexdigest()
    stale = source != current
    spans = _spans(tree)
    by_span = {}
    for key, span in spans.items():
        if tree["nodes"][key]["kind"] not in ("gap", "opaque", "document"):
            by_span.setdefault(span, []).append(key)
    line_starts = [0]
    line_starts.extend(i + 1 for i, byte in enumerate(source) if byte == 10)
    result = []
    for fact in facts:
        entry = {key: fact[key] for key in ("id", "name", "kind") if key in fact}
        entry["path"] = fact.get("path")
        entry["source_sha256"] = digest
        if fact.get("path") != path:
            entry.update(status="unmatched", reason="path_mismatch")
        elif stale or fact.get("source_sha256", digest) != digest:
            entry.update(status="stale", reason="source_differs_from_syntax_tree")
        else:
            start, end = fact.get("start_byte"), fact.get("end_byte")
            if start is None and "start_line" in fact and "end_line" in fact:
                first, last = fact["start_line"], fact["end_line"]
                if (
                    isinstance(first, int)
                    and isinstance(last, int)
                    and 1 <= first <= last <= len(line_starts)
                ):
                    start, end = (
                        line_starts[first - 1],
                        (line_starts[last] if last < len(line_starts) else len(source)),
                    )
            if (
                not isinstance(start, int)
                or not isinstance(end, int)
                or not 0 <= start < end <= len(source)
            ):
                entry.update(status="unmatched", reason="invalid_or_missing_span")
            else:
                matches = by_span.get((start, end), [])
                if len(matches) == 1:
                    entry.update(
                        status="matched", syntax_node=matches[0], start_byte=start, end_byte=end
                    )
                elif matches:
                    entry.update(
                        status="ambiguous",
                        candidates=sorted(matches),
                        start_byte=start,
                        end_byte=end,
                    )
                else:
                    entry.update(
                        status="unmatched",
                        reason="no_exact_syntax_leaf",
                        start_byte=start,
                        end_byte=end,
                    )
        result.append(entry)
    return result


def rust_definitions(tree: dict) -> list[dict]:
    """Join Ozagia's Rust index to declaration names in the same source revision."""
    from ozagia.index.rust_symbols import parse_rust

    if tree["language"] != "rust":
        raise ValueError("expected a Rust syntax tree")
    raw = project(tree)
    index = parse_rust(tree["path"], raw.decode())
    spans = _spans(tree)
    names = {}
    for key, node in tree["nodes"].items():
        if node["kind"] not in ("function_item", "struct_item", "enum_item", "trait_item"):
            continue
        for child in node["children"]:
            if tree["nodes"][child]["kind"] in ("identifier", "type_identifier"):
                start, end = spans[child]
                name = raw[start:end].decode()
                line = raw.count(b"\n", 0, spans[key][0]) + 1
                names.setdefault((line, name), []).append(child)
                break
    result = []
    for symbol in index["symbols"]:
        candidates = names.get((symbol["start_line"], symbol["name"]), [])
        row = {"symbol": symbol["qualname"], "backend": index["backend"], "candidates": candidates}
        row["status"] = (
            "matched" if len(candidates) == 1 else "ambiguous" if candidates else "unmatched"
        )
        result.append(row)
    return result
