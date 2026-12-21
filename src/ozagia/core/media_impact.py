"""Trace the unresolved advisory media link without adding a scheduling edge."""

import ast
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from ozagia.core import inventory_review as inventory
from ozagia.core.connected_fixture import DELIVERY_SNAPSHOTS, V76 as V76
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _unique
from ozagia.core.work_generation import digest

SOURCE = "ozma-sdk-coherence:interface-intent:I2"
TARGET = "ozma-media:media-fulfilment:R-media.impl"
KIND = "media-impact-review-v2"
SOURCES = {
    "controller/api.py": "ac232adc9e79b3decd89df41a6c418554cf73135fb837aa284e1cadbe8aba340",
    "controller/jellyfin_compat.py": "fc69a917a2ae4a72a20434d9d13e9f819da25bedc9f7f32a92b5c628b3038b93",
}
FILES = {
    "docs/controller-capability-migration-plan.md": "beffccf06aa4024939d16458a59a6a55c10ac87637f73329ffca2a63a447e084",
    "docs/media-fulfilment-plan.md": "72848fc031b02411299568f3c6d05206aed04ea706e26f12cc38028b607d665a",
    "capabilities/media/SIGNOFF.md": "e0d7fbef626b6a753386679bd30a2069d03cc3a9f79715bd96c9710f61718980",
    "capabilities/media/manifest.json": "185b2ca413594fd92856b73312bcb4ba6ba8879ef8c719a31668cd3662996ae5",
    "capabilities/media/inventory.json": "ef34802d740909b3701568947c75480beace2821d2b2266ec8195d879baf8d29",
}


def require(ok):
    if not ok:
        raise ValueError("unbound media impact")


def compare(manifest, data, signoff, history):
    routes = manifest["routes"]
    owned = data["media_owned_paths"]
    compat = data["jellyfin_compat_handlers_missing_from_both_openapi_specs"]
    require(
        len(owned) == data["media_owned_path_count"]
        and len(compat) == data["jellyfin_compat_missing_handler_count"]
    )
    actual = Counter((r["path"], method) for r in routes for method in r["methods"])
    expected = Counter((r["path"], method.upper()) for r in owned for method in r["methods"])
    expected.update((r["path"], r["method"].upper()) for r in compat)
    require(
        len({r["id"] for r in routes}) == len(routes)
        and set(actual.values()) == set(expected.values()) == {1}
    )
    (cited,) = re.findall(r"A3 controller inventory SHA-256\s+`([a-f0-9]{64})`", signoff)
    recorded = data["a3_controller_inventory_sha256"]
    contracts = sorted(row["contract"] for row in manifest["requires"])
    video = "org.ozma.controller.video-streams"
    dropped = [n for n, line in enumerate(signoff.splitlines(), 1) if f"dropped `{video}`" in line]
    require(recorded == history["A3"]["digest"] and history["reconstructed"] is False)

    def diff(left, right):
        return [dict(path=p, method=m) for p, m in sorted(left - right)]

    return dict(
        routes=len(routes),
        manifest_operations=len(actual),
        inventory_operations=len(expected),
        exact_matches=len(actual & expected),
        manifest_only=diff(actual, expected),
        inventory_only=diff(expected, actual),
        inventory_digest=recorded,
        signoff_digest=cited,
        provenance_matches=recorded == cited,
        unchecked_lines=[
            n for n, line in enumerate(signoff.splitlines(), 1) if line.startswith("- [ ] ")
        ],
        required_contracts=contracts,
        video_streams_removal_claim_lines=dropped,
        video_streams_conflict=bool(dropped) and video in contracts,
    )


