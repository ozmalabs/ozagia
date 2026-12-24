"""Read-only navigation over owner-authorized repo-map snapshots (no cache refresh)."""

from __future__ import annotations

import os
import re
import stat
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from difflib import unified_diff
from hashlib import sha256
from itertools import islice
from pathlib import Path
from typing import Any

from ozagia.core.symbol_graph import build_symbol_graph, resolve_symbol
from ozagia.index.tag_languages import extract_tags_status
from ozagia.native_code_capture import MAX_CAPTURE, read_activity

MAX_FILES = 512
MAX_TAGS = 12_000
MAX_TEXT = 128 * 1024
MAX_ROWS = 100


@dataclass(frozen=True)
class Snapshot:
    """Already scoped to one principal/project/revision, including event visibility."""

    files: Mapping[str, dict]  # repo_map tag cache entries
    read: Callable[[str], str | None]
    partial: bool = False
    events: tuple[tuple[int, str, str, str], ...] = ()  # cursor, symbol, worker, result
    cursor: int = 0  # immediately before the first expected event


def index_texts(texts: Mapping[str, str]) -> Snapshot:
    """Small in-memory fixture adapter; retain unparseable files for source browsing."""
    files = {}
    partial = len(texts) > MAX_FILES
    remaining = MAX_TAGS
    for path, text in islice(texts.items(), MAX_FILES):
        if len(text) > MAX_TEXT:
            partial = True
            continue
        tags, error = extract_tags_status(path, text)
        if len(tags or []) > remaining:
            tags = []
            partial = True
        remaining -= len(tags or [])
        partial |= error is not None
        files[path] = {"tags": tags or [], "sha256": sha256(text.encode()).hexdigest()}
    return Snapshot(files, texts.get, partial)


@dataclass(frozen=True)
class View:
    revision: str
    page: str = "files"  # files, symbols, source, diff, graph, definition, reference
    key: str = ""
    base: str = ""
    target: str = ""  # reference: key -> target
    query: str = ""
    direction: str = "impact"
    depth: int = 3
    budget: int = 50
    confidence: float = 0
    offset: int = 0
    focus: str = ""
    scroll: int = 0


def _row(key, label, detail):
    return {"id": key, "label": label, "detail": detail}


def _index(snapshot):
    # Never carry the host root or memo key across scopes. Limit resolver input too.
    files = {}
    remaining = MAX_TAGS
    partial = snapshot.partial or len(snapshot.files) > MAX_FILES
    for path, entry in islice(snapshot.files.items(), MAX_FILES):
        tags = entry.get("tags") or []
        if len(tags) > remaining or entry.get("tags") is None:
            partial = True
            continue
        files[path] = entry
        remaining -= len(tags)
    graph = build_symbol_graph({"files": files})
    stats = graph["stats"]
    return files, graph, bool(partial or stats["duplicate_defs"] or stats["unresolved"])


def _sites(files, graph, caller, target):
    """Candidate reference lines: the core collapses references per endpoint pair."""
    src, dst = graph["nodes"][caller], graph["nodes"][target]
    tags = files[src["file"]]["tags"]
    names = {dst["name"]}
    names.update(t["name"] for t in tags if t.get("kind") == "import"
                 and t.get("imported") == dst["name"])
    return sorted({t["line"] for t in tags if t.get("kind") == "ref"
                   and (t.get("scope") or "<module>") == src["qualname"]
                   and t.get("name") in names and t.get("line")})


