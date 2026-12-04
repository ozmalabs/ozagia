"""Real local Podman provider checks; container creation is explicit opt-in."""
from __future__ import annotations

import os
import json
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from ozagia.core.outcomes.capacity import JournalCapacityPool, project_capacity
from ozagia.core.outcomes.errors import OutcomeConflictError, OutcomeTransitionError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.portable_checkpoint import (
    create_checkpoint,
    record_checkpoint,
    replace_attempt_worker,
)
from ozagia.core.outcomes.view import list_view
from ozagia.integrations.outcomes.podman_local import PodmanLocalProvider
from ozagia import outcomes_cli

_PODMAN_49_ALL_CAPS = [
    "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID",
    "CAP_KILL", "CAP_NET_BIND_SERVICE", "CAP_SETFCAP", "CAP_SETGID",
    "CAP_SETPCAP", "CAP_SETUID", "CAP_SYS_CHROOT",
]


def _store(root: Path) -> tuple[OutcomeStore, str]:
    store = OutcomeStore(root)
    intent = store.submit_intent(
        "Verify disposable local provider lifecycle",
        intent_id="podman-check-" + secrets.token_hex(8),
    )["intent_id"]
    return store, intent


def _safe_container(provider: PodmanLocalProvider, *, status: str = "running") -> dict:
    return {
        "id": "b" * 64, "image_id": provider.image_id,
        "status": status, "labels": provider._labels,
        "host_config": {
            "NetworkMode": "none", "ReadonlyRootfs": True,
            "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
            "Memory": 256 * 1024 * 1024, "NanoCpus": 500_000_000,
            "PidsLimit": 64, "Binds": [], "Devices": [],
            "Privileged": False, "CapAdd": [], "DeviceRequests": [],
            "PortBindings": {}, "PublishAllPorts": False,
        },
        "mounts": [], "user": "65534:65534",
        "command": ["python3", "-I", "-S", "-c", "import time; time.sleep(3600)"],
        "entrypoint": None, "privileged": False, "cap_add": [],
        "device_requests": [], "port_bindings": {},
        "publish_all_ports": False, "network_ports": {},
    }


def test_provider_requires_current_zero_work_proof_before_drain(
        tmp_path: Path) -> None:
    # Constructor is intentionally inert; the real Podman test below is opt-in.
    image_id = "a" * 64
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", image_id, pool_id="disposable-pool",
        slot_id="worker-1", podman_executable="/nonexistent/podman",
    )
    with pytest.raises(OutcomeTransitionError, match="provisioned"):
        provider.drain()


def test_provider_session_is_fresh_by_default_and_explicit_when_supplied(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    kwargs = dict(
        store=store, intent_id=intent, resource_key="worker",
        image_id="a" * 64, pool_id="disposable-pool", slot_id="worker-1",
        podman_executable="/nonexistent/podman",
    )
    first = PodmanLocalProvider(**kwargs)
    recovered = PodmanLocalProvider(**kwargs)
    assert first.session_id != recovered.session_id

    explicit = PodmanLocalProvider(**kwargs, session_id="stable-test-session")
    assert explicit.session_id == "stable-test-session"


@pytest.mark.parametrize(("field", "value"), [
    ("privileged", True),
    ("cap_add", ["SYS_ADMIN"]),
    ("device_requests", [{"Driver": "example"}]),
    ("port_bindings", {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]}),
    ("publish_all_ports", True),
    ("network_ports", {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]}),
])
def test_provider_rejects_squatted_labeled_container_with_unsafe_config(
        tmp_path: Path, field: str, value: object) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64, pool_id="disposable-pool",
        slot_id="worker-1", podman_executable="/nonexistent/podman",
    )
    unsafe = _safe_container(provider)
    unsafe[field] = value

    with pytest.raises(OutcomeConflictError, match="required isolated sandbox"):
        provider._check_identity(unsafe)


