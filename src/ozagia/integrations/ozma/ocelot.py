"""Ozagia graph projection, bounded context selection and Ocelot transport."""

import argparse
import json
from pathlib import Path
from itertools import islice

from ozagia.config import state_path
from ._delta import reasoning as sdk

REVISION = "c59ba58e5181180af07fded9919205541bd6b81e"
PIN = "bf2713ab03af8af83fcab7cc9e226c725cb62604499e0978cca73635a3ec45d1"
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


def investigate(root, scope, graph, *, expected=None):
    database = database_path(root)
    if database.is_symlink() or database.parent.is_symlink():
        raise ValueError("linked reasoning state")
    database.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    return sdk.History(database, scope).run(ENGINE, graph, expected=expected)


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
            result = sdk.History(db, args.scope).latest(args.point)
            if result is None:
                raise ValueError("unknown investigation or point")
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