def declarations(manifest, data, sources):
    """Check literal decorators, without importing the controller or assuming route precedence."""
    routes = {(r["path"], method) for r in manifest["routes"] for method in r["methods"]}
    paths = {p for p, _ in routes}
    declared = {}
    for filename, source in sources.items():
        receiver = "app" if filename == "controller/api.py" else "router"
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name)
                    and dec.func.value.id == receiver
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and dec.args[0].value in paths
                ):
                    continue
                path = dec.args[0].value
                methods = [dec.func.attr.upper()]
                if dec.func.attr == "api_route":
                    (values,) = [kw.value for kw in dec.keywords if kw.arg == "methods"]
                    require(
                        isinstance(values, (ast.List, ast.Tuple))
                        and all(isinstance(v, ast.Constant) for v in values.elts)
                    )
                    methods = [v.value for v in values.elts]
                for method in methods:
                    require((path, method) not in declared)
                    declared[path, method] = dict(
                        source=filename, line=dec.lineno, handler=node.name
                    )
    require(declared.keys() == routes)
    compared = set()
    differences = []
    for item in (
        data["media_owned_paths"] + data["jellyfin_compat_handlers_missing_from_both_openapi_specs"]
    ):
        path = item["path"]
        literal = path
        if path.endswith("/{asset_path}") and "/hls/" in path:
            literal = path.removesuffix("{asset_path}") + "{asset_path:path}"
        handlers = set()
        for method in item["methods"] if "methods" in item else [item["method"]]:
            key = literal, method.upper()
            require(key in declared and key not in compared)
            compared.add(key)
            ref = declared[key]
            require(ref["source"] == item["location"].split(":")[0])
            handlers.add(ref["handler"])
            if path != literal:
                differences.append(dict(inventory=path, manifest=literal, method=key[1], **ref))
        require(sorted(handlers) == sorted(item["handler"].split(", ")))
    require(compared == routes)
    return dict(
        scope="literal decorators only",
        operations=len(compared),
        converters=differences,
        declarations_digest=digest([[*k, declared[k]] for k in sorted(declared)]),
    )


def inspect(graph, proposal, check):
    links = [e for e in graph["edges"] if e["from"] == SOURCE and e["to"] == TARGET]
    require(
        links == [{"from": SOURCE, "to": TARGET, "kind": "impacts", "state": "unresolved"}]
        and sum(t["id"] == SOURCE for t in graph["tasks"]) == 1
        and not any(t["id"] == TARGET for t in graph["tasks"])
        and inventory.evidence_matches(proposal)
        and digest(check) == digest(inventory.verdict(True))
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-media"]
    require(
        member["revision"] == member["observed"]["head"] == inventory.PIN
        and member["observed"]["state"] == "clean"
    )

    def text(name):
        raw = original(Path(member["root"]), "cat-file", "blob", inventory.PIN + ":" + name)
        require(sha256(raw).hexdigest() == (FILES | SOURCES)[name])
        return raw.decode()

    controller, media, signoff, manifest, data = map(text, FILES)
    ((line, row),) = [
        (n, v) for n, v in enumerate(controller.splitlines(), 1) if v.startswith("| R-media.impl |")
    ]
    require(
        "controller-capability-migration-plan.md" in media
        and "`R-media.impl`" in media.splitlines()[10]
    )
    manifest = json.loads(manifest, object_pairs_hook=_unique)["manifest"]
    data = json.loads(data, object_pairs_hook=_unique)
    comparison = compare(manifest, data, signoff, proposal["history"])
    source_check = declarations(manifest, data, {name: text(name) for name in SOURCES})
    source_check["sources"] = SOURCES
    return dict(
        link=links[0],
        revision=inventory.PIN,
        files=FILES,
        controller_line=line,
        media_line=11,
        declared_needs=row.split("|")[4].strip().split(", "),
        comparison=comparison,
        source_check=source_check,
        status="source_review_required",
        scheduling_effect="none",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, stages, graph):
    entry = stages["requirements"].get(inventory.TASK, {})
    if work.snapshot not in DELIVERY_SNAPSHOTS or entry.get("stage") != "review_required":
        return
    parents = [entry["proposal"], entry["verification"]]
    key = work.add(
        "ozma-media",
        KIND,
        [FILES, digest(Path(__file__).read_text())],
        lambda: inspect(graph, *(work.results[k] for k in parents)),
        heavy=True,
        parents=parents,
    )
    if key in work.results:
        stages["media_impact"] = dict(record=key, **work.results[key])


def audit(graph, impl, queue, read):
    link = queue.get("media_impact")
    if graph["snapshot_digest"] not in DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("media_impact")))
    entry = impl["requirements"][inventory.TASK]
    a, b = entry["proposal"], entry["verification"]
    p, v = read(a, "implementation-v1"), read(b, "independent-check-v1")
    row = read(link["record"], KIND)
    require(
        row["scope"]["parents"] == {a: p["digest"], b: v["digest"]}
        and row["scope"]["project"] == "ozma-media"
        and row["scope"]["inputs"] == digest([FILES, digest(Path(__file__).read_text())])
    )
    expected = inspect(graph, p["result"], v["result"])
    require(
        row["digest"] == digest(expected)
        and digest(link) == digest(dict(record=link["record"], **expected))
    )