def _walk(view, graph, snapshot):
    incoming = view.direction in ("impact", "callers", "references")
    depth = 1 if view.direction in ("callers", "callees", "references") else view.depth
    adj = defaultdict(list)
    for edge in graph["edges"]:
        a, b = edge["src"], edge["tgt"]
        if edge["confidence"] >= view.confidence and a in graph["nodes"] and b in graph["nodes"]:
            parent, child = (b, a) if incoming else (a, b)
            adj[parent].append((child, edge))
    paths = {view.key: [view.key]}
    queue = deque(paths)
    links = []
    limited = False
    while queue:
        parent = queue.popleft()
        for child, edge in adj[parent]:
            if len(links) >= view.budget * 2:
                limited = True
                queue.clear()
                break
            if len(paths[parent]) > depth:
                limited = True
                continue
            if child not in paths:
                if len(paths) >= view.budget:
                    limited = True
                    continue
                paths[child] = paths[parent] + [child]
                queue.append(child)
            links.append({"source": edge["src"], "target": edge["tgt"],
                          "kind": "references", "resolution": edge["resolution"],
                          "confidence": edge["confidence"], "count": edge["count"]})

    events = []
    gap = len(snapshot.events) > MAX_ROWS
    for expected, (seq, key, worker, result) in enumerate(
            snapshot.events[:MAX_ROWS], snapshot.cursor + 1):
        if seq != expected:
            gap = True
            break
        if key in paths:
            events.append(_row(str(seq), key, f"Observed · {worker}: {result}"))
    if gap:
        events.clear()
    related = defaultdict(list)
    for link in links:
        a, b = link["source"], link["target"]
        related[b if incoming else a].append(
            f"{'referenced by' if incoming else 'references'} {a if incoming else b}"
            f" ({link['resolution']}, {link['confidence']:.2f}, ×{link['count']})")
    for event in events:
        related[event["label"]].append(event["detail"])
    nodes, rows, tree = [], [], []
    for key, path in paths.items():
        node = graph["nodes"][key]
        detail = "; ".join([f"{node['file']}:{node['line']}", *related[key]])
        rows.append(_row(key, node["qualname"], detail))
        tree.append({**rows[-1], "level": len(path), "path": path,
                     "parent": path[-2] if len(path) > 1 else None})
        nodes.append({"id": key, "label": node["qualname"], "group": node["file"],
                      "kind": node["kind_detail"] or "symbol", "detail": detail})
    edges = [{k: e[k] for k in ("source", "target", "kind")} for e in links]
    return {"rows": rows, "tree": tree, "links": links, "studio": {"nodes": nodes, "edges": edges},
            "limited": limited, "timeline": events, "refresh_required": gap,
            "notice": "Syntactic references and observed results; causation unknown."}


def _lines(snapshot, path):
    if path not in snapshot.files:
        raise PermissionError
    try:
        text = snapshot.read(path)
    except PermissionError:
        raise
    except OSError:
        return None
    if text is None or len(text) > MAX_TEXT:
        return None
    if sha256(text.encode()).hexdigest() != snapshot.files[path].get("sha256"):
        return None
    return text.splitlines(keepends=True)


def _diff_targets(lines):
    """Map unified diff row numbers to selected-source lines, excluding removals."""
    current = 0
    for row, line in enumerate(lines, 1):
        if line.startswith("@@ "):
            current = int(re.search(r"\+(\d+)", line)[1])
        elif current and line.startswith((" ", "+")):
            yield row, current
            current += 1


