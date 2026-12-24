"""Offline subset of Studio documents: one owner-exported project feed."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import quote

MAX_CAPTURE = 10 * 1024 * 1024
_RELATIONS = {"contains": ("intent", "work"), "depends": ("work", "work"),
              "attempt": ("work", "attempt"), "assigned": ("worker", "attempt")}


@dataclass(frozen=True)
class Assignment:
    revision: int
    worker: str
    attempt: str
    state: str
    seq: int
    work: str
    intent: str
    worker_state: str
    work_state: str


@dataclass(frozen=True)
class Activity:
    scope: str
    samples: tuple[Assignment, ...]
    frames: tuple[tuple[int, bytes], ...]  # revision and graph digest, even without assignments

    @property
    def revision(self):
        return self.frames[-1][0]

    def conflict(self, fresh: Activity) -> str:
        if fresh.scope != self.scope:
            return 'project, generation or source mismatch'
        if fresh.revision < self.revision:
            return 'revision rollback'
        known = dict(self.frames)
        cursor = self.revision
        for rev, digest in fresh.frames:
            if rev <= self.revision:
                if known.get(rev) != digest:
                    return 'conflicting history'
            elif rev != cursor + 1:
                return 'revision gap'
            else:
                cursor = rev
        return ''


def _require(ok):
    if not ok:
        raise ValueError("invalid Studio capture")


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _number(n):
    _require(type(n) is int and 0 <= n < 2**53)
    return n


def _edge(edge):
    _require(set(edge) == {"source", "target", "kind"})
    return edge["source"], edge["target"], edge["kind"]


def _graph_digest(graph, cache):
    # Deltas reuse unchanged objects. Hash large labels/details only once per object.
    current = {}
    digest = sha256()
    for field in ('nodes', 'edges'):
        digest.update(field.encode())
        for item in graph[field]:
            key = id(item)
            if key in cache:
                _, fingerprint = cache[key]
            else:
                fingerprint = sha256(json.dumps(item, sort_keys=True, allow_nan=False).encode()).digest()
            current[key] = (item, fingerprint)  # keep object alive while its id is in use
            digest.update(fingerprint)
    return digest.digest(), current


def _patch(previous, delta):
    aperture = previous["aperture"]
    _require(set(delta) == {"source", "apertureId", "scope", "generation", "baseRevision", "revision",
                            "upsertNodes", "removeNodeIds", "addEdges", "removeEdges"})
    _require(delta["source"] == previous["source"] and delta["apertureId"] == aperture["id"]
             and delta["scope"] == aperture["scope"] and _number(delta["generation"]) == aperture["generation"]
             and _number(delta["baseRevision"]) == previous["revision"] < _number(delta["revision"]))
    graph = previous["graph"]
    nodes = {node["id"]: node for node in graph["nodes"]}
    edges = {_edge(e): e for e in graph["edges"]}
    for field in ("upsertNodes", "removeNodeIds", "addEdges", "removeEdges"):
        _require(isinstance(delta[field], list))
    for key in delta["removeNodeIds"]:
        del nodes[key]
    seen = set(delta["removeNodeIds"])
    for node in delta["upsertNodes"]:
        _require(node["id"] not in seen)
        seen.add(node["id"])
        nodes[node["id"]] = node
    for edge in delta["removeEdges"]:
        del edges[_edge(edge)]
    for edge in delta["addEdges"]:
        key = _edge(edge)
        _require(key not in edges)
        edges[key] = edge
    return dict(previous, revision=delta["revision"], graph={"nodes": list(nodes.values()),
                                                           "edges": list(edges.values())})


def _frames(text):
    try:
        doc = json.loads(text, object_pairs_hook=_unique)
    except json.JSONDecodeError:
        items = [json.loads(line, object_pairs_hook=_unique) for line in text.split("\n") if line.strip()]
    else:
        if "schema" in doc:
            _require(set(doc) == {"schema", "frames"} and doc["schema"] == "ozma.graph-recording/v1")
            _require(isinstance(doc["frames"], list))
            for frame in doc["frames"]:
                _require(set(frame) == {"at", "snapshot"})
                yield _number(frame["at"]), frame["snapshot"]
            return
        items = [doc]
    if items and "at" in items[0]:
        previous = None
        for item in items:
            if previous is None:
                _require(set(item) == {"at", "snapshot"})
                previous = item["snapshot"]
            else:
                _require(set(item) == {"at", "delta"})
                previous = _patch(previous, item["delta"])
            yield _number(item["at"]), previous
    else:
        yield from enumerate(items)  # publisher snapshot or complete-snapshot .history


def _samples(graph, project, revision, web):
    nodes, parents, assignments, ids = {}, {}, [], {}
    encoded = quote(project, safe='')
    root = f'project:{encoded}:{encoded}'
    for node in graph["nodes"]:
        key, kind = node["id"], node["kind"]
        _require(kind in ("worker", "attempt", "intent", "work", "project") and node["group"] == project
                 and key not in nodes
                 and isinstance(node["label"], str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", node["state"]))
        if web:
            _require(len(key) <= 2048 and re.fullmatch(rf"{kind}:{re.escape(encoded)}:[^:\s]+", key)
                     and key.isprintable())
            if kind == 'project':
                _require(key == root and node['state'] != 'unavailable')
            ids[key] = f"{kind}:{sha256(key.encode()).hexdigest()[:24]}"
        else:
            _require(kind != 'project' and re.fullmatch(kind + r":[0-9a-f]{24}", key))
            ids[key] = key
        _require(set(node) <= {"id", "kind", "group", "state", "seq", "metrics", "resources", "label", "detail"})
        if "seq" in node or kind in ("attempt", "worker"):
            _number(node["seq"])
        if "detail" in node:
            _require(isinstance(node["detail"], str))
        if "metrics" in node:
            m = node["metrics"]
            _require(kind == "worker" and set(m) == {"running", "queued", "attempts"}
                     and _number(m["running"]) + _number(m["queued"]) <= _number(m["attempts"]))
        if "resources" in node:
            r = node["resources"]
            _require(kind == "worker" and set(r) == {"thread_cpu_ns", "process_peak_rss_bytes",
                     "gpu_memory_bytes", "input_tokens", "output_tokens"})
            for value in r.values():
                if value is not None:
                    _number(value)
        nodes[key] = node
    seen = set()
    assigned = set()
    for edge in graph["edges"]:
        a, b, kind = key = _edge(edge)
        relation = (nodes[a]["kind"], nodes[b]["kind"])
        _require(key not in seen and (relation == _RELATIONS[kind] or
                 (kind == 'contains' and relation == ('project', 'intent'))))
        seen.add(key)
        if kind == "assigned":
            _require(b not in assigned)
            assigned.add(b)
            assignments.append((a, b))
        elif kind != "depends":
            _require(b not in parents)
            parents[b] = a
    if web:
        _require(root in nodes)
    for key, node in nodes.items():
        if node['kind'] in ('work', 'attempt') or (web and node['kind'] == 'intent'):
            _require(key in parents)
    for worker, attempt in sorted(assignments, key=lambda pair: nodes[pair[1]]["seq"]):
        work = parents[attempt]
        yield Assignment(revision, ids[worker], ids[attempt], nodes[attempt]["state"], nodes[attempt]["seq"],
                         ids[work], ids[parents[work]], nodes[worker]['state'], nodes[work]['state'])


def read_activity(text: str) -> Activity:
    """Validate the entire capture before exposing any assignment. Never project labels/details."""
    samples = []
    frames = []
    cache = {}
    previous = None
    expanded = 0
    last_at = -1
    try:
        for i, (at, snapshot) in enumerate(_frames(text)):
            _require(i < 10_000 and at >= last_at)
            last_at = at
            _require(set(snapshot) == {"source", "revision", "aperture", "graph"}
                     and snapshot["source"] in ("ozagia.local", "ozagia.projects"))
            aperture = snapshot["aperture"]
            web = snapshot['source'] == 'ozagia.projects'
            project = aperture['scope' if web else 'id']
            _require(aperture['id'] == 'current-work' if web else aperture['scope'] == 'linked-current-work')
            _require(set(aperture) == {"id", "scope", "generation", "stale", "omittedNodes", "omittedEdges"}
                     and aperture["stale"] is False
                     and re.fullmatch(r"project:[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", project))
            for field in ("omittedNodes", "omittedEdges"):
                if aperture[field] is not None:
                    _require(_number(aperture[field]) == 0)
            generation = _number(aperture["generation"])
            rev = _number(snapshot["revision"])
            if previous is not None:
                _require(aperture == previous["aperture"] and rev > previous["revision"])
            graph = snapshot["graph"]
            _require(set(graph) == {"nodes", "edges"} and all(isinstance(v, list) for v in graph.values()))
            expanded += len(graph["nodes"]) + len(graph["edges"])
            _require(expanded <= 500_000)
            samples.extend(_samples(graph, project[8:], rev, web))
            digest, cache = _graph_digest(graph, cache)
            frames.append((rev, digest))
            previous = snapshot
        _require(previous is not None)
        return Activity(f"{project} · generation {generation} · {snapshot['source']}", tuple(samples), tuple(frames))
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        raise ValueError("invalid or unsupported scoped Studio capture") from None
