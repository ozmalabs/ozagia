"""Isolated U2 bridge primitives for intent presentation and owner receipts.

This module deliberately has no HTTP route or default owner. A harness must
provide a fresh authorized projection and an explicit commit callback.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
import contextlib
import sys
from threading import RLock
from typing import Any, Callable, Mapping

from .interface_intent import admit_host


@dataclass(frozen=True)
class Binding:
    application: str
    target: str
    revision: str
    authority_scope: str
    generation: int
    operation_id: str


class IntentBridge:
    """Validate current binding and translate an explicit event to one receipt."""

    def __init__(self, intent: Mapping[str, Any], host: Mapping[str, Any],
                 binding: Binding, commit: Callable[[str], Mapping[str, Any]], *,
                 state_path: str | Path | None = None,
                 reconcile: Callable[[str], Mapping[str, Any] | None] | None = None) -> None:
        admission = admit_host(intent, host)
        if not admission.admitted:
            raise ValueError("host not admitted: " + ",".join(admission.reasons))
        if (binding.application != intent["application"] or
                binding.target != intent["target"] or
                binding.revision != intent["revision"]):
            raise ValueError("intent binding mismatch")
        self.intent = dict(intent)
        self.binding = binding
        self._commit = commit
        self._reconcile = reconcile
        self._state_path = Path(state_path) if state_path is not None else None
        self._lock = RLock()
        self.active = True
        self.receipt: Mapping[str, Any] | None = None
        self._unknown = False
        self._reload_durable()

    def _binding_data(self) -> dict[str, Any]:
        return {"application": self.binding.application, "target": self.binding.target,
                "revision": self.binding.revision, "authority_scope": self.binding.authority_scope,
                "generation": self.binding.generation, "operation_id": self.binding.operation_id}

    @contextlib.contextmanager
    def _durable_lock(self):
        """Acquire an OS-level exclusive lock; unsupported platforms fail closed."""
        if self._state_path is None:
            yield
            return
        lock_path = self._state_path.with_name(self._state_path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        stream = open(lock_path, "a+b")
        locked = False
        try:
            if sys.platform == "win32":
                import msvcrt
                stream.seek(0, os.SEEK_END)
                if stream.tell() == 0:
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
            elif os.name == "posix":
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            else:
                raise OSError("cross-process locking unsupported")
        except OSError as exc:
            stream.close()
            raise RuntimeError("durable intent lock unavailable") from exc
        try:
            yield
        finally:
            try:
                if locked and sys.platform == "win32":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                elif locked and os.name == "posix":
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            stream.close()

    def _reload_durable(self) -> None:
        if self._state_path is None or not self._state_path.exists():
            return
        state = json.loads(self._state_path.read_text(encoding="utf-8"))
        if state.get("binding") != self._binding_data():
            raise ValueError("durable intent binding mismatch")
        if state.get("status") == "committed":
            self._validate_receipt(state.get("receipt"))
            self.receipt = dict(state["receipt"])
            self._unknown = False
        elif state.get("status") == "unknown":
            self._unknown = True
        else:
            raise ValueError("invalid durable intent status")

    def _persist(self, status: str, receipt: Mapping[str, Any] | None = None) -> None:
        if self._state_path is None:
            return
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"binding": self._binding_data(), "status": status,
                           "receipt": dict(receipt) if receipt is not None else None},
                          sort_keys=True)
        fd, name = tempfile.mkstemp(dir=self._state_path.parent, prefix=".intent-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self._state_path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def _validate_receipt(self, receipt: Any) -> None:
        if not isinstance(receipt, Mapping) or receipt.get("operation_id") != self.binding.operation_id:
            raise ValueError("owner receipt does not match operation identity")

    def revoke(self) -> None:
        self.active = False

    def capture(self, event: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """Capture explicit Svelte-style event; stale/duplicate events are inert."""
        with self._lock:
            if not self.active or self.receipt is not None:
                return None
            with self._durable_lock():
                self._reload_durable()
                if self.receipt is not None:
                    return None
                return self._capture(event)

    def _capture(self, event: Mapping[str, Any]) -> Mapping[str, Any] | None:
        if not self.active or self.receipt is not None:
            return None
        expected = {"generation": self.binding.generation,
                    "operation_id": self.binding.operation_id,
                    "target": self.binding.target,
                    "revision": self.binding.revision,
                    "kind": "confirm"}
        if any(event.get(key) != value for key, value in expected.items()):
            return None
        if self._unknown:
            if self._reconcile is None:
                return None
            receipt = self._reconcile(self.binding.operation_id)
            if receipt is not None:
                self._validate_receipt(receipt)
                self.receipt = dict(receipt)
                self._persist("committed", self.receipt)
                return self.receipt
            # None is an explicit owner-side proof that no matching effect exists.
            self._unknown = False
        self._persist("unknown")
        self._unknown = True
        receipt = self._commit(self.binding.operation_id)
        self._validate_receipt(receipt)
        self.receipt = dict(receipt)
        self._persist("committed", self.receipt)
        return self.receipt
