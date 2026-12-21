"""Ozagia graph projection, bounded context selection and Ocelot transport."""

import argparse
import json
from pathlib import Path
from itertools import islice

from ozagia.config import state_path
from ._delta import reasoning as sdk

REVISION = "f0cb8e84a731dec00162c915ed196e9297ef0896"
PIN = "007071e4bf7199e77f9e501750aad7bd19a040d0c3510389494eca7f0d3e6e02"
ENGINE = sdk.Ocelot(Path(__file__).with_name("ocelot_ozma.wasm"), PIN)


def database_path(root):
    folder = state_path(root, "reasoning")
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("linked reasoning state")
    return folder / (sdk.digest(str(Path(root).resolve())) + ".sqlite3")


def project(mem, anchors, depth=2):
    """Project a bounded local snapshot; do not read project code or run adapters."""
    if type(depth) is not int or not 1 <= depth <= 6:
        raise ValueError("depth must be 1 to 6")
    nodes = {}
    ids = {}
    edges = set()
    clipped = False

    def include(nid):
        nonlocal clipped
        if nid in nodes:
            return nodes[nid]["id"]
        node = mem.node(nid)
        key = mem.key_of(nid)
        if not node or not key or len(key.encode()) > 1024 or len(nodes) >= 256:
            clipped = True
            return None
        attrs = node.get("attrs", {})
        revision = attrs.get("sha256") or sdk.digest(attrs)
        if node["type"] != "File" and attrs.get("path"):
            from ozagia.core.keys import file_key

            owner = mem.node_by_key(file_key(attrs["path"]))
            if owner is not None:
                revision = sdk.digest([revision, mem.node(owner)["attrs"].get("sha256")])
        nodes[nid] = {"id": key, "kind": node["type"], "revision": revision}
        ids[key] = nid
        return key

    focus = [key for nid in anchors[:16] if (key := include(nid))]
    if not focus:
        return None, {}, True
    front = list(nodes)
    for _ in range(depth):
        following = []
        for nid in front:
            for index in (mem._in, mem._out):
                links = index.get(nid, ())
                clipped |= len(links) > 128
                for edge in islice(links, 128):
                    if edge["type"] in ("contains", "has_doc", "head", "has_failure"):
                        continue
                    if len(edges) >= 768:
                        clipped = True
                        break
                    a, b = int(edge["src"]), int(edge["tgt"])
                    other = b if a == nid else a
                    if other not in nodes and include(other):
                        following.append(other)
                    if a in nodes and b in nodes:
                        edges.add((nodes[a]["id"], edge["type"], nodes[b]["id"]))
        front = following
    return (
        sdk.request(list(nodes.values()), list(edges), focus, depth=depth),
        ids,
        clipped or len(anchors) > 16,
    )


def investigate(root, scope, graph, *, expected=None, sources=None):
    database = database_path(root)
    if database.is_symlink() or database.parent.is_symlink():
        raise ValueError("linked reasoning state")
    database.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    return sdk.History(database, scope).run(ENGINE, graph, expected=expected, sources=sources)


def plan(root, tasks):
    """Advisory dependencies among already authorized tasks on an indexed checkout."""
    from ozagia.core.memory import DevMemory
    from ozagia.core.keys import file_key

    dump = state_path(root, "graph.json")
    if len(tasks) < 2 or not dump.is_file() or dump.is_symlink() or dump.parent.is_symlink():
        return {}
    try:
        mem = DevMemory(dump)
        if Path(mem.raw_repo_root).resolve() != Path(root).resolve():
            return {}
        owners = {file_key(p): k for k, task in tasks.items() for p in task["paths"]}
        hints = {}
        for key, task in tasks.items():
            anchors = [
                nid for p in task["paths"] if (nid := mem.node_by_key(file_key(p))) is not None
            ]
            if not anchors:
                continue
            _, out = related(mem, anchors, limit=64)
            peers = sorted(
                {owners[f["subject"]] for f in out.get("findings", []) if f["subject"] in owners}
                - {key}
            )
            if peers:
                hints[key] = {
                    "affected_tasks": peers,
                    "request": out["request"],
                    "clipped": out["clipped"],
                }
        return hints
    except Exception:
        return {}


def order_ready(root, tasks, frontier, *, hints=None):
    if hints is None:
        hints = plan(
            root,
            {row["work_id"]: tasks[row["work_id"]] for row in frontier if row["work_id"] in tasks},
        )
    return sorted(
        frontier, key=lambda row: -len(hints.get(row["work_id"], {}).get("affected_tasks", []))
    )


def watch(mem, file, depth=2):
    nid = mem._file_node(file)
    if nid is None or mem.node(nid)["attrs"]["path"] != file:
        raise ValueError("expected exact indexed file")
    graph, _, clipped = project(mem, [nid], depth)
    if graph is None or clipped:
        raise ValueError("incomplete reasoning graph; narrow depth")
    scope = "watch:" + sdk.digest([file, depth])
    record = investigate(mem.raw_repo_root, scope, graph)
    return {
        "scope": scope,
        "point": record["point"],
        "result": record["result"],
        "superseded": record["superseded"],
    }