@pytest.mark.parametrize(("field", "value", "label"), [
    ("Memory", 512 * 1024 * 1024, "memory limit"),
    ("Memory", 0, "memory limit"),
    ("NanoCpus", 1_000_000_000, "CPU limit"),
    ("NanoCpus", 0, "CPU limit"),
    ("PidsLimit", 128, "PID limit"),
    ("PidsLimit", 0, "PID limit"),
])
def test_provider_rejects_container_outside_resource_hard_caps(
        tmp_path: Path, field: str, value: int, label: str) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64, pool_id="disposable-pool",
        slot_id="worker-1", podman_executable="/nonexistent/podman",
    )
    unsafe = _safe_container(provider)
    unsafe["host_config"][field] = value

    with pytest.raises(OutcomeConflictError) as error:
        provider._check_identity(unsafe)
    assert label in str(error.value)


def test_provider_accepts_exact_podman_49_cap_drop_all_normalization(
        tmp_path: Path) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64, pool_id="disposable-pool",
        slot_id="worker-1", podman_executable="/nonexistent/podman",
    )
    normalized = _safe_container(provider)
    normalized["host_config"]["CapDrop"] = list(_PODMAN_49_ALL_CAPS)
    normalized["entrypoint"] = ""
    provider._check_identity(normalized)


@pytest.mark.parametrize("cap_drop", [
    ["CAP_CHOWN"],
    [*_PODMAN_49_ALL_CAPS, "CAP_SYS_ADMIN"],
])
def test_provider_rejects_incomplete_or_expanded_cap_drop_set(
        tmp_path: Path, cap_drop: list[str]) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64, pool_id="disposable-pool",
        slot_id="worker-1", podman_executable="/nonexistent/podman",
    )
    unsafe = _safe_container(provider)
    unsafe["host_config"]["CapDrop"] = cap_drop
    with pytest.raises(OutcomeConflictError, match="required isolated sandbox"):
        provider._check_identity(unsafe)


@pytest.mark.parametrize("stop_loses_response", [False, True])
def test_provider_drain_resumes_after_journaled_zero_work_fence(
        tmp_path: Path, monkeypatch, stop_loses_response: bool) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64,
        pool_id="disposable-pool", slot_id="worker-1",
        podman_executable="/nonexistent/podman",
    )
    container = _safe_container(provider)
    provider.pool.claim(
        provider.slot_id, session_ref=provider.container_name,
        claim_id=f"claim-{provider._identity()[:32]}")
    provider.pool.observe_work(
        provider.slot_id, 0, operation_id="observe-zero")
    provider._record("created", container)
    # Model a crash after durable drain admission, before its provider receipt.
    provider.pool.drain(
        provider.slot_id, operation_id=f"drain-{provider._identity()[:32]}")
    monkeypatch.setattr(provider, "_inspect_container", lambda: container)
    stop_calls = 0

    def fake_run(args, *, expect_codes):
        nonlocal stop_calls
        assert args[0] == "stop"
        stop_calls += 1
        container["status"] = "exited"
        if stop_loses_response and stop_calls == 1:
            raise RuntimeError("simulated lost stop response")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(provider, "_run", fake_run)
    if stop_loses_response:
        with pytest.raises(RuntimeError, match="lost stop response"):
            provider.drain()
    result = provider.drain()
    assert result["state"] == "drained"
    assert result["provider_state"] == "exited"
    assert stop_calls == (1 if stop_loses_response else 1)


def test_provider_release_finishes_slot_release_after_provider_receipt(
        tmp_path: Path, monkeypatch) -> None:
    store, intent = _store(tmp_path)
    provider = PodmanLocalProvider(
        store, intent, "worker", "a" * 64,
        pool_id="disposable-pool", slot_id="worker-1",
        podman_executable="/nonexistent/podman",
    )
    container = _safe_container(provider)
    provider.pool.claim(
        provider.slot_id, session_ref=provider.container_name,
        claim_id=f"claim-{provider._identity()[:32]}")
    provider.pool.observe_work(
        provider.slot_id, 0, operation_id="observe-zero")
    provider._record("created", {**container, "image_id": "a" * 64})
    provider.pool.drain(
        provider.slot_id, operation_id=f"drain-{provider._identity()[:32]}")
    provider._record("drained", {
        **container, "image_id": "a" * 64, "status": "exited",
    })
    provider._record("released", {"id": "b" * 64, "status": "absent"})
    monkeypatch.setattr(provider, "_inspect_container", lambda: None)

    result = provider.release()

    assert result["state"] == "released"
    assert result["capacity"]["state"] == "released"


