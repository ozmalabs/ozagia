"""Read-only listing and bounded reads of recorded investigations.

An investigation is one JSON file, ``<research>/<id>.json``, written by
:class:`ozagia.research.graph.ResearchGraph`. Each registered project has two
folders, both given by :func:`location`:

- the research folder. For the owner's repository this is the state directory
  (``OZAGIA_STATE_DIR`` applies here and only here). Every other project uses
  its own ``<root>/.ozagia/research``, the same rule the console applies to
  outcome journals, so an absolute override cannot alias two projects.
- the legacy folder ``var/ocelot_research`` in the repository. The research
  folder wins when both hold the same id.

Every read goes through :func:`load` or :func:`summarise`, which check each
path component with ``O_NOFOLLOW`` from its parent's descriptor, open the file
once, ``fstat`` that descriptor, read at most :data:`MAX_INVESTIGATION_BYTES`
from it and parse what was read. A symlink anywhere on the path makes that
folder or file unavailable. A malformed graph, whatever exception its parse or
validation raises, is reported as ``invalid_graph`` for that investigation only.

Nothing here writes, fetches or assesses truth. Open contradiction conditions
are derived from recorded fields only; see :func:`open_conditions`.
"""
from __future__ import annotations

import errno
import json
import os
import re
import stat
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ozagia.config import STATE_DIRNAME, state_path
from ozagia.research.graph import LEGACY_GRAPH_DIR, ResearchGraph

SCHEMA = "ozagia.research.investigations.v1"
MAX_INVESTIGATION_BYTES = 16 * 1024 * 1024
MAX_INVESTIGATIONS = 500
# Conditions are capped per kind: a long list of one kind never hides the other.
MAX_CONDITIONS = 200
MAX_SKIPPED = 20
MAX_SUMMARIES = 512
MAX_GRAPHS = 8
MAX_GRAPH_BYTES = 64 * 1024 * 1024
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_QUESTION_CHARS = 500
_LABEL_CHARS = 200
_KIND_ORDER = {"contradiction": 0, "claim": 1}

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class InvestigationError(ValueError):
    """An investigation that cannot be listed or read; ``code`` says why.

    Codes: ``invalid_id``, ``not_found``, ``not_regular`` (a symlink or other
    non-file), ``too_large``, ``unreadable`` (an OS error or a file that
    changed while it was read) and ``invalid_graph`` (it does not parse or
    validate, or its id does not match its file name).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Location:
    """The folders that hold one registered project's investigations."""

    root: Path
    research: Path

    @property
    def legacy(self) -> Path:
        return self.root / LEGACY_GRAPH_DIR

    @property
    def cache(self) -> Path:
        return self.research / "cache"


def location(root: str | Path, *, owner_root: str | Path | None = None) -> Location:
    """The folders of one registration, with the console's owner rule.

    ``owner_root`` is the console's own repository. Only that project takes
    ``OZAGIA_STATE_DIR``; every other project, and every caller that passes no
    owner, uses ``<root>/.ozagia/research``.
    """
    project = Path(root).expanduser().resolve()
    if owner_root is not None and project == Path(owner_root).expanduser().resolve():
        research = state_path(project, "research")
    else:
        research = project / STATE_DIRNAME / "research"
    return Location(project, research)


def valid_id(investigation_id: Any) -> bool:
    return isinstance(investigation_id, str) and bool(_ID_RE.fullmatch(investigation_id))


# --------------------------------------------------------------------------- #
# checked file access
# --------------------------------------------------------------------------- #
def _open_directory(path: Path) -> int | None:
    """A descriptor for ``path`` reached through plain directories only.

    Each component is opened with ``O_NOFOLLOW`` from its parent's descriptor.
    A missing folder, a non-directory or a symlink anywhere on the way gives None.
    """
    fd = os.open("/", _DIR_FLAGS)
    for part in Path(path).parts[1:]:
        try:
            child = os.open(part, _DIR_FLAGS, dir_fd=fd)
        except OSError:
            os.close(fd)
            return None
        os.close(fd)
        fd = child
    return fd


