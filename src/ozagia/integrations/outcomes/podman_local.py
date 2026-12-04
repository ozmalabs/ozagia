"""Disposable, local Podman capacity provider backed by OutcomeStore.

This adapter is intentionally narrow: it runs one fixed no-op Python process
from an already-present immutable image, with no network, volumes, devices or
project mounts. It is useful for local provider conformance, not for managing
an enrolled host or a production worker pool.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import subprocess
from typing import Any

from ozagia.core.outcomes.capacity import JournalCapacityPool
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore

_EVENT_PREFIX = "provider_podman."
_LIFECYCLE = {"created": 0, "drained": 1, "released": 2}
_SHA256_IMAGE = re.compile(r"(?:sha256:)?[0-9a-f]{64}\Z")
_CONTAINER_ID = re.compile(r"[0-9a-f]{12,64}\Z")
_TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
_MAX_OUTPUT = 64 * 1024
_NOOP = ("python3", "-I", "-S", "-c", "import time; time.sleep(3600)")
# Podman 4.x expands ``--cap-drop=all`` to this concrete host capability set
# in inspect output rather than preserving the sentinel. Accept the expanded
# representation only when the entire known default set is present.
_PODMAN_DEFAULT_CAP_DROP = frozenset({
    "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID",
    "CAP_KILL", "CAP_NET_BIND_SERVICE", "CAP_SETFCAP", "CAP_SETGID",
    "CAP_SETPCAP", "CAP_SETUID", "CAP_SYS_CHROOT",
})


class PodmanLocalProvider:
    """Manage one disposable container through actual Podman operations.

    `image_id` must be an immutable sha256 image ID already present in the
    local Podman store. Every provider operation also records a typed receipt
    in the canonical outcomes journal. The logical capacity claim lives in a
    separate pool ID so this adapter cannot alter an enrolled-host claim.
    """

    def __init__(
        self,
        store: OutcomeStore,
        intent_id: str,
        resource_key: str,
        image_id: str,
        *,
        pool_id: str,
        slot_id: str,
        podman_executable: str = "podman",
        session_id: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        if not isinstance(intent_id, str) or not _TOKEN.fullmatch(intent_id):
            raise OutcomeValidationError("intent_id is invalid")
        if not isinstance(resource_key, str) or not _TOKEN.fullmatch(resource_key):
            raise OutcomeValidationError("resource_key is invalid")
        if not isinstance(pool_id, str) or not _TOKEN.fullmatch(pool_id):
            raise OutcomeValidationError("pool_id is invalid")
        if not isinstance(slot_id, str) or not _TOKEN.fullmatch(slot_id):
            raise OutcomeValidationError("slot_id is invalid")
        if not isinstance(image_id, str) or not _SHA256_IMAGE.fullmatch(image_id):
            raise OutcomeValidationError("image_id must be an immutable sha256 ID")
        if (not isinstance(podman_executable, str) or not podman_executable
                or "\x00" in podman_executable):
            raise OutcomeValidationError("podman_executable is invalid")
        if (isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float))
                or not 0 < timeout_s <= 60):
            raise OutcomeValidationError("timeout_s must be in (0, 60]")
        store.materialize().intent(intent_id)
        self.store = store
        self.intent_id = intent_id
        self.resource_key = resource_key
        self.image_id = image_id
        self.pool_id = pool_id
        self.slot_id = slot_id
        self.podman = podman_executable
        self.timeout_s = float(timeout_s)
        # A recovered adapter must enter a fresh observation epoch. A stable
        # identity here would let an old zero-work observation authorize a
        # drain after the process had been replaced.
        self.session_id = session_id or f"podman-{secrets.token_hex(12)}"
        if not _TOKEN.fullmatch(self.session_id):
            raise OutcomeValidationError("session_id is invalid")
        self.pool = JournalCapacityPool(
            store, intent_id, [slot_id], pool_id=pool_id,
            session_id=self.session_id)
        self.container_name = f"ozagia-{self._identity()[:24]}"
        self._labels = {
            "io.ozagia.disposable-provider": "podman-v1",
            "io.ozagia.intent-hash": self._digest(intent_id),
            "io.ozagia.pool-hash": self._digest(pool_id),
            "io.ozagia.resource-hash": self._digest(resource_key),
        }

    def provision(self) -> dict[str, Any]:
        """Create and start the fixed no-network container, idempotently."""
        state = self._journal_state()
        if state["state"] in {"drained", "released"}:
            raise OutcomeTransitionError("released resource cannot be reprovisioned")
        existing = self._inspect_container()
        if state["state"] == "created" and existing is None:
            raise OutcomeStaleError(
                "journal has a provision receipt but the container is missing")
        if existing is not None:
            self._check_identity(existing)
            if existing["status"] not in {"created", "running"}:
                raise OutcomeTransitionError(
                    "existing container is not in a provisionable state")
        else:
            self._run(["image", "exists", self.image_id], expect_codes={0})
        # The claim precedes provider creation. Replaying it is idempotent, so
        # a retry can recover a container created before its receipt was saved.
        self.pool.claim(
            self.slot_id, session_ref=self.container_name,
            claim_id=f"claim-{self._identity()[:32]}")
        if existing is None:
            created = self._run([
                "create", "--pull=never", "--name", self.container_name,
                "--cgroups=disabled", "--network=none", "--read-only", "--cap-drop=all",
                "--security-opt=no-new-privileges", "--memory=256m",
                "--cpus=0.5", "--pids-limit=64", "--user=65534:65534",
                "--entrypoint=",
                *[arg for label, value in self._labels.items()
                  for arg in ("--label", f"{label}={value}")],
                self.image_id, *_NOOP,
            ], expect_codes={0})
            if not created.stdout:
                raise OutcomeValidationError("Podman create returned no container ID")
            existing = self._inspect_container()
            if existing is None:
                raise OutcomeStaleError("created container is not inspectable")
            self._check_identity(existing)

        if existing["status"] == "created":
            self._run(["start", self.container_name], expect_codes={0})
            existing = self._inspect_container()
            if existing is None or existing["status"] != "running":
                raise OutcomeStaleError("container did not reach running state")
            self._check_identity(existing)
        if existing["status"] != "running":
            raise OutcomeTransitionError("provider resource is not running")

        if state["state"] == "absent":
            self._record("created", existing)
        elif state["resource_id"] != existing["id"]:
            raise OutcomeConflictError("container ID differs from journal receipt")
        return self.inspect()

    def inspect(self) -> dict[str, Any]:
        """Read provider state and replay-validated lifecycle receipts."""
        state = self._journal_state()
        container = self._inspect_container()
        if container is not None:
            self._check_identity(container)
        if state["state"] == "released":
            if container is not None:
                raise OutcomeConflictError(
                    "released resource still has a Podman container")
            provider_state = "absent"
        elif container is None:
            provider_state = "absent" if state["state"] == "absent" else "uncertain"
        else:
            provider_state = container["status"]
            if (state["resource_id"] is not None
                    and state["resource_id"] != container["id"]):
                raise OutcomeConflictError("container ID changed after creation")
        capacity = self.pool.inspect(self.slot_id)
        return {
            "resource_key": self.resource_key,
            "state": state["state"],
            "provider_state": provider_state,
            "resource_id": state["resource_id"],
            "container_id": container["id"] if container else None,
            "container_name": self.container_name,
            "image_id": self.image_id,
            "capacity": capacity,
            "receipts": state["receipts"],
        }

    def observe_work(self, count: int, *, operation_id: str) -> dict[str, Any]:
        """Record the current work count after process restart/recovery."""
        return self.pool.observe_work(
            self.slot_id, count, operation_id=operation_id)

    def drain(self) -> dict[str, Any]:
        """Stop the container only after the current journal session proves zero work."""
        state = self._journal_state()
        if state["state"] == "drained":
            return self.inspect()
        if state["state"] != "created":
            raise OutcomeTransitionError("only a provisioned resource can drain")
        capacity = self.pool.inspect(self.slot_id)
        if capacity["state"] == "active":
            if not capacity.get("work_known"):
                raise OutcomeTransitionError(
                    "current-session zero-work observation is required before drain")
            self.pool.drain(
                self.slot_id, operation_id=f"drain-{self._identity()[:32]}")
        elif capacity["state"] == "drained":
            # The provider may have stopped after the journaled zero-work
            # fence but before its receipt was appended. Reuse that durable
            # drain proof to finish the external operation after restart.
            if capacity.get("work_count") != 0:
                raise OutcomeConflictError(
                    "journaled provider drain has nonzero work")
        else:
            raise OutcomeTransitionError(
                "active capacity is required before provider drain")
        container = self._inspect_container()
        if container is None:
            raise OutcomeStaleError("container disappeared before drain")
        self._check_identity(container)
        if container["status"] == "running":
            self._run(["stop", "--time", "2", self.container_name],
                      expect_codes={0})
            container = self._inspect_container()
        if container is None or container["status"] != "exited":
            raise OutcomeStaleError("Podman did not confirm the container stopped")
        self._check_identity(container)
        self._record("drained", container)
        return self.inspect()

    def release(self) -> dict[str, Any]:
        """Remove the exact stopped container, then release its journal slot."""
        state = self._journal_state()
        if state["state"] == "released":
            capacity = self.pool.inspect(self.slot_id)
            if capacity["state"] == "drained":
                # Provider absence is already journaled. Complete the
                # canonical logical-slot release if a crash happened between
                # the provider receipt and the pool event.
                self.pool.release(
                    self.slot_id,
                    operation_id=f"release-{self._identity()[:32]}")
            elif capacity["state"] != "released":
                raise OutcomeTransitionError(
                    "provider release receipt has no drained capacity claim")
            return self.inspect()
        if state["state"] != "drained":
            raise OutcomeTransitionError("verified provider drain required before release")
        container = self._inspect_container()
        if container is not None:
            self._check_identity(container)
            if container["status"] != "exited":
                raise OutcomeTransitionError("running container cannot be released")
            self._run(["rm", self.container_name], expect_codes={0})
        if self._inspect_container() is not None:
            raise OutcomeStaleError("Podman still reports the released container")
        self._record("released", {
            "id": state["resource_id"], "status": "absent",
        })
        self.pool.release(self.slot_id, operation_id=f"release-{self._identity()[:32]}")
        return self.inspect()

    def _record(self, action: str, container: dict[str, Any]) -> None:
        receipt = {
            "receipt_id": f"{action}-{self._identity()[:32]}",
            "operation": action,
            "provider_id": self.pool_id,
            "resource_id": container["id"],
            "image_id": self.image_id,
            "status": container["status"],
        }
        self.store.append_event(
            self.intent_id, _EVENT_PREFIX + action,
            {"provider_id": self.pool_id, "resource_key": self.resource_key,
             "container_name": self.container_name,
             "receipt": receipt},
            idempotency_key=(f"podman:{self._identity()}:{action}"))

    def _journal_state(self) -> dict[str, Any]:
        rows = []
        for record in self.store.materialize().records:
            if (record.event != "event.appended"
                    or record.intent_id != self.intent_id
                    or record.payload.get("kind") not in {
                        f"{_EVENT_PREFIX}created", f"{_EVENT_PREFIX}drained",
                        f"{_EVENT_PREFIX}released"}):
                continue
            data = record.payload.get("data", {})
            if (data.get("provider_id") == self.pool_id
                    and data.get("resource_key") == self.resource_key):
                if data.get("container_name") != self.container_name:
                    raise OutcomeConflictError(
                        "Podman lifecycle journal changed container name")
                rows.append((record.payload["kind"][len(_EVENT_PREFIX):], data))
        previous = -1
        resource_id = None
        receipts = []
        state = "absent"
        for index, (action, data) in enumerate(rows):
            position = _LIFECYCLE.get(action)
            receipt = data.get("receipt")
            if (position is None or position <= previous
                    or not isinstance(receipt, dict)
                    or receipt.get("operation") != action
                    or not isinstance(receipt.get("receipt_id"), str)
                    or receipt.get("provider_id") != self.pool_id
                    or receipt.get("image_id") != self.image_id):
                raise OutcomeConflictError("Podman lifecycle journal is malformed")
            current_id = receipt.get("resource_id")
            expected_status = {"created": "running", "drained": "exited",
                               "released": "absent"}.get(action)
            if receipt.get("status") != expected_status:
                raise OutcomeConflictError("Podman receipt has invalid provider status")
            if action == "created":
                if not isinstance(current_id, str) or not _CONTAINER_ID.fullmatch(current_id):
                    raise OutcomeConflictError("Podman create receipt has invalid container ID")
                resource_id = current_id
            elif current_id != resource_id:
                raise OutcomeConflictError("Podman lifecycle changed container ID")
            if action == "released" and (index == 0 or rows[index - 1][0] != "drained"):
                raise OutcomeConflictError("Podman release lacks a drain receipt")
            previous = position
            state = action
            receipts.append(dict(receipt))
        return {"state": state, "resource_id": resource_id,
                "receipts": receipts}

    def _inspect_container(self) -> dict[str, Any] | None:
        exists = self._run(["container", "exists", self.container_name],
                           expect_codes={0, 1})
        if exists.returncode == 1:
            return None
        result = self._run(["container", "inspect", self.container_name],
                           expect_codes={0})
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise OutcomeValidationError("Podman inspect returned invalid JSON") from exc
        if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
            raise OutcomeValidationError("Podman inspect returned an invalid container record")
        row = payload[0]
        state = row.get("State")
        config = row.get("Config")
        host_config = row.get("HostConfig")
        mounts = row.get("Mounts")
        network_settings = row.get("NetworkSettings")
        if (not isinstance(state, dict) or not isinstance(config, dict)
                or not isinstance(host_config, dict)
                or not isinstance(mounts, list)
                or not isinstance(network_settings, dict)):
            raise OutcomeValidationError("Podman inspect omitted state or config")
        labels = config.get("Labels")
        if not isinstance(labels, dict):
            raise OutcomeValidationError("Podman inspect omitted labels")
        identifier = row.get("Id")
        image_id = row.get("Image")
        status = state.get("Status")
        if (not isinstance(identifier, str) or not _CONTAINER_ID.fullmatch(identifier[:64])
                or not isinstance(image_id, str)
                or not isinstance(status, str)):
            raise OutcomeValidationError("Podman inspect identity is malformed")
        return {"id": identifier, "image_id": image_id, "status": status,
                "labels": labels, "host_config": host_config,
                "mounts": mounts, "user": config.get("User"),
                "command": config.get("Cmd"),
                "entrypoint": config.get("Entrypoint"),
                "privileged": host_config.get("Privileged"),
                "cap_add": host_config.get("CapAdd"),
                "device_requests": host_config.get("DeviceRequests"),
                "port_bindings": host_config.get("PortBindings"),
                "publish_all_ports": host_config.get("PublishAllPorts"),
                "network_ports": network_settings.get("Ports")}

    def _check_identity(self, container: dict[str, Any]) -> None:
        image_id = self.image_id.removeprefix("sha256:")
        actual_image_id = container["image_id"].removeprefix("sha256:")
        if (actual_image_id != image_id
                or any(container["labels"].get(key) != value
                       for key, value in self._labels.items())):
            raise OutcomeConflictError(
                "Podman name is occupied by a container outside this provider claim")
        host = container.get("host_config")
        if not isinstance(host, dict):
            raise OutcomeConflictError("Podman container omitted sandbox configuration")
        caps = host.get("CapDrop")
        security = host.get("SecurityOpt")
        cap_drop_valid = (
            isinstance(caps, list)
            and all(isinstance(cap, str) for cap in caps)
            and (set(caps) == {"ALL"}
                 or set(caps) == _PODMAN_DEFAULT_CAP_DROP)
        )
        invalid = []
        if host.get("NetworkMode") != "none":
            invalid.append("network mode")
        if host.get("ReadonlyRootfs") is not True:
            invalid.append("read-only root")
        if not cap_drop_valid:
            invalid.append("capability drop set")
        if not isinstance(security, list) or "no-new-privileges" not in security:
            invalid.append("no-new-privileges")
        if host.get("Memory") != 256 * 1024 * 1024:
            invalid.append("memory limit")
        if host.get("NanoCpus") != 500_000_000:
            invalid.append("CPU limit")
        if host.get("PidsLimit") != 64:
            invalid.append("PID limit")
        if host.get("Binds") not in (None, []) or container.get("mounts") != []:
            invalid.append("mounts")
        if host.get("Devices") not in (None, []) or container.get("device_requests") not in (None, []):
            invalid.append("devices")
        if container.get("privileged") is not False:
            invalid.append("privileged mode")
        if container.get("cap_add") not in (None, []):
            invalid.append("added capabilities")
        if (container.get("port_bindings") not in (None, {})
                or container.get("publish_all_ports") is not False
                or container.get("network_ports") not in (None, {})):
            invalid.append("published ports")
        if container.get("user") != "65534:65534":
            invalid.append("user")
        if container.get("command") != list(_NOOP):
            invalid.append("command")
        if container.get("entrypoint") not in (None, "", [], [""]):
            invalid.append("entrypoint")
        if invalid:
            raise OutcomeConflictError(
                "Podman container does not match the required isolated sandbox: "
                + ", ".join(invalid))

    def _run(self, args: list[str], *, expect_codes: set[int]) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                [self.podman, *args], check=False, capture_output=True,
                text=True, timeout=self.timeout_s)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OutcomeStaleError(
                f"Podman operation failed ({type(exc).__name__})") from None
        if len(result.stdout.encode()) > _MAX_OUTPUT or len(result.stderr.encode()) > _MAX_OUTPUT:
            raise OutcomeValidationError("Podman output exceeded its bound")
        if result.returncode not in expect_codes:
            # Do not persist provider stderr; it can include local paths.
            raise OutcomeStaleError(
                f"Podman operation returned status {result.returncode}")
        return result

    def _identity(self) -> str:
        return self._digest(f"{self.intent_id}:{self.pool_id}:{self.resource_key}")

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


__all__ = ["PodmanLocalProvider"]
