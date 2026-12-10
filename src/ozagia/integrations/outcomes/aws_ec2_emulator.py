"""EC2-compatible disposable capacity provider for a local AWS emulator.

This adapter intentionally refuses non-loopback endpoints. It is an integration
path for an AWS emulator such as Moto Server or LocalStack, not a live AWS
driver and not evidence of cloud credits, spend, or billing behavior.
"""
from __future__ import annotations

import hashlib
import secrets
import configparser
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ozagia.core.outcomes.capacity import JournalCapacityPool
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore

_EVENT_PREFIX = "provider_aws_emulator."
_LIFECYCLE = {"created": 0, "drained": 1, "released": 2}
_TOKEN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"


class AwsEc2EmulatorProvider:
    """Manage one tagged EC2 instance against a loopback emulator endpoint.

    Pass a boto3 EC2 client configured with dummy credentials and a loopback
    ``endpoint_url``. The client is injected so importing Ozagia does not
    require boto3. Create uses EC2's client token and a unique tag set; an
    ambiguous response is reconciled with ``DescribeInstances`` before any
    retry. Drain stops the instance; release terminates it and then releases
    the journal capacity claim.
    """

    def __init__(self, store: OutcomeStore, intent_id: str, resource_key: str,
                 ec2_client: Any, *, pool_id: str, slot_id: str,
                 image_id: str, instance_type: str, subnet_id: str,
                 security_group_ids: list[str], session_id: str | None = None):
        for name, value in (("intent_id", intent_id), ("resource_key", resource_key),
                            ("pool_id", pool_id), ("slot_id", slot_id),
                            ("image_id", image_id), ("instance_type", instance_type),
                            ("subnet_id", subnet_id)):
            self._token(value, name)
        if not isinstance(security_group_ids, list) or not security_group_ids:
            raise OutcomeValidationError("security_group_ids must be a nonempty list")
        for value in security_group_ids:
            self._token(value, "security_group_id")
        if len(set(security_group_ids)) != len(security_group_ids):
            raise OutcomeValidationError("security_group_ids must be unique")
        endpoint = getattr(getattr(ec2_client, "meta", None), "endpoint_url", None)
        parsed = urlsplit(endpoint or "")
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
                "localhost", "127.0.0.1", "::1"}:
            raise OutcomeValidationError(
                "EC2 client endpoint must be a loopback AWS emulator")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise OutcomeValidationError("emulator endpoint must not contain credentials or query data")
        store.materialize().intent(intent_id)
        self.store, self.intent_id, self.resource_key = store, intent_id, resource_key
        self.client, self.pool_id, self.slot_id = ec2_client, pool_id, slot_id
        self.image_id, self.instance_type = image_id, instance_type
        self.subnet_id, self.security_group_ids = subnet_id, tuple(security_group_ids)
        self.session_id = session_id or f"awsemu-{secrets.token_hex(12)}"
        self._token(self.session_id, "session_id")
        self.pool = JournalCapacityPool(store, intent_id, [slot_id],
                                        pool_id=pool_id, session_id=self.session_id)
        self.identity = hashlib.sha256(
            f"{intent_id}:{pool_id}:{resource_key}".encode()).hexdigest()
        self.client_token = self.identity[:64]
        self.tags = {
            "ozagia:provider": "aws-emulator-v1",
            "ozagia:intent": self._digest(intent_id),
            "ozagia:pool": self._digest(pool_id),
            "ozagia:resource": self._digest(resource_key),
        }

    @classmethod
    def from_emulator(cls, store: OutcomeStore, intent_id: str,
                      resource_key: str, *, endpoint_url: str,
                      region_name: str, pool_id: str, slot_id: str,
                      image_id: str, instance_type: str, subnet_id: str,
                      security_group_ids: list[str], session_id: str | None = None,
                      credentials_file: str | Path | None = None,
                      ca_bundle: str | Path | None = None
                      ) -> "AwsEc2EmulatorProvider":
        """Build a boto3 client for an emulator using local-only credentials.

        AWS Emulator generates per-process SigV4 credentials and a CA bundle
        under ``~/.aws/emulator/<port>/``. Pass neither path to use those
        defaults. Plain HTTP loopback emulators such as Moto use dummy keys.
        """
        parsed = urlsplit(endpoint_url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
                "localhost", "127.0.0.1", "::1"}:
            raise OutcomeValidationError("endpoint_url must target a loopback emulator")
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise OutcomeValidationError(
                "install the optional ozagia[aws] dependencies for emulator access") from exc
        kwargs: dict[str, Any] = {
            "endpoint_url": endpoint_url, "region_name": region_name,
        }
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        emulator_dir = Path.home() / ".aws" / "emulator" / str(port)
        credential_path = (Path(credentials_file).expanduser()
                           if credentials_file is not None else
                           emulator_dir / "emulator_credentials")
        ca_path = (Path(ca_bundle).expanduser() if ca_bundle is not None
                   else emulator_dir / "ca.pem")
        if credentials_file is not None or parsed.scheme == "https":
            try:
                parser = configparser.RawConfigParser()
                with credential_path.open(encoding="utf-8") as stream:
                    parser.read_file(stream)
                credentials = parser["default"]
                kwargs["aws_access_key_id"] = credentials["aws_access_key_id"]
                kwargs["aws_secret_access_key"] = credentials["aws_secret_access_key"]
                token = credentials.get("aws_session_token")
                if token:
                    kwargs["aws_session_token"] = token
            except (OSError, KeyError, configparser.Error):
                raise OutcomeValidationError(
                    "emulator credentials file is missing or malformed") from None
        else:
            kwargs["aws_access_key_id"] = "ozagia-emulator"
            kwargs["aws_secret_access_key"] = "ozagia-emulator"
        if ca_bundle is not None or parsed.scheme == "https":
            if not ca_path.is_file():
                raise OutcomeValidationError("emulator CA bundle is missing")
            kwargs["verify"] = str(ca_path)
        client = boto3.client("ec2", **kwargs)
        return cls(store, intent_id, resource_key, client, pool_id=pool_id,
                   slot_id=slot_id, image_id=image_id, instance_type=instance_type,
                   subnet_id=subnet_id, security_group_ids=security_group_ids,
                   session_id=session_id)

    def provision(self) -> dict[str, Any]:
        state = self._state()
        if state["state"] in {"drained", "released"}:
            raise OutcomeTransitionError("released resource cannot be reprovisioned")
        if state["state"] == "created":
            instances = self._lookup()
            if len(instances) != 1:
                raise OutcomeStaleError("journaled EC2 instance is missing or ambiguous")
            instance = instances[0]
            if instance["InstanceId"] != state["resource_id"]:
                raise OutcomeConflictError("EC2 instance differs from create receipt")
            return self.inspect()

        capacity = self.pool.inspect(self.slot_id)
        if capacity["state"] == "available":
            self.pool.claim(self.slot_id, session_ref=self.client_token,
                            claim_id=f"claim-{self.identity[:32]}")
        elif (capacity.get("claim_id") != f"claim-{self.identity[:32]}"
              or capacity.get("session_ref") != self.client_token):
            raise OutcomeConflictError("capacity slot is held by another resource")
        # Recovery may start in a new process after EC2 accepted a create but
        # before its receipt was appended. Always query before creating again;
        # ClientToken alone is not enough to reconcile an uncertain response.
        try:
            matches = self._lookup()
        except Exception:
            raise OutcomeStaleError(
                "EC2 ownership lookup failed before create; reservation remains held") from None
        if len(matches) > 1:
            raise OutcomeConflictError(
                "multiple EC2 instances match this resource; reservation remains held")
        if len(matches) == 1:
            instance = matches[0]
        else:
            try:
                instance = self._create_instance()
            except Exception as exc:
                # A lost response may follow a successful provider operation.
                try:
                    matches = self._lookup()
                except Exception:
                    raise OutcomeStaleError(
                        "EC2 create outcome is ambiguous; lookup failed and reservation remains held") from None
                if len(matches) > 1:
                    raise OutcomeConflictError(
                        "ambiguous EC2 create found multiple instances; reservation remains held") from None
                if len(matches) == 1:
                    instance = matches[0]
                else:
                    # Lookup was complete and empty. Retry once with the same
                    # provider idempotency token; any unresolved failure keeps
                    # the claim held for a later reconciliation.
                    try:
                        instance = self._create_instance()
                    except Exception:
                        raise OutcomeStaleError(
                            f"EC2 create failed ({type(exc).__name__}); reservation remains held") from None
        self._check_instance(instance)
        if instance.get("State", {}).get("Name") == "pending":
            self.client.get_waiter("instance_running").wait(
                InstanceIds=[instance["InstanceId"]])
            instance = self._one()
        if instance.get("State", {}).get("Name") != "running":
            raise OutcomeStaleError("EC2 did not confirm the instance is running")
        self._record("created", instance)
        return self.inspect()

    def inspect(self) -> dict[str, Any]:
        state = self._state()
        instances = self._lookup()
        if len(instances) > 1:
            raise OutcomeConflictError("multiple EC2 instances match this resource")
        instance = instances[0] if instances else None
        if instance is not None:
            self._check_instance(instance)
            if state["resource_id"] and instance["InstanceId"] != state["resource_id"]:
                raise OutcomeConflictError("EC2 instance ID changed after receipt")
        provider_state = instance.get("State", {}).get("Name") if instance else "absent"
        return {"resource_key": self.resource_key, "state": state["state"],
                "provider_state": provider_state, "resource_id": state["resource_id"],
                "capacity": self.pool.inspect(self.slot_id),
                "receipts": state["receipts"], "evidence_scope": "loopback-ec2-emulator"}

    def observe_work(self, count: int, *, operation_id: str) -> dict[str, Any]:
        return self.pool.observe_work(self.slot_id, count, operation_id=operation_id)

    def _ensure_current_drain(self) -> dict[str, Any]:
        """Re-establish a current-session zero-work fence after restart."""
        capacity = self.pool.inspect(self.slot_id)
        if capacity["state"] == "released":
            return capacity
        if not capacity.get("work_known"):
            raise OutcomeTransitionError(
                "current-session work observation is required before release")
        if capacity["work_count"] != 0:
            raise OutcomeTransitionError("work remains; capacity cannot be released")
        if capacity["state"] == "active":
            self.pool.drain(
                self.slot_id,
                operation_id=f"reconcile-drain-{self.identity[:24]}-{self.session_id[:24]}")
        elif (capacity["state"] != "drained"
              or capacity.get("drain_session") != self.session_id):
            raise OutcomeTransitionError(
                "current-session zero-work drain proof is required before release")
        return self.pool.inspect(self.slot_id)

    def drain(self) -> dict[str, Any]:
        state = self._state()
        if state["state"] == "drained":
            return self.inspect()
        if state["state"] != "created":
            raise OutcomeTransitionError("only a created instance can drain")
        capacity = self.pool.inspect(self.slot_id)
        if capacity["state"] == "active":
            if not capacity.get("work_known"):
                raise OutcomeTransitionError("current-session work observation is required")
            self.pool.drain(self.slot_id, operation_id=f"drain-{self.identity[:32]}")
        elif capacity["state"] != "drained" or capacity.get("work_count") != 0:
            raise OutcomeTransitionError("current-session zero-work proof is required")
        instance = self._one()
        if instance["State"]["Name"] == "running":
            self.client.stop_instances(InstanceIds=[instance["InstanceId"]])
            self._waiter("instance_stopped", instance["InstanceId"])
        elif instance["State"]["Name"] == "stopping":
            self._waiter("instance_stopped", instance["InstanceId"])
        instance = self._wait_state("stopped")
        self._record("drained", instance)
        return self.inspect()

    def release(self) -> dict[str, Any]:
        state = self._state()
        if state["state"] == "released":
            capacity = self._ensure_current_drain()
            if capacity["state"] == "drained":
                self.pool.release(self.slot_id, operation_id=f"release-{self.identity[:32]}")
            return self.inspect()
        if state["state"] != "drained":
            raise OutcomeTransitionError("verified provider drain required before release")
        self._ensure_current_drain()
        instance = self._one()
        if instance["State"]["Name"] != "terminated":
            current = instance["State"]["Name"]
            if current not in {"stopped", "stopping", "shutting-down"}:
                raise OutcomeTransitionError("only a stopped instance can be released")
            if current != "shutting-down":
                self.client.terminate_instances(InstanceIds=[instance["InstanceId"]])
            self._waiter("instance_terminated", instance["InstanceId"])
        instance = self._wait_state("terminated")
        self._record("released", instance)
        self.pool.release(self.slot_id, operation_id=f"release-{self.identity[:32]}")
        return self.inspect()

    def _lookup(self) -> list[dict[str, Any]]:
        filters = [{"Name": f"tag:{key}", "Values": [value]}
                   for key, value in sorted(self.tags.items())]
        response = self.client.describe_instances(Filters=filters)
        rows = []
        for reservation in response.get("Reservations", []):
            rows.extend(reservation.get("Instances", []))
        return rows

    def _create_instance(self) -> dict[str, Any]:
        response = self.client.run_instances(
            ImageId=self.image_id, InstanceType=self.instance_type,
            MinCount=1, MaxCount=1, ClientToken=self.client_token,
            NetworkInterfaces=[{
                "DeviceIndex": 0, "SubnetId": self.subnet_id,
                "Groups": list(self.security_group_ids),
                "AssociatePublicIpAddress": False,
            }],
            TagSpecifications=[{
                "ResourceType": "instance",
                "Tags": [{"Key": key, "Value": value}
                         for key, value in sorted(self.tags.items())],
            }],
        )
        instances = response.get("Instances")
        if not isinstance(instances, list) or len(instances) != 1:
            raise OutcomeStaleError("EC2 create returned no unique instance")
        return instances[0]

    def _one(self) -> dict[str, Any]:
        rows = self._lookup()
        if len(rows) != 1:
            raise OutcomeStaleError("expected exactly one owned EC2 instance")
        self._check_instance(rows[0])
        return rows[0]

    def _wait_state(self, wanted: str) -> dict[str, Any]:
        # No hidden long polling: callers can retry inspect after eventual consistency.
        rows = self._lookup()
        if len(rows) != 1:
            raise OutcomeStaleError("EC2 instance state is not uniquely observable")
        instance = rows[0]
        self._check_instance(instance)
        if instance["State"]["Name"] != wanted:
            raise OutcomeStaleError(f"EC2 has not confirmed state {wanted}")
        return instance

    def _waiter(self, name: str, instance_id: str) -> None:
        try:
            self.client.get_waiter(name).wait(
                InstanceIds=[instance_id],
                WaiterConfig={"Delay": 1, "MaxAttempts": 60},
            )
        except Exception:
            raise OutcomeStaleError(
                f"EC2 has not confirmed lifecycle state via {name}") from None

    def _check_instance(self, instance: Mapping[str, Any]) -> None:
        if not isinstance(instance.get("InstanceId"), str):
            raise OutcomeValidationError("EC2 response omitted instance ID")
        tags = {item.get("Key"): item.get("Value")
                for item in instance.get("Tags", []) if isinstance(item, Mapping)}
        if any(tags.get(key) != value for key, value in self.tags.items()):
            raise OutcomeConflictError("EC2 instance ownership tags do not match")
        if instance.get("ImageId") != self.image_id or instance.get("InstanceType") != self.instance_type:
            raise OutcomeConflictError("EC2 instance configuration changed")
        interfaces = instance.get("NetworkInterfaces")
        if not interfaces and instance.get("State", {}).get("Name") == "terminated":
            # AWS and compatible emulators may omit detached interfaces from
            # a terminated instance description. The immutable instance and
            # ownership tags above remain available for release reconciliation.
            return
        if not isinstance(interfaces, list) or len(interfaces) != 1:
            raise OutcomeConflictError("EC2 instance network interface layout changed")
        interface = interfaces[0]
        group_ids = {group.get("GroupId") for group in interface.get("Groups", [])
                     if isinstance(group, Mapping)}
        if (interface.get("SubnetId") != self.subnet_id
                or group_ids != set(self.security_group_ids)
                or interface.get("Association") not in (None, {})
                or interface.get("PublicIpAddress") is not None):
            raise OutcomeConflictError(
                "EC2 instance subnet, security groups, or public-address policy changed")

    def _record(self, action: str, instance: Mapping[str, Any]) -> None:
        instance_id = instance.get("InstanceId")
        receipt = {"receipt_id": f"{action}-{self.identity[:32]}",
                   "operation": action, "provider_id": self.pool_id,
                   "resource_id": instance_id,
                   "status": {"created": "running", "drained": "stopped",
                              "released": "terminated"}[action],
                   "provider": "aws-emulator"}
        self.store.append_event(
            self.intent_id, _EVENT_PREFIX + action,
            {"provider_id": self.pool_id, "resource_key": self.resource_key,
             "receipt": receipt},
            idempotency_key=f"aws-emulator:{self.identity}:{action}")

    def _state(self) -> dict[str, Any]:
        rows = []
        for record in self.store.materialize().records:
            if (record.event != "event.appended" or record.intent_id != self.intent_id
                    or record.payload.get("kind") not in {
                        f"{_EVENT_PREFIX}created", f"{_EVENT_PREFIX}drained",
                        f"{_EVENT_PREFIX}released"}):
                continue
            data = record.payload.get("data", {})
            if data.get("provider_id") == self.pool_id and data.get("resource_key") == self.resource_key:
                rows.append((record.payload["kind"].removeprefix(_EVENT_PREFIX), data.get("receipt")))
        state, resource_id, previous, receipts = "absent", None, -1, []
        for index, (action, receipt) in enumerate(rows):
            expected_status = {"created": "running", "drained": "stopped",
                               "released": "terminated"}.get(action)
            if (action not in _LIFECYCLE or _LIFECYCLE[action] <= previous
                    or not isinstance(receipt, dict)
                    or receipt.get("provider") != "aws-emulator"
                    or receipt.get("provider_id") != self.pool_id
                    or receipt.get("operation") != action
                    or not isinstance(receipt.get("receipt_id"), str)
                    or receipt.get("status") != expected_status):
                raise OutcomeConflictError("AWS emulator lifecycle journal is malformed")
            current_id = receipt.get("resource_id")
            if action == "created":
                resource_id = current_id
            elif current_id != resource_id:
                raise OutcomeConflictError("AWS emulator lifecycle changed instance ID")
            if action == "released" and (index == 0 or rows[index - 1][0] != "drained"):
                raise OutcomeConflictError("AWS emulator release lacks a stop receipt")
            previous, state = _LIFECYCLE[action], action
            receipts.append(dict(receipt))
        return {"state": state, "resource_id": resource_id, "receipts": receipts}

    @staticmethod
    def _token(value: object, name: str) -> None:
        if not isinstance(value, str) or not value or len(value) > 100 or any(c not in _TOKEN for c in value):
            raise OutcomeValidationError(f"{name} is invalid")

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()


__all__ = ["AwsEc2EmulatorProvider"]