def _open_file(loc: Location, investigation_id: str) -> tuple[int, Path]:
    """Open the file an id refers to. The research folder wins over the legacy one."""
    if not valid_id(investigation_id):
        raise InvestigationError("invalid_id", "investigation id is invalid")
    name = f"{investigation_id}.json"
    for directory in (loc.research, loc.legacy):
        dirfd = _open_directory(directory)
        if dirfd is None:
            continue
        try:
            fd = os.open(name, _FILE_FLAGS, dir_fd=dirfd)
        except FileNotFoundError:
            continue
        except OSError as exc:
            # ELOOP is a symbolic link; ENOTDIR and friends are not a plain file.
            code = "not_regular" if exc.errno in (errno.ELOOP, errno.ENOTDIR) else "unreadable"
            raise InvestigationError(code, f"cannot open investigation: {exc.strerror}") from exc
        finally:
            os.close(dirfd)
        return fd, directory / name
    raise InvestigationError("not_found", f"investigation not found: {investigation_id}")


def _signature(info: os.stat_result) -> tuple[int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _stat_checked(fd: int) -> os.stat_result:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise InvestigationError("not_regular", "investigation is not a regular file")
    if info.st_size > MAX_INVESTIGATION_BYTES:
        raise InvestigationError("too_large", "investigation exceeds the size limit")
    return info


def _read_capped(fd: int) -> bytes:
    limit = MAX_INVESTIGATION_BYTES + 1
    chunks: list[bytes] = []
    total = 0
    while total < limit:
        chunk = os.read(fd, min(1 << 20, limit - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > MAX_INVESTIGATION_BYTES:
        raise InvestigationError("too_large", "investigation exceeds the size limit")
    return b"".join(chunks)


def _validated(investigation_id: str, raw: bytes, path: Path) -> dict[str, Any]:
    """Parse and validate what was read. Any failure is this investigation's invalid_graph."""
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or data.get("investigation_id") != investigation_id:
            raise InvestigationError("invalid_graph", "investigation id does not match its file")
        ResearchGraph(data, path)  # validates; keeps `data` as its state without copying
    except InvestigationError:
        raise
    except Exception as exc:  # any parse or validation failure fails closed for this file
        raise InvestigationError(
            "invalid_graph", f"investigation does not validate ({exc.__class__.__name__})") from exc
    return data


class _Lru:
    """An LRU of values by path, bounded by entry count and optionally by bytes."""

    def __init__(self, max_entries: int, max_bytes: int | None = None) -> None:
        self._items: OrderedDict[str, tuple[Any, Any, int]] = OrderedDict()
        self._bytes = 0
        self._max_entries = max_entries
        self._max_bytes = max_bytes

    def get(self, key: str, signature: Any) -> Any:
        item = self._items.get(key)
        if item is None or item[0] != signature:
            return None
        self._items.move_to_end(key)
        return item[1]

    def put(self, key: str, signature: Any, value: Any, size: int = 0) -> None:
        self._discard(key)
        if self._max_bytes is not None and size > self._max_bytes:
            return
        self._items[key] = (signature, value, size)
        self._bytes += size
        while len(self._items) > self._max_entries or (
                self._max_bytes is not None and self._bytes > self._max_bytes):
            _, (_, _, dropped) = self._items.popitem(last=False)
            self._bytes -= dropped

    def _discard(self, key: str) -> None:
        item = self._items.pop(key, None)
        if item is not None:
            self._bytes -= item[2]

    def clear(self) -> None:
        self._items.clear()
        self._bytes = 0


_lock = threading.Lock()
_graphs = _Lru(MAX_GRAPHS, MAX_GRAPH_BYTES)
_summaries = _Lru(MAX_SUMMARIES)


def _graph_state(fd: int, investigation_id: str, path: Path,
                 info: os.stat_result) -> dict[str, Any]:
    """The validated state of the open file, parsed once per stat signature.

    The bytes come from ``fd``, the descriptor that was checked. The file is
    stat'ed again after the read; a change in between is refused.
    """
    key = str(path)
    signature = _signature(info)
    with _lock:
        cached = _graphs.get(key, signature)
    if cached is not None:
        return cached
    raw = _read_capped(fd)
    if _signature(os.fstat(fd)) != signature:
        raise InvestigationError("unreadable", "investigation changed while it was read")
    data = _validated(investigation_id, raw, path)
    with _lock:
        _graphs.put(key, signature, data, len(raw))
    return data


@dataclass(frozen=True)
class Loaded:
    """One investigation's validated state, as read from the checked file."""

    investigation_id: str
    relative: str
    state: dict[str, Any]
    info: os.stat_result


def _relative(loc: Location, path: Path) -> str:
    """The file's path for display: relative to the project, or the state folder's name."""
    try:
        return path.relative_to(loc.root).as_posix()
    except ValueError:
        return f"{path.parent.name}/{path.name}"


def load(loc: Location, investigation_id: str) -> Loaded:
    """Read one investigation through the checked path. The state is shared: treat it as read-only."""
    fd, path = _open_file(loc, investigation_id)
    try:
        info = _stat_checked(fd)
        state = _graph_state(fd, investigation_id, path, info)
    finally:
        os.close(fd)
    return Loaded(investigation_id, _relative(loc, path), state, info)


# --------------------------------------------------------------------------- #
# summaries and conditions
# --------------------------------------------------------------------------- #
def _iso_ms(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return int(parsed.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _label(node: dict[str, Any] | None, fallback: str) -> str:
    if node is None:
        return fallback
    for key in ("wording", "title", "name", "question", "summary", "text"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:_LABEL_CHARS]
    return fallback


def _status_marks(data: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    """The event that last changed each node's status value, as (event id, time).

    An event that sets a status to the value the node already has does not move
    the mark, so an unchanged amendment keeps the same condition id.
    """
    marks: dict[str, tuple[str, str | None]] = {}
    current: dict[str, Any] = {}
    for event in data.get("events", []):
        if not isinstance(event, dict):
            continue
        if event.get("type") == "node_recorded":
            node = event.get("node")
            if not (isinstance(node, dict) and "status" in node and isinstance(node.get("id"), str)):
                continue
            node_id, value = node["id"], node["status"]
        elif event.get("type") == "node_amended":
            fields = event.get("fields")
            node_id = event.get("node_id")
            if not (isinstance(fields, dict) and "status" in fields and isinstance(node_id, str)):
                continue
            value = fields["status"]
        else:
            continue
        if node_id in current and current[node_id] == value:
            continue
        current[node_id] = value
        marks[node_id] = (str(event.get("id")), event.get("at"))
    return marks


def open_conditions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Recorded contradictions still awaiting a decision, and contradicted claims.

    Rule, in full:

    - A ``Contradiction`` node with status ``candidate`` is open. A reviewer
      records ``confirmed`` or ``dismissed`` by amending that node's status, and
      either one closes the review.
    - A ``Claim`` with status ``contradicted`` is open until someone changes
      its status (for example to ``superseded`` or ``supported_within_scope``).
      Its condition is identified by the event that last changed the status
      value, so a later contradiction after a clear is a new occurrence, and an
      amendment that repeats the current status is not.

    Automatic candidates from :func:`ozagia.research.contradiction.find_contradictions`
    are not conditions: they are not recorded by a person.
    """
    nodes = {str(node["id"]): node for node in data.get("nodes", [])
             if isinstance(node, dict) and isinstance(node.get("id"), str)}
    marks = _status_marks(data)
    out: list[dict[str, Any]] = []
    for node_id, node in nodes.items():
        kind = node.get("type")
        status = node.get("status")
        if kind == "Contradiction" and status == "candidate":
            claims = [str(node.get(field)) for field in ("claim_a_id", "claim_b_id")
                      if isinstance(node.get(field), str)]
            labels = [_label(nodes.get(claim), claim) for claim in claims]
            label = "Contradiction to review: " + " vs ".join(labels) if labels else "Contradiction to review"
            condition_kind = "contradiction"
        elif kind == "Claim" and status == "contradicted":
            claims = [node_id]
            label = "Contradicted claim: " + _label(node, node_id)
            condition_kind = "claim"
        else:
            continue
        mark_event, mark_time = marks.get(node_id, ("unrecorded", None))
        since = _iso_ms(mark_time) or _iso_ms(node.get("created_at"))
        out.append({
            "kind": condition_kind,
            "node_id": node_id,
            "claim_ids": claims,
            "marker": mark_event,
            "label": label[:_LABEL_CHARS * 2],
            "since": since,
        })
    out.sort(key=lambda item: (_KIND_ORDER[item["kind"]], item["node_id"]))
    return out


def _question(data: dict[str, Any]) -> str | None:
    for node in data.get("nodes", []):
        if isinstance(node, dict) and node.get("type") == "Question":
            wording = node.get("wording")
            if isinstance(wording, str) and wording.strip():
                return " ".join(wording.split())[:_QUESTION_CHARS]
    return None


def _cap_conditions(conditions: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Keep up to MAX_CONDITIONS of each kind, contradictions first."""
    contradictions = [c for c in conditions if c["kind"] == "contradiction"]
    claims = [c for c in conditions if c["kind"] == "claim"]
    kept = contradictions[:MAX_CONDITIONS] + claims[:MAX_CONDITIONS]
    return kept, len(contradictions) > MAX_CONDITIONS or len(claims) > MAX_CONDITIONS


def _summary(investigation_id: str, data: dict[str, Any], info: os.stat_result) -> dict[str, Any]:
    by_type = Counter(str(node.get("type")) for node in data["nodes"])
    events = data.get("events") or []
    last = events[-1].get("at") if events and isinstance(events[-1], dict) else None
    conditions = open_conditions(data)
    kept, truncated = _cap_conditions(conditions)
    return {
        "investigation_id": investigation_id,
        "question": _question(data),
        "mode": data.get("mode"),
        "created_at": data.get("created_at"),
        "last_event_at": last,
        "file_modified_ms": int(info.st_mtime * 1000),
        "bytes": int(info.st_size),
        "counts": {
            "references": by_type.get("Reference", 0),
            "sources": by_type.get("Source", 0),
            "claims": by_type.get("Claim", 0),
            "evidence": by_type.get("Evidence", 0),
            "contradictions": by_type.get("Contradiction", 0),
            "open_contradictions": sum(1 for c in conditions if c["kind"] == "contradiction"),
            "contradicted_claims": sum(1 for c in conditions if c["kind"] == "claim"),
        },
        "conditions": kept,
        "conditions_truncated": truncated,
    }


def summarise(loc: Location, investigation_id: str) -> dict[str, Any]:
    """The summary of one investigation, cached by the checked file's stat signature."""
    fd, path = _open_file(loc, investigation_id)
    try:
        info = _stat_checked(fd)
        key = str(path)
        signature = _signature(info)
        with _lock:
            cached = _summaries.get(key, signature)
        if cached is not None:
            return cached
        data = _graph_state(fd, investigation_id, path, info)
    finally:
        os.close(fd)
    summary = _summary(investigation_id, data, info)
    with _lock:
        _summaries.put(key, signature, summary)
    return summary


def clear_cache() -> None:
    with _lock:
        _summaries.clear()
        _graphs.clear()


def describe(loc: Location, investigation_id: str) -> dict[str, Any]:
    """One investigation's summary, or an InvestigationError the caller can show."""
    return summarise(loc, investigation_id)


def _candidates(loc: Location) -> tuple[list[str], list[dict[str, str]]]:
    """Investigation ids in either folder, and refused entries. The research folder wins by id."""
    ids: set[str] = set()
    seen: set[str] = set()
    refused: list[dict[str, str]] = []
    for directory in (loc.research, loc.legacy):
        dirfd = _open_directory(directory)
        if dirfd is None:
            continue
        try:
            for name in sorted(os.listdir(dirfd)):
                if not name.endswith(".json"):
                    continue
                investigation_id = name[: -len(".json")]
                if not valid_id(investigation_id) or investigation_id in seen:
                    continue
                try:
                    mode = os.stat(name, dir_fd=dirfd, follow_symlinks=False).st_mode
                except FileNotFoundError:
                    continue  # removed since the listing; a legacy copy is still read
                seen.add(investigation_id)
                if not stat.S_ISREG(mode):
                    refused.append({"investigation_id": investigation_id, "reason": "not_regular"})
                    continue
                ids.add(investigation_id)
        except OSError:
            pass
        finally:
            os.close(dirfd)
    return sorted(ids), refused


def list_project(loc: Location) -> dict[str, Any]:
    """Every readable investigation of one project, bounded and sorted by id."""
    candidates, refused = _candidates(loc)
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = list(refused)
    for investigation_id in candidates[:MAX_INVESTIGATIONS]:
        try:
            summary = summarise(loc, investigation_id)
        except InvestigationError as exc:
            skipped.append({"investigation_id": investigation_id, "reason": exc.code})
            continue
        items.append({key: value for key, value in summary.items()
                      if key not in ("conditions", "conditions_truncated")})
    return {
        "schema": SCHEMA,
        "investigations": items,
        "truncated": len(candidates) > MAX_INVESTIGATIONS,
        "limit": MAX_INVESTIGATIONS,
        "skipped": skipped[:MAX_SKIPPED],
        "skipped_count": len(skipped),
    }


__all__ = [
    "MAX_INVESTIGATIONS",
    "MAX_INVESTIGATION_BYTES",
    "InvestigationError",
    "Loaded",
    "Location",
    "describe",
    "list_project",
    "load",
    "location",
    "open_conditions",
    "summarise",
    "valid_id",
]
