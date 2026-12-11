"""Per-project gate assurance policy: which level a gate decision or evidence record needs.

Policy v1 holds, per project, ``decision`` (the level for gate decisions,
default ``confirm``), ``evidence`` (the level for evidence records, default
``confirm``), ``gates`` (per-gate overrides, each at least as strict as the
decision level) and an optional ``runs`` object: who may start agent runs
from the site, whether an approver must approve a request first, the level
the starter or approver must meet, and whether an active quota window is
required. Levels, weakest first: automatic, confirm, reauthenticate,
physical, terminal.

``runs`` is written only when it differs from its defaults, so journal lines
written before it existed stay valid and keep their hashes. The four run
fields combine freely. ``RUN_PRESETS`` are shortcuts that write them.

Storage sits in the owner state directory, beside the access registry:

* ``access/gate_policy.jsonl`` is the journal. Each line is one change, chained
  to the previous line by its hash, so editing or removing a line is detected.
* ``access/gate_policy.json`` is the reference copy: the current policy for
  each project, with the sequence number and hash of the journal line that set
  it. It is replaced atomically after the journal line is appended.

Reads verify the chain and require the reference copy to agree with the
journal's latest line for every project. If they disagree, or the chain is
broken, :class:`GatePolicyIntegrityError` is raised and callers must refuse
the write. ``repair`` rebuilds the reference copy from a valid chain.

Standard library only.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping

from ozagia.config import state_path

CHANGE_SCHEMA = "ozagia.gate_policy_change.v1"
REFERENCE_SCHEMA = "ozagia.gate_policy.v1"
LEVELS = ("automatic", "confirm", "reauthenticate", "physical", "terminal")
RANK = {level: index for index, level in enumerate(LEVELS)}
AUTOMATIC = "automatic"
REAUTHENTICATE = "reauthenticate"
DEFAULT_DECISION = "confirm"
DEFAULT_EVIDENCE = "confirm"
DEFAULT_VERSION = "default.v0"
MAX_GATE_OVERRIDES = 256
MAX_JOURNAL_BYTES = 8 * 1024 * 1024
GENESIS_HASH = "0" * 64
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
# The same grammar the console uses for gate references.
GATE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$")
_CHANGED_BY_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,200}$")
_POLICY_KEYS = frozenset({"decision", "evidence", "gates", "runs"})
_RUN_KEYS = frozenset({"start", "approval", "level", "quota_required"})
RUN_STARTS = ("owner", "approver", "contributor")
RUN_APPROVALS = ("none", "approver")
RUN_LEVELS = ("confirm", "reauthenticate", "physical")
# How strict each run setting is; a higher number is stricter. A change that
# lowers any of them loosens the run policy.
_START_STRICTNESS = {"contributor": 0, "approver": 1, "owner": 2}
_APPROVAL_STRICTNESS = {"none": 0, "approver": 1}
_LEVEL_STRICTNESS = {"confirm": 0, "reauthenticate": 1, "physical": 2}
_LINE_KEYS = frozenset({"schema", "seq", "prev_hash", "project_id", "policy_version",
                        "policy", "changed_by", "assurance", "at", "hash"})
_LOCK_NAME = ".gate_policy.lock"
_THREAD_LOCK = threading.RLock()
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[tuple[Any, Any], dict[str, dict[str, Any]]]] = {}


class GatePolicyError(ValueError):
    """An invalid policy or a refused change."""


class GatePolicyIntegrityError(GatePolicyError):
    """The journal or reference copy cannot be trusted; decisions must be refused."""


class GatePolicyConflict(GatePolicyError):
    """The policy changed since the caller read it."""


class AssuranceTooWeak(GatePolicyError):
    """The assurance the change was made at is weaker than the change requires."""

    def __init__(self, required: str) -> None:
        super().__init__(f"this change needs {required} assurance")
        self.required = required


@dataclass(frozen=True)
class RunPolicy:
    """Who may start agent runs from the site, and what they must meet.

    ``start`` is the lowest role that may start or continue a run. ``approval``
    ``approver`` makes a starter's request wait for an approver. ``level`` is
    the assurance the starter (approval ``none``) or the approver must meet.
    ``quota_required`` refuses runs unless a quota window is active.
    """

    start: str = "owner"
    approval: str = "none"
    level: str = "confirm"
    quota_required: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "approval": self.approval, "level": self.level,
                "quota_required": self.quota_required}

    @property
    def is_default(self) -> bool:
        return self == RunPolicy()


RUN_PRESETS: dict[str, RunPolicy] = {
    "single-user": RunPolicy(start="owner", approval="none", level="confirm", quota_required=False),
    "team": RunPolicy(start="contributor", approval="approver", level="confirm", quota_required=False),
    "open": RunPolicy(start="contributor", approval="none", level="confirm", quota_required=False),
}
RUN_PRESET_TEXT: dict[str, str] = {
    "single-user": "Only the owner starts runs from the site. Each run asks for a Confirm step, which is one click.",
    "team": ("Contributors send run requests for an approver to decide; approvers and owners start runs "
             "directly, with a Confirm step."),
    "open": "Any contributor starts a run from the site directly, with a Confirm step.",
}


def _run_policy(value: Any) -> RunPolicy:
    if not isinstance(value, Mapping):
        raise GatePolicyError("runs must be an object")
    unknown = set(value) - _RUN_KEYS
    if unknown:
        raise GatePolicyError("runs has unknown fields: " + ", ".join(sorted(map(str, unknown))))
    defaults = RunPolicy()
    start = value.get("start", defaults.start)
    approval = value.get("approval", defaults.approval)
    level = value.get("level", defaults.level)
    quota = value.get("quota_required", defaults.quota_required)
    if start not in RUN_STARTS:
        raise GatePolicyError(f"runs.start must be one of: {', '.join(RUN_STARTS)}")
    if approval not in RUN_APPROVALS:
        raise GatePolicyError(f"runs.approval must be one of: {', '.join(RUN_APPROVALS)}")
    if level not in RUN_LEVELS:
        raise GatePolicyError(f"runs.level must be one of: {', '.join(RUN_LEVELS)}")
    if type(quota) is not bool:
        raise GatePolicyError("runs.quota_required must be true or false")
    return RunPolicy(start=start, approval=approval, level=level, quota_required=quota)


def _runs_loosened(old: RunPolicy, new: RunPolicy) -> bool:
    return (_START_STRICTNESS[new.start] < _START_STRICTNESS[old.start]
            or _APPROVAL_STRICTNESS[new.approval] < _APPROVAL_STRICTNESS[old.approval]
            or _LEVEL_STRICTNESS[new.level] < _LEVEL_STRICTNESS[old.level]
            or (old.quota_required and not new.quota_required))


@dataclass(frozen=True)
class Policy:
    decision: str = DEFAULT_DECISION
    evidence: str = DEFAULT_EVIDENCE
    gates: Mapping[str, str] = field(default_factory=dict)
    runs: RunPolicy = field(default_factory=RunPolicy)

    def level_for_gate(self, gate_id: str) -> str:
        return self.gates.get(gate_id, self.decision)

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {"decision": self.decision, "evidence": self.evidence,
                                 "gates": dict(sorted(self.gates.items()))}
        if not self.runs.is_default:
            value["runs"] = self.runs.to_dict()
        return value


@dataclass(frozen=True)
class Effective:
    """The policy in force for one project, with the change that set it."""

    project_id: str
    policy_version: str
    policy: Policy
    seq: int | None = None
    hash: str | None = None
    changed_by: str | None = None
    at: int | None = None

    def level_for_gate(self, gate_id: str) -> str:
        return self.policy.level_for_gate(gate_id)

    def level_for_gate_in(self, gates: Mapping[str, Any], gate_id: str) -> str:
        """The strictest level among this gate and every gate for the same action.

        Contributors choose gate IDs, so a per-gate override would otherwise be
        evaded by requesting the same target and action digest under a new ID.
        ``gates`` maps gate IDs to journal records with a ``payload``.
        """
        ids = {gate_id}
        record = gates.get(gate_id)
        payload = getattr(record, "payload", None) or {}
        target, action = payload.get("target"), payload.get("action_digest")
        if target and action:
            ids |= {gid for gid, other in gates.items()
                    if (getattr(other, "payload", None) or {}).get("target") == target
                    and (getattr(other, "payload", None) or {}).get("action_digest") == action}
        return max((self.level_for_gate(gid) for gid in ids), key=RANK.__getitem__)

    @property
    def decision_level(self) -> str:
        return self.policy.decision

    @property
    def evidence_level(self) -> str:
        return self.policy.evidence

    @property
    def runs(self) -> RunPolicy:
        return self.policy.runs

    def to_dict(self) -> dict[str, Any]:
        return {"project_id": self.project_id, "policy_version": self.policy_version,
                "policy": self.policy.to_dict(), "seq": self.seq, "hash": self.hash,
                "changed_by": self.changed_by, "at": self.at}


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    """SHA-256 over the canonical JSON of ``value``."""
    return hashlib.sha256(canonical(value)).hexdigest()


def _level(value: Any, label: str) -> str:
    if not isinstance(value, str) or value not in RANK:
        raise GatePolicyError(f"{label} must be one of: {', '.join(LEVELS)}")
    return value


def check_project_id(value: Any) -> str:
    if not isinstance(value, str) or not PROJECT_ID_RE.fullmatch(value):
        raise GatePolicyError("project_id is invalid")
    return value


def normalize_policy(value: Any) -> Policy:
    """Validate a policy object and return its canonical form."""
    if not isinstance(value, Mapping):
        raise GatePolicyError("policy must be an object")
    unknown = set(value) - _POLICY_KEYS
    if unknown:
        raise GatePolicyError("policy has unknown fields: " + ", ".join(sorted(map(str, unknown))))
    decision = _level(value.get("decision", DEFAULT_DECISION), "decision")
    evidence = _level(value.get("evidence", DEFAULT_EVIDENCE), "evidence")
    gates_value = value.get("gates", {})
    if not isinstance(gates_value, Mapping):
        raise GatePolicyError("gates must be an object of gate ID to level")
    if len(gates_value) > MAX_GATE_OVERRIDES:
        raise GatePolicyError(f"at most {MAX_GATE_OVERRIDES} gate overrides are allowed")
    gates: dict[str, str] = {}
    for gate_id, level in gates_value.items():
        if not isinstance(gate_id, str) or not GATE_ID_RE.fullmatch(gate_id):
            raise GatePolicyError("a gate ID is invalid")
        chosen = _level(level, f"gate {gate_id}")
        if RANK[chosen] < RANK[decision]:
            raise GatePolicyError(
                f"gate {gate_id} may not be looser than the decision level ({decision})")
        gates[gate_id] = chosen
    runs = _run_policy(value["runs"]) if "runs" in value else RunPolicy()
    return Policy(decision=decision, evidence=evidence, gates=dict(sorted(gates.items())), runs=runs)


def required_level(old: Policy, new: Policy) -> str:
    """The strictest level among the old and new value of every changed setting.

    A gate override is compared by its effective level, so an override that
    is added, removed or changed counts, and an absent override counts as the
    decision level. A change that alters nothing needs ``confirm``.

    Run settings: a change that loosens any of them (start moves to a lower
    role, approval drops from approver to none, the level is lowered, or the
    quota requirement is dropped) needs at least ``reauthenticate``, or the
    stricter of the old and new run level if that is higher. Tightening a run
    setting needs ``confirm``.

    Making a level ``automatic`` (a setting or a gate override whose new value
    is automatic and whose old value was not) needs at least ``reauthenticate``:
    once automatic gates are decided by policy, switching to them must need
    more than the approver's confirmation.
    """
    touched: list[str] = []
    makes_automatic = False
    if old.decision != new.decision:
        touched += [old.decision, new.decision]
        makes_automatic |= new.decision == AUTOMATIC and old.decision != AUTOMATIC
    if old.evidence != new.evidence:
        touched += [old.evidence, new.evidence]
        makes_automatic |= new.evidence == AUTOMATIC and old.evidence != AUTOMATIC
    for gate_id in sorted(set(old.gates) | set(new.gates)):
        before, after = old.level_for_gate(gate_id), new.level_for_gate(gate_id)
        if before != after:
            touched += [before, after]
            makes_automatic |= after == AUTOMATIC and before != AUTOMATIC
    needed = max(touched or [DEFAULT_DECISION], key=RANK.__getitem__)
    if makes_automatic:
        needed = max(needed, REAUTHENTICATE, key=RANK.__getitem__)
    if _runs_loosened(old.runs, new.runs):
        # Loosening who may start runs, or what they must meet, needs a fresh
        # sign-in at least, and at the strictest level either side requires.
        needed = max(needed, REAUTHENTICATE, old.runs.level, new.runs.level, key=RANK.__getitem__)
    return needed


def decision_binding(revision_hash: str, gate_payload: Mapping[str, Any], project_id: str,
                     intent_id: str, gate_id: str, decision: str, policy_version: str,
                     instruction_digest: str | None = None) -> dict[str, Any]:
    """What a gate decision is bound to. A change to any field makes the digest stale.

    ``instruction_digest`` is the goal's confirmed instruction map at this revision. It is
    included only when there is one, so the binding of a goal without a map is unchanged.
    """
    binding = {"project_id": project_id, "intent_id": intent_id, "gate_id": gate_id,
               "revision_hash": revision_hash, "action_digest": gate_payload.get("action_digest"),
               "target": gate_payload.get("target"), "expected_base": gate_payload.get("expected_base"),
               "gate_policy_version": gate_payload.get("policy_version"), "decision": decision,
               "assurance_policy_version": policy_version}
    if instruction_digest is not None:
        binding["instruction_digest"] = instruction_digest
    return binding


def policy_change_digest(project_id: str, expected_policy_version: str, policy: Policy) -> str:
    """The binding digest a policy change is confirmed or re-authenticated against."""
    return digest({"kind": "gate_policy_change", "project_id": project_id,
                   "expected_policy_version": expected_policy_version,
                   "policy": policy.to_dict()})


def line_hash(line: Mapping[str, Any]) -> str:
    return digest({key: value for key, value in line.items() if key != "hash"})


def journal_path(root: str | Path) -> Path:
    return state_path(root, "access", "gate_policy.jsonl")


def reference_path(root: str | Path) -> Path:
    return state_path(root, "access", "gate_policy.json")


@contextlib.contextmanager
def _locked(root: str | Path, *, create: bool) -> Iterator[None]:
    """Hold the policy lock. Reads without a directory take no lock: nothing exists to race."""
    directory = state_path(root, "access")
    # A read-only mount can still be read: flock works on a read-only handle.
    flags = (os.O_RDWR if create else os.O_RDONLY) | getattr(os, "O_NOFOLLOW", 0)
    with _THREAD_LOCK:
        if create:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            flags |= os.O_CREAT
        try:
            fd = os.open(directory / _LOCK_NAME, flags, 0o600)
        except FileNotFoundError:
            if create:
                raise
            yield
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _read(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GatePolicyIntegrityError(f"the gate policy file cannot be read: {exc}") from None
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(MAX_JOURNAL_BYTES + 1)
    if len(data) > MAX_JOURNAL_BYTES:
        raise GatePolicyIntegrityError("the gate policy journal exceeds its size bound")
    return data


def _check_line(row: Any, index: int) -> dict[str, Any]:
    def fail(reason: str) -> GatePolicyIntegrityError:
        return GatePolicyIntegrityError(f"gate policy journal line {index}: {reason}")

    if not isinstance(row, dict) or set(row) != _LINE_KEYS:
        raise fail("unexpected fields")
    if row["schema"] != CHANGE_SCHEMA:
        raise fail("unknown schema")
    if type(row["seq"]) is not int or row["seq"] != index:
        raise fail("sequence number out of order")
    if not isinstance(row["prev_hash"], str) or not isinstance(row["hash"], str):
        raise fail("hash missing")
    if not isinstance(row["project_id"], str) or not PROJECT_ID_RE.fullmatch(row["project_id"]):
        raise fail("project_id is invalid")
    if row["assurance"] not in RANK:
        raise fail("assurance level is unknown")
    if not isinstance(row["changed_by"], str) or not _CHANGED_BY_RE.fullmatch(row["changed_by"]):
        raise fail("changed_by is invalid")
    if type(row["at"]) is not int or row["at"] < 0:
        raise fail("timestamp is invalid")
    try:
        policy = normalize_policy(row["policy"])
    except GatePolicyError as exc:
        raise fail(str(exc)) from None
    if policy.to_dict() != row["policy"]:
        raise fail("policy is not in canonical form")
    if line_hash(row) != row["hash"]:
        raise fail("hash does not match its contents")
    return row


def _verify_journal(raw: bytes | None) -> list[dict[str, Any]]:
    """Return the journal's lines after checking the whole chain."""
    if not raw:
        return []
    if not raw.endswith(b"\n"):
        raise GatePolicyIntegrityError("the gate policy journal ends in a partial line")
    entries: list[dict[str, Any]] = []
    previous = GENESIS_HASH
    counts: dict[str, int] = {}
    for index, text in enumerate(raw.split(b"\n")[:-1], start=1):
        try:
            row = json.loads(text)
        except ValueError:
            raise GatePolicyIntegrityError(f"gate policy journal line {index} is not JSON") from None
        row = _check_line(row, index)
        if row["prev_hash"] != previous:
            raise GatePolicyIntegrityError(f"gate policy journal line {index} does not follow its predecessor")
        counts[row["project_id"]] = counts.get(row["project_id"], 0) + 1
        if row["policy_version"] != f"{row['project_id']}.v{counts[row['project_id']]}":
            raise GatePolicyIntegrityError(f"gate policy journal line {index} has the wrong policy version")
        previous = row["hash"]
        entries.append(row)
    return entries


