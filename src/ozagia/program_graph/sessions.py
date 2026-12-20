"""Optimistic sessions for the standalone graph-owned example.

Only cooperating publishers are serialized. Validation always runs outside the
lock in a private directory. Callbacks are trusted local code, not a sandbox.
"""

import copy
import json
from pathlib import Path
import tempfile
import uuid
from typing import Callable

from . import live, model, storage, syntax

Runner = Callable[[Path], bool]
_INPUTS = ("Cargo.toml", "Cargo.lock", "contracts.json", "tests/contract.rs")


def _inputs(root: Path) -> dict[str, bytes]:
    """Fail closed if the pilot grows additional compilation units."""
    for directory, name in (("src", "lib.rs"), ("tests", "contract.rs")):
        folder = root / directory
        if folder.is_symlink() or {p.name for p in folder.iterdir()} != {name}:
            raise ValueError(f"unexpected pilot inputs under {directory}")
    for name in ("build.rs", ".cargo", "benches", "examples"):
        if (root / name).exists():
            raise ValueError(f"unsupported pilot input: {name}")
    files = {}
    for name in _INPUTS:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing or linked validation input: {name}")
        files[name] = path.read_bytes()
    return files


def _clean_head(root: Path) -> dict:
    _, _, source, doc, tree = storage._read(root)
    if source.raw != syntax.project(tree):
        raise ValueError("source drift; reconcile before publishing")
    return doc


def begin(root: Path) -> "Session":
    """Capture one consistent start point including the tests and manifest."""
    root = Path(root).absolute()
    with storage._lock(root):
        return Session(root, _clean_head(root), _inputs(root))


