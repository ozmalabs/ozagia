"""Private write-ahead receipts for the disposable human work owner."""

import json
import os
import stat
import tempfile
from contextvars import ContextVar

from ozagia.config import state_dir
from ozagia.core import contracts
from ozagia.core.outcomes import OutcomeStore, records
from ozagia.core.outcomes.errors import OutcomeStaleError


class AcceptanceStore(OutcomeStore):
    """Observe only the approved single-record build under the journal lock.

    OutcomeStore has no before-append hook. Keep the adapter here so the normal
    builders, guards, replay, idempotency checks and fsync remain authoritative.
    Direct journal calls outside an approval never prepare a receipt.
    """

    prepare = ContextVar("human_acceptance_prepare", default=None)

    def _execute(self, build, **kwargs):
        context = self.prepare.get()
        if context is None or context[0] is not self or context[1] != kwargs.get("idempotency_key"):
            return super()._execute(build, **kwargs)
        _, key, save = context
        moment = kwargs["now_ms"] = self._now(kwargs.get("now_ms"))

        def capture(state):
            pending = build(state)
            expected = records.make_record(
                seq=state.cursor + 1,
                prev_hash=state.records[-1].record_hash,
                timestamp=moment,
                idempotency_key=key,
                intent_id=pending.intent_id,
                event=pending.event,
                actor=pending.actor,
                payload=pending.payload,
                correlation_id=pending.correlation_id,
                causation_id=pending.causation_id,
            )
            save(expected)
            return pending

        return super()._execute(capture, **kwargs)


class Receipts:
    """An expectation is inert unless the entire validated record matches it."""

    def __init__(self, owner, store, scope):
        self.directory = state_dir(owner) / "human-acceptance"
        if self.directory.is_relative_to(store.root) or self.directory.is_relative_to(
            store.directory
        ):
            raise PermissionError("Expected separate trusted owner state")
        self._check_base()
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self.scope = contracts.content_hash(scope)
        self._check()
        self._sync(self.directory.parent)

    @staticmethod
    def _sync(directory):
        fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _check_base(self):
        info = self.directory.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise PermissionError("Expected trusted owner state")

    def _check(self):
        self._check_base()
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Expected private owner receipt directory")

    def _path(self, seq):
        self._check()
        return self.directory / f"{self.scope}-{seq}.json"

    def save(self, record, work_id, operation, token):
        # Serialized by the journal lock. An abandoned expectation for this
        # sequence is replaced only after another fully guarded approval.
        path = self._path(record.seq)
        body = dict(
            scope=self.scope,
            seq=record.seq,
            record_hash=record.record_hash,
            token=token,
            work_id=work_id,
            operation=operation,
        )
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
            try:
                stream.write(contracts.canonical_json(body).encode())
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(stream.name, path)
                self._sync(self.directory)
            finally:
                if os.path.exists(stream.name):
                    os.unlink(stream.name)

    def matches(self, record, work_id, operation, token=None):
        path = self._path(record.seq)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return False
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > 4096
            ):
                raise PermissionError("Expected private owner receipt")
            body = json.load(stream)
        if not isinstance(body, dict) or body.get("scope") != self.scope:
            raise OutcomeStaleError("Invalid owner receipt")
        return (
            body.get("seq") == record.seq
            and body.get("record_hash") == record.record_hash
            and body.get("work_id") == work_id
            and body.get("operation") == operation
            and (token is None or body.get("token") == token)
        )