def refresh(mem):
    import sqlite3
    from contextlib import closing

    db = database_path(mem.raw_repo_root)
    if not db.is_file() or db.is_symlink() or db.parent.is_symlink():
        return []
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        scopes = conn.execute(
            "SELECT DISTINCT scope FROM delta_ledger WHERE kind=? AND scope LIKE 'reasoning:watch:%'",
            (sdk.RESULT,),
        ).fetchall()
    updates = []
    for (name,) in scopes:
        scope = name.removeprefix("reasoning:")
        log = sdk.History(db, scope)
        old = log.latest()
        if not old:
            updates.append({"scope": scope, "status": "missing history"})
            continue
        graph = old["graph"]
        nid = mem.node_by_key(graph["focus"][0])
        try:
            if nid is None:
                new = log.invalidate("missing anchor", expected=old["point"])
            else:
                current, _, clipped = project(mem, [nid], graph["depth"])
                if clipped or current is None:
                    new = log.invalidate("incomplete", expected=old["point"])
                else:
                    new = log.run(ENGINE, current, expected=old["point"])
            if new["point"] != old["point"]:
                updates.append(
                    {
                        "scope": scope,
                        "status": new["status"],
                        "point": new["point"],
                        "superseded": new["superseded"],
                    }
                )
        except Exception as exc:
            updates.append({"scope": scope, "status": "unavailable", "error": type(exc).__name__})
    return updates


def related(mem, anchors, *, depth=2, limit=12):
    if not anchors:
        return [], {"status": "no anchors"}
    try:
        graph, ids, clipped = project(mem, anchors, max(1, min(6, depth)))
        if not graph:
            return [], {"status": "no keyed anchors"}
        result = sdk.assess(ENGINE, graph)
        hits = []
        for f in result["findings"][:limit]:
            nid = ids[f["subject"]]
            hits.append(
                {
                    "id": nid,
                    "label": mem.label(nid),
                    "type": mem.node(nid)["type"],
                    "why": "Ocelot " + f["kind"] + ": " + " → ".join(f["relations"]),
                    "finding": f["id"],
                }
            )
        return hits, {
            "engine": result["engine"],
            "request": result["request"],
            "profile": PIN,
            "status": "partial" if clipped else "assessed",
            "clipped": clipped or len(result["findings"]) > limit,
            "findings": result["findings"][:limit],
        }
    except Exception as exc:
        return [], {"status": "unavailable", "error": type(exc).__name__}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--scope")
    p.add_argument("--dump", type=Path)
    p.add_argument("--depth", type=int, choices=range(1, 7), default=2)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--watch", help="Persist an exact indexed file investigation and reassess on reingest"
    )
    mode.add_argument("--request", type=Path)
    mode.add_argument("--document", help="Extract explicit Policy, Setting and Proposal clauses")
    mode.add_argument(
        "--compare",
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        help="Compare two trusted assessment points using installed Ocelot seeds",
    )
    mode.add_argument("--point")
    mode.add_argument("--latest", action="store_true")
    p.add_argument("--expected")
    args = p.parse_args(argv)
    try:
        if args.watch:
            from ozagia.core.memory import DevMemory

            mem = DevMemory(
                args.dump or state_path(args.root, "graph.json"), root=args.root.resolve()
            )
            result = watch(mem, args.watch, args.depth)
        elif not args.scope:
            p.error("--scope is required for request and history operations")
        elif args.document:
            from ozagia.edit.representations import _read

            if args.scope.startswith("watch:"):
                raise ValueError("reserved investigation scope")
            src = _read(args.root.resolve(), args.document)
            graph, sources = sdk.document_request(args.document, src.raw)
            result = investigate(
                args.root, args.scope, graph, expected=args.expected, sources=sources
            )
        elif args.request:
            if args.scope.startswith("watch:"):
                raise ValueError("reserved investigation scope")
            if args.request.stat().st_size > 2097152:
                raise ValueError("request too large")
            result = investigate(
                args.root, args.scope, json.loads(args.request.read_bytes()), expected=args.expected
            )
        else:
            db = database_path(args.root)
            if not db.is_file() or db.is_symlink() or db.parent.is_symlink():
                raise ValueError("no local reasoning history")
            history = sdk.History(db, args.scope)
            if args.compare:
                from domains.ozma_reasoning import analogies

                records = [history.latest(point) for point in args.compare]
                if not all(
                    r and r["status"] == "assessed" and r["result"]["profile"] == PIN
                    for r in records
                ):
                    raise ValueError("expected two assessed points from this profile")
                result = analogies(*(r["result"] for r in records))
                result["parents"] = args.compare
                result["point"] = history.ledger.append(
                    history.scope,
                    "ocelot-analogy/1",
                    result,
                    parents=list(dict.fromkeys(args.compare)),
                )
            else:
                result = history.latest(args.point)
            if result is None:
                raise ValueError("unknown investigation or point")
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