def _render(view, owner, *, pinned_index=None, page_size=MAX_ROWS):
    snap = owner(view.revision)
    if snap is None:
        raise PermissionError
    files, graph, partial = pinned_index or _index(snap)
    result = {"revision": view.revision, "partial": partial,
              "scroll": view.scroll, "rows": [], "status": "ok"}
    key = view.key
    nodes = graph["nodes"]
    start = view.offset
    if view.page in ("files", "symbols"):
        items = files if view.page == "files" else nodes
        hits = sorted(k for k in items if view.query.casefold() in k.casefold())
        rows = []
        tree = []
        for k in hits[start:start + MAX_ROWS]:
            if view.page == "files":
                parts = k.split("/")
                rows.append(_row(k, parts[-1], k))
                tree.append({**rows[-1], "path": parts, "level": len(parts)})
            else:
                n = nodes[k]
                rows.append(_row(k, n["qualname"], f"{n['file']}:{n['line']}"))
        return dict(result, rows=rows, tree=tree, more=len(hits) > start + MAX_ROWS)
    if view.page in ("graph", "definition", "reference") and key not in nodes:
        raise PermissionError
    if view.page == "graph":
        return result | _walk(view, graph, snap)
    path = key
    if view.page in ("definition", "reference"):
        node = nodes[key]
        path = node["file"]
        first, last = node["line"], node["end_line"]
        if view.page == "reference":
            if view.target not in nodes or not any(
                    e["src"] == key and e["tgt"] == view.target for e in graph["edges"]):
                raise PermissionError
            sites = _sites(files, graph, key, view.target)
            if start >= len(sites):
                return dict(result, status="reference line unavailable")
            first = last = sites[start]
            result.update(candidate=True, more=start + 1 < len(sites))
            start = 0
        result.update(span=(path, first, last))
        start += first - 1
    lines = _lines(snap, path)
    if lines is None:
        return dict(result, status="stale or unavailable source")
    if view.page == "diff":
        base = owner(view.base)
        if base is None:
            raise PermissionError
        before = _lines(base, path)
        if before is None:
            return dict(result, status="stale or unavailable source")
        if max(len(before), len(lines)) > 2000:
            return dict(result, status="diff budget exceeded")
        lines = list(unified_diff(before, lines, view.base, view.revision))
        result.update(base=view.base, targets=dict(_diff_targets(lines)))
    elif view.page in ("definition", "reference"):
        lines = lines[:last]
    if view.page != "reference":
        result.update(more=len(lines) > start + page_size)
    result["rows"] = [_row(f"{path}:{i}", str(i), line)
                      for i, line in enumerate(lines[start:start + page_size], start + 1)]
    return result


class Navigator:
    """One host principal/project per instance. Owner reauthorizes on every render."""

    def __init__(self, owner: Callable[[str], Snapshot | None]):
        self._owner = owner
        self._history = deque(maxlen=32)
        self._saved = {}

    def open(self, view: View) -> dict[str, Any]:
        if (view.page not in ("files", "symbols", "source", "graph", "definition",
                              "reference", "diff") or not 1 <= view.budget <= MAX_ROWS
                or not 1 <= view.depth <= 8 or not 0 <= view.confidence <= 1
                or view.offset < 0 or view.direction not in (
                    "impact", "dependencies", "callers", "callees", "references")):
            raise ValueError("Invalid navigation request")
        self._history.append(view)
        return self.refresh()

    def refresh(self):
        if self._history:
            try:
                view = self._history[-1]
                result = _render(view, self._owner)
                result["focus"] = next((r["id"] for r in result["rows"]
                                        if r["id"] == view.focus), "")
                return result
            except PermissionError:
                self._history.clear()
                self._saved.clear()
        return {"status": "unavailable", "rows": []}

    def back(self):
        if len(self._history) > 1:
            self._history.pop()
        return self.refresh()

    def save(self, name):
        if not self._history or self._history[-1].page != "graph":
            raise ValueError("Open a graph first")
        if name not in self._saved and len(self._saved) >= 32:
            raise ValueError("Saved view limit reached")
        self._saved[name] = self._history[-1]

    def restore(self, name):
        if name not in self._saved:
            return {"status": "unavailable", "rows": []}
        return self.open(self._saved[name])


def _demo_snapshots():
    base = {"calc.py": "def price():\n    return 3\n",
            "tests/test_calc.py": "from calc import price\n\ndef test_price():\n    assert price() == 3\n"}
    head = index_texts({**base, "calc.py": "def price():\n    return 4\n"})
    events = ((1, "tests/test_calc.py::test_price", "fixture worker", "failed"),)
    return {"base": index_texts(base), "head": replace(head, events=events)}


def demo_workspace() -> Navigator:
    return Navigator(_demo_snapshots().get)