def _latest(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in entries:
        latest[row["project_id"]] = row
    return latest


def _reference_for(latest: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    return {"schema": REFERENCE_SCHEMA, "projects": {
        project_id: {"policy_version": row["policy_version"], "policy": row["policy"],
                     "seq": row["seq"], "hash": row["hash"]}
        for project_id, row in sorted(latest.items())}}


def _verify_reference(raw: bytes | None, entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest = _latest(entries)
    if raw is None:
        if entries:
            raise GatePolicyIntegrityError(
                "the gate policy reference file is missing; run 'ozagia access policy repair'")
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise GatePolicyIntegrityError("the gate policy reference file is not JSON") from None
    if not isinstance(data, dict) or set(data) != {"schema", "projects"} or data["schema"] != REFERENCE_SCHEMA:
        raise GatePolicyIntegrityError("the gate policy reference file has an unknown schema")
    if data["projects"] != _reference_for(latest)["projects"]:
        raise GatePolicyIntegrityError(
            "the gate policy reference file does not match the journal; run 'ozagia access policy repair'")
    return latest


def _stat_key(path: Path) -> tuple[Any, ...] | None:
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _load(root: str | Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int]:
    """Verify both files now. Returns the journal lines, the latest per project and the journal size."""
    raw_journal = _read(journal_path(root))
    raw_reference = _read(reference_path(root))
    entries = _verify_journal(raw_journal)
    latest = _verify_reference(raw_reference, entries)
    return entries, latest, len(raw_journal or b"")


def _cached_latest(root: str | Path) -> dict[str, dict[str, Any]]:
    """The verified latest line per project, re-verified only when either file changes."""
    journal, reference = journal_path(root), reference_path(root)
    key = (_stat_key(journal), _stat_key(reference))
    with _CACHE_LOCK:
        hit = _CACHE.get(str(journal))
    if hit is not None and hit[0] == key:
        return hit[1]
    _, latest, _ = _load(root)
    with _CACHE_LOCK:
        _CACHE[str(journal)] = (key, latest)
    return latest


def _effective_from(project_id: str, row: Mapping[str, Any] | None) -> Effective:
    if row is None:
        return Effective(project_id=project_id, policy_version=DEFAULT_VERSION, policy=Policy())
    return Effective(project_id=project_id, policy_version=row["policy_version"],
                     policy=normalize_policy(row["policy"]), seq=row["seq"], hash=row["hash"],
                     changed_by=row["changed_by"], at=row["at"])


def effective(root: str | Path, project_id: str) -> Effective:
    """The policy in force for ``project_id``. Raises GatePolicyIntegrityError if it cannot be verified."""
    check_project_id(project_id)
    with _locked(root, create=False):
        latest = _cached_latest(root)
    return _effective_from(project_id, latest.get(project_id))


@contextlib.contextmanager
def held_effective(root: str | Path, project_id: str) -> Iterator[Effective]:
    """The policy in force, read while holding the policy lock.

    A caller that checks the policy and then writes a decision holds the lock
    across both, so :func:`change` cannot land in between. Without a policy
    directory nothing can change, so no lock is taken.
    """
    check_project_id(project_id)
    with _locked(root, create=False):
        yield _effective_from(project_id, _cached_latest(root).get(project_id))


def listing(root: str | Path) -> list[Effective]:
    """Every project that has a recorded policy, sorted by project ID."""
    with _locked(root, create=False):
        latest = _cached_latest(root)
    return [_effective_from(project_id, row) for project_id, row in sorted(latest.items())]


def _append(path: Path, line: Mapping[str, Any]) -> None:
    created = not path.exists()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "ab") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(canonical(line) + b"\n")
        handle.flush()
        os.fsync(handle.fileno())
    if created:
        _fsync_directory(path.parent)


def _fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_reference(root: str | Path, data: Mapping[str, Any]) -> None:
    path = reference_path(root)
    encoded = canonical(data) + b"\n"
    fd, tmp = tempfile.mkstemp(prefix="gate_policy.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        _fsync_directory(path.parent)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def change(root: str | Path, project_id: str, new_policy: Any, *, changed_by: str,
           assurance: str, expected_policy_version: str | None = None,
           now_ms: int | None = None) -> dict[str, Any]:
    """Record a new policy version for ``project_id``.

    ``assurance`` is the level the caller met. It must be at least
    :func:`required_level` for the change, or :class:`AssuranceTooWeak` is
    raised. ``expected_policy_version`` guards against a change made on top of
    a version the caller did not read.
    """
    check_project_id(project_id)
    if not isinstance(changed_by, str) or not _CHANGED_BY_RE.fullmatch(changed_by):
        raise GatePolicyError("changed_by must be printable text of at most 200 characters")
    if assurance not in RANK:
        raise GatePolicyError(f"assurance must be one of: {', '.join(LEVELS)}")
    proposed = normalize_policy(new_policy)
    with _locked(root, create=True):
        entries, latest, journal_size = _load(root)
        row = latest.get(project_id)
        current = _effective_from(project_id, row)
        if expected_policy_version is not None and expected_policy_version != current.policy_version:
            raise GatePolicyConflict(
                f"the policy is now {current.policy_version}; review it again")
        if current.policy == proposed:
            raise GatePolicyError("the policy is unchanged")
        needed = required_level(current.policy, proposed)
        if RANK[assurance] < RANK[needed]:
            raise AssuranceTooWeak(needed)
        count = sum(1 for item in entries if item["project_id"] == project_id)
        line: dict[str, Any] = {
            "schema": CHANGE_SCHEMA,
            "seq": len(entries) + 1,
            "prev_hash": entries[-1]["hash"] if entries else GENESIS_HASH,
            "project_id": project_id,
            "policy_version": f"{project_id}.v{count + 1}",
            "policy": proposed.to_dict(),
            "changed_by": changed_by,
            "assurance": assurance,
            "at": int(time.time() * 1000) if now_ms is None else now_ms,
        }
        line["hash"] = line_hash(line)
        encoded_size = len(canonical(line)) + 1
        if journal_size + encoded_size > MAX_JOURNAL_BYTES:
            raise GatePolicyError("the gate policy journal is full; it cannot take more changes")
        _append(journal_path(root), line)
        _write_reference(root, _reference_for({**latest, project_id: line}))
    return {"project_id": project_id, "policy_version": line["policy_version"],
            "policy": proposed.to_dict(), "seq": line["seq"], "hash": line["hash"],
            "required_level": needed, "assurance": assurance}


def repair(root: str | Path) -> dict[str, Any]:
    """Rebuild the reference copy from the journal. Refuses if the journal's chain is broken."""
    with _locked(root, create=True):
        raw_journal = _read(journal_path(root))
        raw_reference = _read(reference_path(root))
        if raw_journal is None and raw_reference is None:
            return {"status": "no_policy", "projects": 0, "changes": []}
        if raw_journal is None:
            raise GatePolicyIntegrityError(
                "the reference file exists but the journal does not; nothing was changed")
        entries = _verify_journal(raw_journal)
        latest = _latest(entries)
        before = _reference_rows(raw_reference)
        # A journal that lost its last lines still chains correctly. If the
        # reference copy names a change the journal no longer holds, rebuilding
        # from the journal would roll the policy back, possibly to a weaker
        # level, so refuse and leave both files alone.
        by_seq = {row["seq"]: row for row in entries}
        for project_id, row in sorted(before.items()):
            held = by_seq.get(row.get("seq"))
            if held is None or held["hash"] != row.get("hash") or held["project_id"] != project_id:
                raise GatePolicyIntegrityError(
                    f"the reference copy records change {row.get('seq')!r} for {project_id!r}, which the "
                    "journal does not hold; the journal may have lost lines. Restore it from a backup; "
                    "nothing was changed")
        try:
            _verify_reference(raw_reference, entries)
            status = "unchanged"
        except GatePolicyIntegrityError:
            _write_reference(root, _reference_for(latest))
            status = "repaired"
    with _CACHE_LOCK:
        _CACHE.pop(str(journal_path(root)), None)
    changes = [{"project_id": project_id,
                "before": before.get(project_id, {}).get("policy_version"),
                "after": latest[project_id]["policy_version"] if project_id in latest else None}
               for project_id in sorted(set(before) | set(latest))]
    return {"status": status, "projects": len(latest), "changes": changes}


def _reference_rows(raw: bytes | None) -> dict[str, dict[str, Any]]:
    """The reference copy's rows, or {} when it is missing or unreadable."""
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return {}
    return {str(k): v for k, v in projects.items() if isinstance(v, dict)}


__all__ = [
    "AssuranceTooWeak", "CHANGE_SCHEMA", "DEFAULT_VERSION", "Effective", "GatePolicyConflict",
    "GatePolicyError", "GatePolicyIntegrityError", "LEVELS", "Policy", "RANK", "REFERENCE_SCHEMA",
    "RUN_APPROVALS", "RUN_LEVELS", "RUN_PRESETS", "RUN_PRESET_TEXT", "RUN_STARTS", "RunPolicy",
    "change", "check_project_id", "decision_binding", "digest", "effective", "held_effective", "listing",
    "normalize_policy", "policy_change_digest", "repair", "required_level",
]