def test_actual_local_podman_lifecycle_is_journaled_and_isolated(
        tmp_path: Path, monkeypatch, capsys) -> None:
    image_id = os.environ.get("OZAGIA_PODMAN_TEST_IMAGE")
    if not image_id:
        pytest.skip("set OZAGIA_PODMAN_TEST_IMAGE to an existing immutable image ID")
    podman = shutil.which("podman")
    if not podman:
        pytest.skip("Podman executable is unavailable")

    store, intent = _store(tmp_path)
    work = store.add_work(
        intent, "Run bounded work on the managed local pool",
        work_id="podman-home-work")
    enrolled = JournalCapacityPool(
        store, intent, ["host-slot"], pool_id="enrolled-host-pool",
        session_id="host-manager-session",
    )
    enrolled.claim("host-slot", session_ref="host-session",
                   claim_id="host-claim")
    before = project_capacity(
        store, intent, pool_id="enrolled-host-pool")["slots"]["host-slot"]

    resource_key = "worker-" + secrets.token_hex(8)
    provider = PodmanLocalProvider(
        store, intent, resource_key, image_id,
        pool_id="disposable-podman-pool-" + secrets.token_hex(4),
        slot_id="worker-slot", podman_executable=podman,
    )
    try:
        append_receipt = provider._record

        def lose_create_receipt(action, container):
            if action == "created":
                raise RuntimeError("simulated lost create receipt")
            append_receipt(action, container)

        # The provider create/start succeeds, then the coordinator loses its
        # response before the canonical created receipt is appended.
        monkeypatch.setattr(provider, "_record", lose_create_receipt)
        with pytest.raises(RuntimeError, match="lost create receipt"):
            provider.provision()
        monkeypatch.setattr(provider, "_record", append_receipt)

        reopened = PodmanLocalProvider(
            OutcomeStore(tmp_path), intent, resource_key, image_id,
            pool_id=provider.pool_id, slot_id=provider.slot_id,
            podman_executable=podman,
        )
        assert reopened.session_id != provider.session_id
        provisioned = reopened.provision()
        assert provisioned["state"] == "created"
        assert provisioned["provider_state"] == "running"
        assert provisioned["image_id"] == image_id
        assert provisioned["capacity"]["state"] == "active"
        assert provider.inspect()["container_id"] == provisioned["container_id"]

        # Exercise one canonical lifecycle across the managed provider,
        # assignment handoff and the accessible Home list. The provider's
        # process is a bounded no-op; this verifies pool/assignment state
        # management, not task execution inside the container.
        initial_attempt = store.start_attempt(
            intent, work["work_id"], attempt_id="podman-home-attempt",
            worker_ref="worker-before-replacement",
            assignment_ref=provider.container_name,
            baseline_ref="local-baseline", lease_generation=1,
            lease_ref="local-lease-1")
        reopened.observe_work(1, operation_id="observe-assigned-work")
        current_intent = store.materialize().intent(intent)
        checkpoint = create_checkpoint(
            assignment_id=provider.container_name,
            intent_id=intent,
            revision_hash=current_intent.revision_hash,
            worker_id="worker-before-replacement",
            lease_generation=1, checkpoint_seq=1,
            next_node_id="verify", completed_node_ids=["implement"],
            safe_point=True, created_at_ms=time.time_ns() // 1_000_000)
        checkpoint_receipt = record_checkpoint(store, checkpoint)
        replace_attempt_worker(
            store, intent, initial_attempt["attempt_id"],
            checkpoint_ref=checkpoint_receipt["event_ref"],
            replacement_worker_ref="worker-after-replacement",
            lease_generation=2)

        home_store = OutcomeStore(tmp_path)
        home_pool = project_capacity(
            home_store, intent, pool_id=provider.pool_id)["slots"]["worker-slot"]
        home = list_view(home_store)["intents"][0]
        assert home_pool["state"] == "active"
        assert home_pool["work_count"] == 1
        assert home["current_attempt"]["assignment_ref"] == provider.container_name
        assert home["current_attempt"]["worker_ref"] == "worker-after-replacement"
        assert home["current_attempt"]["lease_generation"] == 2
        assert outcomes_cli.main(["list", "--root", str(tmp_path)]) == 0
        rendered = capsys.readouterr().out
        assert (f"assignment {provider.container_name} work={work['work_id']} "
                f"attempt={initial_attempt['attempt_id']} [running]") in rendered
        assert "worker=worker-after-replacement lease=2" in rendered

        create_receipts = [
            record for record in OutcomeStore(tmp_path).materialize().records
            if record.event == "event.appended"
            and record.payload.get("kind") == "provider_podman.created"
        ]
        assert len(create_receipts) == 1
        capacity_claims = [
            record for record in OutcomeStore(tmp_path).materialize().records
            if record.event == "event.appended"
            and record.payload.get("kind") == "capacity.claimed"
            and record.payload.get("data", {}).get("pool_id") == provider.pool_id
        ]
        assert len(capacity_claims) == 1
        inspected = subprocess.run(
            [podman, "container", "inspect", provider.container_name],
            check=True, capture_output=True, text=True, timeout=15,
        )
        config = json.loads(inspected.stdout)[0]
        host_config = config["HostConfig"]
        assert host_config["NetworkMode"] == "none"
        assert host_config["ReadonlyRootfs"] is True
        assert host_config["Memory"] == 256 * 1024 * 1024
        assert host_config["NanoCpus"] == 500_000_000
        assert host_config["PidsLimit"] == 64
        assert config["Mounts"] == []
        assert not host_config.get("Devices")
        assert reopened.inspect()["resource_id"] == provisioned["resource_id"]
        with pytest.raises(OutcomeTransitionError, match="work remains"):
            reopened.drain()
        assert reopened.observe_work(
            0, operation_id="observe-zero-after-restart")["state"] == "active"
        drained = reopened.drain()
        assert drained["state"] == "drained"
        assert drained["provider_state"] == "exited"
        released = reopened.release()
        assert released["state"] == "released"
        assert released["provider_state"] == "absent"
        assert released["capacity"]["state"] == "released"

        after = project_capacity(
            OutcomeStore(tmp_path), intent,
            pool_id="enrolled-host-pool")["slots"]["host-slot"]
        assert after == before
        assert after["claim_id"] == "host-claim"
        assert after["session_ref"] == "host-session"

        kinds = {
            record.payload.get("kind")
            for record in OutcomeStore(tmp_path).materialize().records
            if record.event == "event.appended"
            and record.intent_id == intent
        }
        assert {"provider_podman.created", "provider_podman.drained",
                "provider_podman.released"} <= kinds
    finally:
        # Clean up only the unique test resource, verifying its image and every
        # generated identity label. Do not require the sandbox verifier here:
        # that verifier is exactly what the test may be exercising. Never
        # enumerate or stop unrelated containers.
        current = provider._inspect_container()
        owned = (current is not None
                 and current["image_id"].removeprefix("sha256:")
                 == image_id.removeprefix("sha256:")
                 and all(current["labels"].get(key) == value
                         for key, value in provider._labels.items()))
        if owned:
            assert current is not None
            if current["status"] == "running":
                provider._run(["stop", "--time", "2", provider.container_name],
                              expect_codes={0})
            provider._run(["rm", provider.container_name], expect_codes={0})