def demo_view() -> dict:
    graph = demo_workspace().open(View("head", "graph", "calc.py::price"))
    return {"title": "Code · price impact · observed links", "rows": graph["rows"]}


_PAGE = 40
_DIRECTIONS = ("impact", "dependencies", "callers", "callees", "references")


@contextmanager
def _selected_file(path):
    """Pin each directory before opening the next component relative to it."""
    path = Path(path)
    name = path.as_posix()
    if (path.anchor or not path.parts or ".." in path.parts or not name.strip() or not name.isprintable()
            or "\\" in name or ":" in name or os.open not in os.supports_dir_fd
            or not hasattr(os, "O_NOFOLLOW")):
        raise ValueError("provide relative regular files on a supported filesystem")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(".", flags | os.O_DIRECTORY)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("provide regular files")
        yield directory, path, info
    finally:
        os.close(directory)


def _read_selected(path, limit=MAX_TEXT):
    with _selected_file(path) as (directory, path, _):
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("provide regular files")
            data = stream.read(limit + 1)
            if len(data) > limit or b"\x00" in data:
                raise ValueError("expected bounded UTF-8 text")
            return path.as_posix(), data.decode("utf-8")


def local_controller(paths, symbol=None, direction="impact", *, baseline=None, recording=None):
    """Pin source and baseline; allow explicit refresh or opt-in recording checks."""
    if (isinstance(paths, (str, bytes)) or direction not in _DIRECTIONS
            or symbol is not None and (not isinstance(symbol, str) or "\x00" in symbol)):
        raise ValueError("invalid selection or direction")
    selected = list(islice(paths, MAX_FILES + 1))
    if not 0 < len(selected) <= MAX_FILES:
        raise ValueError("unsupported file count")
    try:
        texts = dict(_read_selected(path) for path in selected)
        snapshots = {"selected": index_texts(texts)}
        if baseline is not None:
            before = {name: _read_selected(Path(baseline) / name)[1] for name in texts}
            snapshots["base"] = Snapshot(
                {name: {"sha256": sha256(text.encode()).hexdigest()} for name, text in before.items()},
                before.get)
        load_activity = None
        if recording is not None:
            filename = Path(recording)
            directory = os.stat('.')
            last_check = None

            def stamp():
                if not os.path.samestat(directory, os.stat('.')):
                    raise ValueError('selection directory changed')
                with _selected_file(filename) as (_, _, info):
                    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

            def load_activity(*, polling=False):
                nonlocal last_check
                previous, last_check = last_check, None
                current = stamp()
                last_check = current
                if polling and current == previous:
                    return None
                # Cache even malformed exports until the writer changes them. Retry
                # transient I/O errors or a replacement during the read next tick.
                try:
                    text = _read_selected(filename, MAX_CAPTURE)[1]
                    if stamp() != current:
                        raise OSError('recording changed while reading')
                except OSError:
                    last_check = None
                    raise
                return read_activity(text)

        return _Controller(snapshots, "selected", symbol, direction, load_activity)
    except (OSError, UnicodeError) as exc:
        raise ValueError("expected readable relative UTF-8 regular files") from exc


def demo_controller(stack):
    """The in-memory demo needs no resources from the host's exit stack."""
    return _Controller(_demo_snapshots(), "head", "calc.py::price", "impact")


def _branches(tree):
    children = defaultdict(list)
    for row in tree:
        children[row["parent"]].append(row)

    def visit(parent, prefix):
        siblings = children[parent]
        for i, row in enumerate(siblings):
            last = i == len(siblings) - 1
            branch = prefix + ("└─ " if last else "├─ ") if parent else "● "
            yield row, branch
            indent = ("   " if last else "│  ") if parent else ""
            yield from visit(row["id"], prefix + indent)

    yield from visit(None, "")


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + "…"


