"""Owner-side human acceptance for the disposable project pilot.

The trusted host supplies principals and pins deliverables before interaction.
Only receipts from private owner state confer authority. Journal actor strings,
text references and even independently appended evidence cannot mint receipts.
"""

import hashlib
import os
import secrets
import stat
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType

from ozagia.core import access, contracts, project_registry
from ozagia.core.outcomes.errors import OutcomeStaleError
from ozagia.core.outcomes.portable_checkpoint import remote_fence_pending
from ozagia.core.outcomes.state import replay_records
from ozagia.core.project_work_changes import current_project_work_fields
from ozagia.native_projects_receipts import AcceptanceStore, Receipts
from ozagia.project_work_owner import _authorize, _project


class HumanAcceptance:
    def __init__(self, owner, project_id, intent_id, *, worker, reviewer, artifacts):
        self.owner = Path(owner)
        self.project = project_id
        self.intent = intent_id
        self.worker, self.reviewer = worker, reviewer
        self.registration = _project(owner, project_id)
        self.store = AcceptanceStore(self.registration.root, state_dir=self.registration.state_dir)
        state = self.store.materialize()
        self.revision = state.intent(intent_id).revision_hash
        # Trusted manifest: work ID -> (fixed state-local path, expected SHA-256).
        self.artifacts = MappingProxyType(dict(artifacts))
        self._epochs = self._registry_epochs()
        self._receipts = Receipts(
            self.owner,
            self.store,
            {
                "schema": "ozagia.human_receipts.v1",
                "owner": str(self.owner.resolve()),
                "project": self.project,
                "root": str(self.store.root),
                "journal": str(self.store.journal),
                "intent": self.intent,
                "revision": self.revision,
                "epochs": self._epochs,
                "worker": list(worker),
                "reviewer": list(reviewer),
                "artifacts": {
                    key: [str(path), digest] for key, (path, digest) in self.artifacts.items()
                },
            },
        )

    def _registry_epochs(self):
        return [
            project_registry.read_registry(self.owner)["revision"],
            access.read_registry(self.owner)["revision"],
        ]

    def reopen(self):
        fresh = HumanAcceptance(
            self.owner,
            self.project,
            self.intent,
            worker=self.worker,
            reviewer=self.reviewer,
            artifacts=self.artifacts,
        )
        _authorize(self.owner, self.project, self.worker)
        _authorize(self.owner, self.project, self.reviewer, role="approver")
        if fresh._receipts.scope != self._receipts.scope:
            raise OutcomeStaleError("Acceptance scope changed")
        return fresh

    def _artifact(self, work_id):
        path, expected = self.artifacts[work_id]
        try:
            if path.parent != self.store.directory or path.is_symlink():
                raise ValueError("Invalid artifact location")
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("Expected a regular artifact")
                data = stream.read(1025)
        except OSError as exc:
            raise ValueError("Artifact unavailable") from exc
        digest = hashlib.sha256(data).hexdigest()
        if not 0 < len(data) <= 1024 or digest != expected:
            raise ValueError("Artifact does not match the pinned deliverable")
        return digest, data.decode("utf-8")

    def _receipt(self, state, work_id, operation, seq):
        record = state.records[seq - 1]
        if not self._receipts.matches(record, work_id, operation):
            raise ValueError(f"Missing or stale owner receipt: {operation}")
        return record.record_id

    def next_step(self, state, work_id):
        """Display hint only. Approval independently checks every condition."""
        if state.work[work_id].state == "queued":
            return "start"
        head = state.records[-1]
        for step, following in (("review", "complete"), ("verify", "review")):
            if self._receipts.matches(head, work_id, step):
                return following
        return "verify"

    def _proposal(self, state, principal, work_id, operation):
        if operation not in ("start", "verify", "review", "complete"):
            raise ValueError("Unknown acceptance operation")
        if _project(self.owner, self.project) != self.registration:
            raise OutcomeStaleError("Project registration changed")
        worker = _authorize(self.owner, self.project, self.worker)
        reviewer = _authorize(self.owner, self.project, self.reviewer, role="approver")
        if self._epochs != self._registry_epochs():
            raise OutcomeStaleError("Acceptance registry changed")
        independent = operation in ("review", "complete")
        if worker == reviewer or principal != (self.reviewer if independent else self.worker):
            raise PermissionError("Expected the assigned contributor and a distinct approver")
        intent = state.intent(self.intent)
        item = state.work.get(work_id)
        links = {
            link.payload["link_id"]
            for link in state.project_links_for(self.intent)
            if link.payload["project_id"] == self.project
        }
        if (
            intent.revision_hash != self.revision
            or intent.state not in ("accepted", "running")
            or work_id not in self.artifacts
            or item is None
            or item.intent_id != self.intent
            or item.revision_hash != self.revision
            or item.project_ref != self.project
            or item.project_link_id not in links
        ):
            raise OutcomeStaleError("Human task is stale or outside the approved scope")
        if (
            item.kind != "task"
            or item.workflow_node is not None
            or item.details
            or (operation == "start" and item.ever_started)
            or any(a.work_id == work_id for a in state.attempts.values())
            or remote_fence_pending(state, self.intent)
            or any(g.intent_id == self.intent for g in state.gates.values())
        ):
            raise ValueError("Only standalone human tasks are eligible")
        if item.state != ("queued" if operation == "start" else "running"):
            raise ValueError("Task is not in the required state")
        fields = current_project_work_fields(
            state.records, intent_id=self.intent, revision_hash=self.revision, work_ids={work_id}
        )
        if fields.get(work_id, {}).get("assignee") != worker:
            raise PermissionError("Assign this task to the contributor first")
        if fields[work_id]["blocker"]:
            raise ValueError("Recorded blocker")
        for dep in item.depends_on:
            prior = state.work.get(dep)
            if (
                prior is None
                or prior.state != "completed"
                or prior.intent_id != self.intent
                or prior.revision_hash != self.revision
                or prior.project_ref != self.project
                or prior.project_link_id not in links
            ):
                raise ValueError("Unfinished dependencies")
            self._receipt(state, dep, "complete", prior.last_seq)
        refs = []
        digest = None
        value = "Begin assigned task"
        if operation != "start":
            refs.append(self._receipt(state, work_id, "start", item.last_seq))
            digest, value = self._artifact(work_id)
        if independent:
            # Verification, review and completion must be consecutive journal writes.
            evidence_seq = state.cursor - 1 if operation == "complete" else state.cursor
            refs.append(self._receipt(state, work_id, "verify", evidence_seq))
        if operation == "complete":
            refs.append(self._receipt(state, work_id, "review", state.cursor))
        return {
            "schema": "ozagia.human_acceptance.v1",
            "owner_scope": self._receipts.scope,
            "project_id": self.project,
            "intent_id": self.intent,
            "work_id": work_id,
            "revision_hash": self.revision,
            "journal_cursor": state.cursor,
            "head": state.records[-1].record_hash,
            "actor": reviewer if independent else worker,
            "operation": operation,
            "value": value,
            "artifact_digest": digest,
            "refs": refs,
        }

    def preview(self, principal, work_id, operation):
        proposal = self._proposal(self.store.materialize(), principal, work_id, operation)
        return {**proposal, "approval_token": contracts.content_hash(proposal)}

    @staticmethod
    def _checked(preview, approval_token):
        p = deepcopy({k: v for k, v in preview.items() if k != "approval_token"})
        if (
            preview.get("approval_token") != approval_token
            or contracts.content_hash(p) != approval_token
        ):
            raise PermissionError("Approval differs from preview")
        return p

    def reconcile(self, principal, preview, approval_token):
        """Return the original record or None; never execute a command."""
        p = self._checked(preview, approval_token)
        state = self.store.materialize()
        cursor = p["journal_cursor"]
        if (
            type(cursor) is not int
            or not 0 < cursor <= state.cursor
            or state.records[cursor - 1].record_hash != p["head"]
            or state.intent(self.intent).revision_hash != self.revision
        ):
            raise OutcomeStaleError("Stale acceptance journal")
        before = replay_records(state.records[:cursor])
        current = self._proposal(before, principal, p["work_id"], p["operation"])
        if contracts.content_hash(current) != approval_token:
            raise OutcomeStaleError("Acceptance proposal changed")
        if cursor == state.cursor:
            return None
        record = state.records[cursor]
        if not self._receipts.matches(record, p["work_id"], p["operation"], approval_token):
            raise OutcomeStaleError("No matching owner receipt at acceptance cursor")
        return record.to_dict()

    def approve(self, principal, preview, approval_token):
        p = self._checked(preview, approval_token)
        work_id, operation = p["work_id"], p["operation"]
        # A public preview token is not proof of approval. Use a fresh key for
        # each guarded build; only the private expectation permits exact retry.
        state = self.store.materialize()
        retry = state.cursor == p["journal_cursor"] + 1 and self._receipts.matches(
            state.records[-1], work_id, operation, approval_token
        )
        key = state.records[-1].idempotency_key if retry else f"human-{secrets.token_hex(32)}"

        def guard(state):
            if state.cursor != p["journal_cursor"] + int(retry):
                raise OutcomeStaleError("Stale acceptance journal cursor")
            if retry:
                head = state.records[-1]
                if head.idempotency_key != key or not self._receipts.matches(
                    head, work_id, operation, approval_token
                ):
                    raise OutcomeStaleError("Stale acceptance receipt")
                state = replay_records(state.records[:-1])
            elif key in state.idempotency:
                raise OutcomeStaleError("Acceptance key already used")
            current = self._proposal(state, principal, work_id, operation)
            if contracts.content_hash(current) != approval_token:
                raise OutcomeStaleError("Acceptance proposal changed")

        def save(record):
            if retry:
                raise OutcomeStaleError("Missing original acceptance")
            self._receipts.save(record, work_id, operation, approval_token)

        context = self.store.prepare.set((self.store, key, save))
        try:
            return self._write(p, actor=p["actor"], idempotency_key=key, precondition=guard)
        finally:
            self.store.prepare.reset(context)

    def _write(self, p, **args):
        work_id, operation = p["work_id"], p["operation"]
        if operation == "verify":
            result = self.store.record_evidence(
                self.intent,
                source="human_task_artifact",
                method="pinned_sha256",
                coverage=work_id,
                artifact_digest=p["artifact_digest"],
                refs=p["refs"],
                revision_hash=self.revision,
                require_current_revision=True,
                **args,
            )
        elif operation == "review":
            result = self.store.append_event(
                self.intent,
                "project_work.artifact_approved",
                {k: p[k] for k in ("work_id", "revision_hash", "artifact_digest", "refs")},
                expected_revision_hash=self.revision,
                **args,
            )
        else:
            start = operation == "start"
            result = self.store.transition_work(
                self.intent,
                work_id,
                "running" if start else "completed",
                expected_state="queued" if start else "running",
                expected_revision_hash=self.revision,
                reason="Human task started"
                if start
                else f"Human acceptance: {' '.join(p['refs'])}",
                **args,
            )
        return result