class Session:
    def __init__(self, root: Path, doc: dict, inputs: dict[str, bytes]):
        self._root = root
        self._start = doc
        self._inputs = inputs
        self._ops = []
        self._reads = set()
        self._validated = None
        self._published = False
        self.id = uuid.uuid4().hex

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        """Yield outstanding claims without publishing anything."""
        if not self._published:
            live.announce(self._root, self.id, None)
        self._ops = []
        self._published = True

    def clashes(self) -> list[dict]:
        return [
            c for c in live.view(self._root)["clashes"] if self.id in (c["owner"], c["waiting"])
        ]

    def reserve(self, *, reads: list[str], writes: list[str]) -> list[dict]:
        """Declare intent before editing. A new reservation replaces prior work."""
        nodes = model.current(self._start)["nodes"]
        if self._published or not (reads or writes) or len(reads) + len(writes) > 320:
            raise ValueError("closed session or invalid reservation")
        if any(key not in nodes or nodes[key]["children"] for key in reads + writes):
            raise ValueError("reserve only known leaves")
        with storage._lock(self._root):
            board = live.announce(
                self._root,
                self.id,
                {"base": self.base, "reads": sorted(set(reads)), "writes": sorted(set(writes))},
            )
        self._ops, self._reads, self._validated = [], set(reads), None
        return [c for c in board["clashes"] if c["waiting"] == self.id]

    def _ready(self):
        if any(c["waiting"] == self.id for c in self.clashes()):
            raise ValueError("live conflict: revise the proposal or yield the contested nodes")
        if self._ops:
            with storage._lock(self._root):
                latest = _clean_head(self._root)
                if latest["head"] != self.base:
                    self._candidate(latest)

    @property
    def base(self) -> str:
        return self._start["head"]

    @property
    def doc(self) -> dict:
        return copy.deepcopy(self._start)

    def propose(self, operations: list[dict], reads: list[str] | None = None) -> list[dict]:
        """Replace the session proposal. All IDs refer to the captured base."""
        if self._published or not 1 <= len(operations) <= 64:
            raise ValueError("closed session or invalid operation count")
        nodes = model.current(self._start)["nodes"]
        reads = self._reads.copy() if reads is None else set(reads)
        if len(reads) > 256 or any(k not in nodes or nodes[k]["children"] for k in reads):
            raise ValueError("declare at most 256 existing leaf reads")
        model.edit(self._start, self.base, operations)
        writes = sorted(op["id"] for op in operations)
        with storage._lock(self._root):
            latest = _clean_head(self._root)
            fresh = model.current(latest)["nodes"]
            if any(nodes[k] != fresh.get(k) for k in reads | set(writes)):
                raise ValueError("conflict with updated head; refresh before proposing")
            board = live.announce(
                self._root, self.id, {"base": self.base, "reads": sorted(reads), "writes": writes}
            )
        self._ops = copy.deepcopy(operations)
        self._reads = reads
        self._validated = None
        return [c for c in board["clashes"] if c["waiting"] == self.id]

    def refresh(self, *, drop: list[str] | None = None) -> list[dict]:
        """Accept latest HEAD, yielding selected edits/reads; keep independent edits."""
        if self._published:
            raise ValueError("closed session")
        omit = set(drop or [])
        keep = [op for op in self._ops if op["id"] not in omit]
        reads = self._reads - omit
        with storage._lock(self._root):
            latest = _clean_head(self._root)
            if _inputs(self._root) != self._inputs:
                raise ValueError("validation inputs changed; start a new session")
            if keep:
                model.edit(latest, latest["head"], keep)
            self._start = latest
            if keep:
                board = live.announce(
                    self._root,
                    self.id,
                    {
                        "base": self.base,
                        "reads": sorted(reads),
                        "writes": sorted(op["id"] for op in keep),
                    },
                )
                self._ops, self._reads, self._validated = keep, reads, None
                return [c for c in board["clashes"] if c["waiting"] == self.id]
            live.announce(self._root, self.id, None)
            self._ops, self._reads, self._validated = [], set(), None
            return []

    def _candidate(self, doc: dict) -> dict:
        if self._published or not self._ops:
            raise ValueError("closed session or missing proposal")
        if self.base not in doc["history"]:
            raise ValueError("unrelated graph history")
        original = model.current(self._start)["nodes"]
        current = model.current(doc)["nodes"]
        for key in self._reads | {op["id"] for op in self._ops}:
            if original[key] != current.get(key):
                raise ValueError(f"conflict on {key}; refresh proposal")
        return model.edit(doc, doc["head"], self._ops)

    def _test(self, candidate: dict, runner: Runner) -> bool:
        with tempfile.TemporaryDirectory(prefix="ozagia-session-") as folder:
            root = Path(folder)
            files = {
                **self._inputs,
                "src/lib.rs": syntax.project(model.current(candidate)),
                "program.json": json.dumps(candidate, sort_keys=True).encode(),
            }
            for name, data in files.items():
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data)
            passed = runner(root)
            if _inputs(root) != self._inputs or any(
                (root / k).read_bytes() != v for k, v in files.items()
            ):
                raise ValueError("runner changed validation inputs")
            return passed is True

    def validate(self, runner: Runner) -> bool:
        """Always execute the starting snapshot plus this session's changes."""
        self._validated = None
        self._ready()
        candidate = self._candidate(self._start)
        if self._test(candidate, runner):
            self._validated = (candidate["head"], runner)
            return True
        return False

    def preview_together(self, other: "Session", runner: Runner) -> bool:
        """Test disjoint uncommitted changes together, without granting publish credit."""
        if self._root != other._root or self.base != other.base or self._inputs != other._inputs:
            raise ValueError("different session snapshots")
        self._ready()
        other._ready()
        self._candidate(self._start)
        other._candidate(other._start)
        return self._test(model.edit(self._start, self.base, self._ops + other._ops), runner)

    def publish(self, runner: Runner, *, attempts: int = 4) -> dict:
        """Publish the exact passing candidate, retrying after intervening commits."""
        if not 1 <= attempts <= 16:
            raise ValueError("attempts must be 1..16")
        if self._validated is None or self._validated[1] is not runner:
            if not self.validate(runner):
                raise ValueError("base validation failed")
        for _ in range(attempts):
            self._ready()
            with storage._lock(self._root):
                latest = _clean_head(self._root)
                if _inputs(self._root) != self._inputs:
                    raise ValueError("validation inputs changed; start a new session")
            candidate = self._candidate(latest)
            if self._validated[0] != candidate["head"] and not self._test(candidate, runner):
                raise ValueError("rebased validation failed; shared head unchanged by this session")
            with storage._lock(self._root):
                if _clean_head(self._root)["head"] != latest["head"]:
                    continue
                if _inputs(self._root) != self._inputs:
                    raise ValueError("validation inputs changed during validation")
                result = storage._commit(
                    self._root, latest["head"], candidate, apply=True, locked=True
                )
                self._published = True
                live.announce(self._root, self.id, None)
                return {
                    **result,
                    "base": self.base,
                    "parent": latest["head"],
                    "rebased": latest["head"] != self.base,
                }
        raise ValueError("head kept advancing; retry publication")