class _Controller:
    """Disposable single-snapshot UI. Only current handles can select a new View."""

    def __init__(self, snapshots, revision, symbol, direction, load_activity=None):
        self.snapshots = snapshots
        self.load_activity = load_activity
        self.activity = load_activity() if load_activity else None
        self.activity_notice = 'Offline'
        self.activity_refused = False
        self.watching = False
        self.index = _index(snapshots[revision])
        self.files, self.graph, self.partial = self.index
        self.nodes = self.graph["nodes"]
        self.history = deque(maxlen=32)
        self.saved = []
        self.generation = 0
        initial = View(revision, "symbols", query=symbol or "", direction=direction)
        if symbol:
            matches = resolve_symbol(self.graph, symbol)
            if len(matches) == 1:
                initial = View(revision, "graph", matches[0], direction=direction)
        self._show(initial)

    def view(self):
        return self.current

    def submit(self, value):
        if (self.request.page != "search" or not isinstance(value, str) or len(value) > 1024
                or any(c in value for c in "\0\r\n")):
            raise ValueError("invalid symbol search")
        return self._show(replace(self.request, query=value.strip(), offset=0))

    def open(self, row_id):
        if row_id not in self.actions:
            raise ValueError("expired selection")
        target, paging, index = self.actions[row_id]
        if target is None:
            return self.current
        if target.page == 'toggle-watch':
            self.watching = not self.watching
            page = self._show(self.request)
            page['focus'] = page['rows'][-1]['id']
            return page
        if not paging:
            self.history.append((self.request, index))
        if target.page == 'refresh-activity':
            self._refresh_activity()
            target = View(target.revision, 'activity')
        if target.page == "save":
            if len(self.saved) < 32 and self.request not in self.saved:
                self.saved.append(self.request)
            target = View(target.revision, "saved")
        return self._show(target)

    def tick(self):
        """Host timer callback. Preserve handles on idle ticks and repeated refusals."""
        if not self.watching or self.request.page != 'activity':
            return None
        if not self._refresh_activity(polling=True):
            return None
        last = max(0, len(self.activity.samples) - 1) // _PAGE * _PAGE
        return self._show(replace(self.request, offset=min(self.request.offset, last)))

    def _refresh_activity(self, *, polling=False):
        try:
            fresh = self.load_activity(polling=polling)
            if fresh is None:
                return False
            reason = self.activity.conflict(fresh)
        except (ValueError, OSError):
            reason = 'invalid or unavailable recording'
        was_refused = self.activity_refused
        self.activity_refused = bool(reason)
        if reason:
            notice = f'Refresh refused: {reason} · cached'
        elif fresh != self.activity:
            self.activity = fresh
            self.activity_notice = 'Refreshed'
            return True
        elif polling and not was_refused:
            return False
        else:
            notice = 'Unchanged'
        changed = notice != self.activity_notice
        self.activity_notice = notice
        return changed

    def back(self):
        if not self.history:
            return None
        return self._show(*self.history.pop())

    def _add(self, label, detail, target=None, *, paging=False):
        index = len(self.actions)
        handle = f"c{self.generation}r{index}"
        self.actions[handle] = (target, paging, index)
        self.current["rows"].append(_row(handle, _clip(label, 512), _clip(detail, 8192)))

    def _pages(self, more, step=_PAGE):
        v = self.request
        if v.offset or more:
            self.current["title"] = f" · Page {v.offset // step + 1}"
        for enabled, label, delta in ((v.offset, "Previous page", -step), (more, "Next page", step)):
            if enabled:
                self._add(label, "", replace(v, offset=max(0, v.offset + delta)), paging=True)

    def _show(self, v, focus=None):
        self.generation += 1
        self.actions = {}
        self.previews = {}
        self.request = v
        self.current = {"rows": [], "show_details": v.page not in ("files", "symbols")}
        if v.page in ("graph", "edges", "workers"):
            title = self._graph(v)
        elif v.page in ("source", "definition", "reference", "diff"):
            title = self._code(v)
        else:
            title = self._browse(v)
            if v.page in ('files', 'symbols'):
                self.current['searchable'] = True
        suffix = " · Partial index" if self.partial else ""
        self.current["title"] = "Code · " + _clip(title, 880) + suffix + self.current.get("title", "")
        if not self.actions:
            self._add("No items", "Go back to choose another view.")
        if focus is not None and focus < len(self.actions):
            self.current["focus"] = self.current["rows"][focus]["id"]
        return self.current

    def _menu(self, v):
        if self.activity is not None:
            self._add("Worker timeline", f"{self.activity_notice} · r{self.activity.revision} · {self.activity.scope}"
                      " · project only, no symbol attribution",
                      View(v.revision, "activity"))
            self._add('Refresh worker timeline', 'Reread only the selected recording · source stays pinned',
                      View(v.revision, 'refresh-activity'))
        if "base" in self.snapshots and v.page != "changes":
            self._add("Changed files", "Compare selected files with base", View(v.revision, "changes"))
        for page in ("files", "symbols", "saved"):
            if page != v.page or v.key or v.query:
                self._add("Saved views" if page == "saved" else page.title(), "",
                          View(v.revision, page))
        if v.page != "symbols":
            self._search_action(v)

    def _search_action(self, v):
        path = v.key if v.page == "symbols" else ""
        self._add("Search symbols", path or "All indexed files",
                  View(v.revision, "search", path, direction=v.direction))

    def _browse(self, v):
        rev = v.revision
        if v.page == "activity":
            samples = self.activity.samples
            # The Qt host subpages long lists. Keep the latest sample in the
            # first group without changing the operator's chronological page.
            if self.watching and len(samples) > v.offset + 12:
                latest = samples[-1]
                self._add(f"Latest assignment · r{latest.revision} · {latest.worker} · {latest.worker_state}",
                          f"Assigned to {latest.attempt} · {latest.state} · journal sequence {latest.seq}",
                          View(rev, 'assignment', str(len(samples) - 1)))
            for i, sample in enumerate(samples[v.offset:v.offset + _PAGE], v.offset):
                self._add(f"r{sample.revision} · {sample.worker} · {sample.worker_state} · work {sample.work_state}",
                          f"Assigned to {sample.attempt} · {sample.state} · journal sequence {sample.seq}",
                          View(rev, "assignment", str(i)))
            self._pages(len(samples) > v.offset + _PAGE)
            if self.watching:
                self.current['watching'] = True
            self._add('Stop watching' if self.watching else 'Watch worker timeline',
                      'Check the selected recording while this timeline is open. In the terminal, press r.',
                      View(rev, 'toggle-watch'))
            status = self.activity_notice
            if self.watching:
                status = 'Watching' if status == 'Offline' else f'Watching · {status}'
            return (f"{status} worker samples through r{self.activity.revision} · "
                    f"{len(samples)} observed assignments · {self.activity.scope} · project only · causation unknown")
        if v.page == "assignment":
            sample = self.activity.samples[int(v.key)]
            self._add("Assigned", f"{sample.worker} → {sample.attempt} · {sample.state}")
            self._add("Attempt evidence", f"{sample.intent} → {sample.work} ({sample.work_state}) → {sample.attempt}")
            self._add("Snapshot", f"{self.activity.scope} · revision {sample.revision} · attempt seq {sample.seq}")
            return "Observed assignment · no symbol attribution"
        if v.page == "changes":
            base = self.snapshots["base"].files
            paths = sorted(k for k, entry in self.files.items() if entry["sha256"] != base[k]["sha256"])
            for path in paths[v.offset:v.offset + _PAGE]:
                self._add(path, "Diff", View(rev, "diff", path, base="base"))
            self._pages(len(paths) > v.offset + _PAGE)
            self._menu(v)
            return f"Changed files ({len(paths)}) · base → {rev}"
        if v.page == "saved":
            for graph in self.saved:
                self._add(f"{graph.direction.title()} · {graph.key}",
                          f"Page {graph.offset // _PAGE + 1} · confidence ≥ {graph.confidence:g}", graph)
            return f"Saved views · {len(self.saved)}/32"
        if v.page == "files":
            paths = sorted(self.files)
            for path in paths[v.offset:v.offset + _PAGE]:
                self._add(path, "Symbols and source", View(rev, "symbols", path))
            self._pages(len(paths) > v.offset + _PAGE)
            self._menu(v)
            return "Files"
        if v.page == "search":
            self.current["input"] = {"label": "Search symbols · file::name or fragment", "value": v.query}
            needle = v.query.casefold()
            keys = sorted(k for k, n in self.nodes.items()
                          if (not v.key or n["file"] == v.key) and needle in k.casefold())
            for k in keys[v.offset:v.offset + _PAGE]:
                self._add(k, self._snippet(k), View(rev, "graph", k, direction=v.direction))
            self._pages(len(keys) > v.offset + _PAGE)
            if v.query:
                self._add("Clear search", "Show all symbols in scope", replace(v, query="", offset=0), paging=True)
            return f"Search symbols ({len(keys)}) · {v.key or rev}"
        if v.page == "symbols":
            if v.key:
                self._sources(v, v.key)
            self._search_action(v)
            keys = resolve_symbol(self.graph, v.query) if v.query else sorted(
                k for k, n in self.nodes.items() if not v.key or n["file"] == v.key)
            for k in keys[v.offset:v.offset + _PAGE]:
                self._add(k, self._snippet(k), View(rev, "graph" if v.query else "symbol", k,
                                                   direction=v.direction))
            self._pages(len(keys) > v.offset + _PAGE)
            self._menu(v)
            return f"Symbols ({len(keys)}) · {v.key or v.query or rev}"
        path = self.nodes[v.key]["file"]
        self._add("Definition", self._snippet(v.key), View(rev, "definition", v.key))
        if v.target:
            a, b = (v.key, v.target) if v.direction in ("impact", "callers", "references") else (v.target, v.key)
            self._add("Edge evidence", f"{a} → {b}", View(rev, "reference", a, target=b))
        for direction in _DIRECTIONS:
            self._add(direction.title(), "Syntactic references", View(rev, "graph", v.key, direction=direction))
        self._sources(v, path)
        self._add("File symbols", path, View(rev, "symbols", path))
        self._menu(v)
        return v.key

    def _sources(self, v, path):
        self._add("Source", path, View(v.revision, "source", path))
        if "base" in self.snapshots:
            self._add("Diff", f"base → {v.revision} · {path}", View(v.revision, "diff", path, base="base"))

    def _snippet(self, key):
        node = self.nodes[key]
        path, line = node["file"], node["line"]
        if path not in self.previews:
            self.previews[path] = _lines(self.snapshots[self.request.revision], path)
        lines = self.previews[path]
        return f"{path}:{line}\n" + (lines[line - 1][:1024] if lines and 0 < line <= len(lines) else "")

    def _graph(self, v):
        data = _walk(v, self.graph, self.snapshots[v.revision])
        title = f"{v.direction.title()} · {_clip(v.key, 640)}"
        if v.confidence:
            title += f" · Confidence ≥ {v.confidence:g}"
        if data["limited"]:
            title += " · Traversal limited"
        if v.budget > 50:
            title += f" · {len(data['tree'])} nodes · {len(data['links'])} edges"
        if data["refresh_required"]:
            title += " · Worker feed gap"
        if v.page == "edges":
            links = data["links"]
            for link in links[v.offset:v.offset + _PAGE]:
                a, b = link["source"], link["target"]
                self._add(f"{a} → {b}", f"{link['resolution']} · {link['confidence']:.2f} · ×{link['count']}",
                          View(v.revision, "reference", a, target=b))
            self._pages(len(links) > v.offset + _PAGE)
            return "Edge evidence · " + title
        if v.page == "workers":
            events = data["timeline"]
            for event in events[v.offset:v.offset + _PAGE]:
                self._add(event["label"], event["detail"], View(v.revision, "symbol", event["label"]))
            self._pages(len(events) > v.offset + _PAGE)
            return "Worker observations · causation unknown · " + title
        self.current['layout'] = 'graph'
        nodes = {}
        for row, prefix in islice(_branches(data["tree"]), v.offset, v.offset + _PAGE):
            key = row["id"]
            detail = self._snippet(key).rstrip() + "\n" + row["detail"]
            if row["parent"]:
                detail = " / ".join(row["path"]) + "\n" + detail
            self._add(prefix + key, detail, View(v.revision, "symbol", key, target=row["parent"] or "",
                                                 direction=v.direction))
            nodes[key] = self.current['rows'][-1]
            nodes[key].update(level=len(row['path']) - 1, links=[])
        for edge in data['links']:
            source, target = edge['source'], edge['target']
            if source in nodes and target in nodes:
                nodes[source]['links'].append(nodes[target]['id'])
        self._pages(len(data["tree"]) > v.offset + _PAGE)
        if data["limited"] and v.budget < 1000:
            budget = min(v.budget * 5, 1000)
            self._add("Expand graph", f"Up to {budget} nodes · depth 8 for impact/dependencies",
                      replace(v, budget=budget, depth=8, offset=0))
        self._add("Edge evidence", data["notice"], replace(v, page="edges", offset=0))
        if data["timeline"]:
            self._add("Worker timeline", data["notice"], replace(v, page="workers", offset=0))
        for direction in _DIRECTIONS:
            if direction != v.direction:
                self._add(direction.title(), v.key, replace(v, direction=direction, offset=0))
        self._add("All confidences" if v.confidence else "Confidence ≥ 0.9", "Filter references",
                  replace(v, confidence=0 if v.confidence else .9, offset=0))
        if len(self.saved) < 32:
            self._add("Save view", "In memory for this session", replace(v, page="save"))
        self._menu(v)
        return title

    def _code(self, v):
        data = _render(v, self.snapshots.get, pinned_index=self.index, page_size=_PAGE)
        self.current["layout"] = "diff" if v.page == "diff" else "code"
        path = data["span"][0] if "span" in data else v.key
        title = f"{v.page.title()} · {v.key}"
        if v.page == "reference":
            title = f"Candidate reference · {v.key} → {v.target}"
        if data["status"] != "ok":
            return title + " · " + data["status"]
        definitions = {}
        if v.page != "diff":
            for key, node in self.nodes.items():
                if node["file"] == path and node["qualname"] != "<module>":
                    definitions.setdefault(node["line"], key)
        for line in data["rows"]:
            number = int(line["label"])
            symbol = definitions.get(number)
            target = View(v.revision, "symbol", symbol) if symbol else View(v.revision, "symbols", path)
            if number in data.get("targets", {}):
                selected = data["targets"][number]
                target = View(v.revision, "source", path, offset=(selected - 1) // _PAGE * _PAGE,
                              focus=f"{path}:{selected}")
            self._add(line["label"], line["detail"], target)
            if line["id"] == v.focus:
                self.current["focus"] = self.current["rows"][-1]["id"]
        if not data["rows"]:
            self._add("No changes" if v.page == "diff" else "Empty source", path)
        self._pages(data.get("more"), 1 if v.page == "reference" else _PAGE)
        if v.page == "reference":
            line = data["span"][1]
            self._add("Source context", f"{path}:{line}", View(v.revision, "source", path,
                      offset=(line - 1) // _PAGE * _PAGE, focus=f"{path}:{line}"))
            self._add("Caller", v.key, View(v.revision, "symbol", v.key))
            self._add("Target", v.target, View(v.revision, "symbol", v.target))
        self._add("File symbols", path, View(v.revision, "symbols", path))
        return title
