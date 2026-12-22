from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import os
import pytest

from ozagia.integrations.ozma import local_authority as a
from ozagia.core import inventory_brief


def test_host_controls(tmp_path, monkeypatch):
    from ozagia import inventory_review_cli
    from ozagia.core import review_portfolio

    rt = tmp_path / "ozagia-round-runtime"
    rt.mkdir()
    state = tmp_path / "ozagia-rounds"
    state.mkdir()
    monkeypatch.setattr(review_portfolio, "current_portfolio", lambda root: root / "portfolio-v79")
    monkeypatch.setattr(inventory_review_cli, "export", lambda *args: args)
    current, stopped = a.portfolio_callbacks(tmp_path, rt)
    assert current() == (state, tmp_path / "portfolio-v79/graph.json", rt)
    for name in ("STOP", "PAUSE"):
        (state / name).symlink_to("missing")
        assert stopped()
        with pytest.raises(PermissionError):
            current()
        (state / name).unlink()


def setup_provider(tmp_path):
    pytest.importorskip("cryptography", minversion="43")
    tmp_path.chmod(0o700)
    keys = {name: a.identity() for name in ("root", "designation", "review")}
    brief = dict(
        task=inventory_brief.TASK,
        packet="a" * 64,
        snapshot="b" * 64,
        owner=None,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
        evidence=dict.fromkeys(inventory_brief.LABELS, "observed"),
        inventory=dict(
            revision="c" * 40,
            writer_evidence=dict(
                boundaries={"source edits": {}}, project_journal=dict(authority=None)
            ),
        ),
    )
    item = inventory_brief.review_subject(
        brief, dict(sha256=a.digest(brief)), brief["packet"], "d" * 64, dict(runtime="e" * 40)
    )
    export = dict(
        subject=item,
        inventory_brief=brief,
        writer_comparison={
            k: dict(unchanged=True, inventory="x", runtime="x")
            for k in ("source edits", "project journal documentation")
        },
    )
    state = SimpleNamespace(now=10, actor="designation", stop=False, checkpoint=None)
    policy = dict(
        scope="lab",
        epoch=1,
        writer="writer",
        valid_from=5,
        expires_at=100,
        revoked=[],
        **{k: dict(principal=k, key=keys[k][1]) for k in a.inventory.ROLES},
    )

    roles = {
        role: dict(
            uid=100 + i, principal=name, key=keys[name][1] if name in keys else a.identity()[1]
        )
        for i, (role, name) in enumerate(
            [
                ("operator", "root"),
                ("designation", "designation"),
                ("review", "review"),
                ("writer", "writer"),
            ]
        )
    }

    def delegate(epoch=1):
        grant = dict(
            enrollment=a.digest(roles),
            policy=dict(policy, epoch=epoch),
            project="sdk",
            resource="inventory",
            operations=["inspect", "verify"],
            ttl=5,
            binding=a.inventory.subject(export),
            why="test rollback",
        )
        ledger = a.Ledger(tmp_path / "root.db")
        point = ledger.append("lab", a.DELEGATION, grant)
        record = next(x for x in ledger.feed() if x["point"] == point)
        state.checkpoint = (epoch, point)
        return a.delta_events.envelope(record, signer="root", private_key=keys["root"][0])

    def provider():
        return a.LocalAuthority(
            tmp_path,
            issuer="root",
            root_key=keys["root"][1],
            scope="lab",
            checkpoint=lambda: state.checkpoint,
            enrollment=lambda: roles,
            export=lambda: deepcopy(export),
            principal=lambda: state.actor,
            stopped=lambda: state.stop,
            clock=lambda: state.now * 10**9,
        )

    host = provider()
    event = delegate()
    point = host.install(event)

    def decide(role, **kwargs):
        state.actor = role
        options = dict(
            point=state.checkpoint[1],
            evidence=a.digest(role),
            signer=keys[role][0],
            assess=lambda *_: "designate" if role == "designation" else "accept_inventory",
        )
        return host.decide(role, **(options | kwargs))

    return SimpleNamespace(**locals())


def authorize(x, monkeypatch):
    x.decide("designation")
    x.decide("review")
    x.state.actor = "writer"

    def verify(_, pairs):
        return [a.verify(event, principal, key) for event, principal, key in pairs]

    monkeypatch.setattr(a.inventory, "verify", verify)
    with pytest.raises(PermissionError):
        x.host.acquire(x.point, "inspect")
    report = x.host.inspect(x.point, None)
    assert report["approval"] is None and not report["dispatch_authorized"]


@pytest.mark.parametrize(
    "fault", ["none", "substitute", "withdraw", "timeout", "principal", "interrupt"]
)
def test_detached_decision(tmp_path, fault):
    x = setup_provider(tmp_path)
    x.decide("designation")

    def respond(request):
        assert request["delegation"] == x.point and request["role"] == "review"
        assert request["evidence"] == a.digest("review")
        assert len(x.provider().ledger.feed()) == 2
        record = request["record"]
        if fault == "withdraw":
            x.provider().withdraw(x.point, "a" * 64)
        if fault == "timeout":
            x.state.now += 5
        if fault == "principal":
            x.state.actor = "writer"
        if fault == "interrupt":
            raise InterruptedError
        if fault == "substitute":
            record = x.host.ledger.feed()[1]
        return a.delta_events.envelope(record, signer="review", private_key=x.keys["review"][0])

    def decide():
        return x.decide("review", signer=None, detached=respond)

    if fault == "none":
        result = decide()
        assert result == x.decide("review", signer=None, detached=pytest.fail)
        assert len(x.host.ledger.feed()) == 3
    else:
        with pytest.raises(InterruptedError if fault == "interrupt" else PermissionError):
            decide()
        assert len(x.host.ledger.feed()) == 2
        assert "inspection_required" not in [n["kind"] for n in x.host.notifications()]


def test_independent_decisions_and_restart(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    with pytest.raises(PermissionError):
        x.decide("review")
    with pytest.raises(PermissionError):
        x.decide("designation", signer=x.keys["review"][0])
    first = x.decide("designation")
    assert x.decide("designation") == first
    with pytest.raises(PermissionError):
        x.decide("review", evidence=a.digest("designation"))
    authorize(x, monkeypatch)
    again = x.provider()
    assert again.install(x.event) == x.point
    assert [n["kind"] for n in again.notifications()] == [
        "designation_required",
        "review_required",
        "inspection_required",
        "inspection_matched",
    ]
    assert again.notifications(4) == []
    assert len(again.ledger.feed()) == 3
    assert all(not e["dispatch_authorized"] for e in again.notifications())


def test_contention_release_expiry_and_rotation(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)

    def claim(_):
        try:
            return x.provider().acquire(x.point, "inspect")
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as pool:
        (lease,) = [v for v in pool.map(claim, range(2)) if v]
    assert x.host.fenced(lease, x.point, "inspect", lambda f: f) == 1
    with pytest.raises(PermissionError):
        x.host.fenced(lease, x.point, "verify", pytest.fail)
    x.state.stop = True
    with pytest.raises(PermissionError):
        x.host.fenced(lease, x.point, "inspect", pytest.fail)
    x.host.release(lease)
    x.state.stop = False
    second = claim(None)
    assert second.fence == 2
    with pytest.raises(ValueError):
        x.host.fenced(lease, x.point, "inspect", pytest.fail)
    x.state.now += 5
    third = claim(None)
    assert third.fence == 3
    with pytest.raises(ValueError):
        x.host.fenced(second, x.point, "inspect", pytest.fail)
    old = x.state.checkpoint
    successor = x.delegate(2)
    with pytest.raises(PermissionError):
        x.host.fenced(third, x.point, "inspect", pytest.fail)
    x.host.install(successor)
    x.state.checkpoint = old
    with pytest.raises(PermissionError):
        x.host.install(x.event)


@pytest.mark.parametrize("verdict", ["reject", "uncertain"])
def test_objection_survives_restart(tmp_path, verdict):
    x = setup_provider(tmp_path)
    x.decide("designation")
    with pytest.raises(PermissionError):
        x.decide("review", assess=lambda *_: verdict)
    with pytest.raises(PermissionError):
        x.decide("review")
    with pytest.raises(PermissionError):
        x.provider().install(x.event)
    assert x.provider().notifications()[-1]["kind"] == "withdrawn"


@pytest.mark.parametrize("field", ["uid", "key", "principal"])
def test_custody_drift_fences_writer(tmp_path, monkeypatch, field):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)
    lease = x.host.acquire(x.point, "inspect")
    x.roles["writer"][field] = {"uid": 999, "key": a.identity()[1], "principal": "other"}[field]
    with pytest.raises(PermissionError):
        x.provider().fenced(lease, x.point, "inspect", pytest.fail)
    x.host.release(lease)
    with pytest.raises(PermissionError):
        x.provider().acquire(x.point, "inspect")


def test_legacy_signed_grant_requires_reissue(tmp_path):
    x = setup_provider(tmp_path)
    grant = deepcopy(x.event["record"]["ref"])
    del grant["enrollment"]
    grant["policy"]["epoch"] = 2
    ledger = a.Ledger(tmp_path / "legacy.sqlite")
    point = ledger.append("lab", "org.ozagia.local-delegation/1", grant)
    event = a.delta_events.envelope(ledger.feed()[0], signer="root", private_key=x.keys["root"][0])
    x.state.checkpoint = (2, point)
    with pytest.raises(PermissionError):
        x.provider().install(event)
    assert len(x.host.notifications()) == 1


def test_registry_change_at_final_checkpoint(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)
    lease = x.host.acquire(x.point, "inspect")
    calls = []

    def rotate():
        calls.append(1)
        if len(calls) == 2:
            x.roles["review"]["uid"] += 20
        return x.state.checkpoint

    x.host.checkpoint = rotate
    with pytest.raises(PermissionError):
        x.host.fenced(lease, x.point, "inspect", pytest.fail)
    assert len(calls) == 2
    x.host.release(lease)


def test_revoke_active_lease(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)
    lease = x.host.acquire(x.point, "inspect")
    with pytest.raises(PermissionError):
        x.host.withdraw(x.point, "e" * 64)
    x.state.actor = "review"
    x.state.stop = True
    x.host.withdraw(x.point, "e" * 64)
    x.state.actor = "writer"
    x.state.stop = False
    with pytest.raises(PermissionError):
        x.provider().fenced(lease, x.point, "inspect", pytest.fail)
    x.host.release(lease)


def test_expiry_during_last_checkpoint(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)
    x.state.now = 99
    lease = x.host.acquire(x.point, "verify")
    calls = []

    def checkpoint():
        calls.append(1)
        if len(calls) == 2:
            x.state.now = 100
        return x.state.checkpoint

    from dataclasses import replace

    with pytest.raises(PermissionError):
        x.host.fenced(replace(lease, expires_ns=101 * 10**9), x.point, "verify", pytest.fail)
    x.host.checkpoint = checkpoint
    with pytest.raises(PermissionError):
        x.host.fenced(lease, x.point, "verify", pytest.fail)
    assert len(calls) == 2


def test_inspection_wake_retries_after_interruption(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    x.decide("designation")
    assert x.host.on_wake(None) is None
    x.decide("review")

    def interrupted(*args):
        raise InterruptedError

    monkeypatch.setattr(a.inventory, "verify", interrupted)
    x.state.actor = "unrelated"
    with pytest.raises(PermissionError):
        x.host.on_wake(None)
    x.state.actor = "review"
    with pytest.raises(InterruptedError):
        x.host.on_wake(None)
    assert x.host.notifications()[-1]["kind"] == "inspection_required"
    from threading import Barrier

    barrier = Barrier(2)

    def verify(_, pairs):
        barrier.wait(timeout=5)
        return [a.verify(*pair) for pair in pairs]

    monkeypatch.setattr(a.inventory, "verify", verify)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: x.provider().on_wake(None), range(2)))
    assert results.count(None) == 1
    assert x.host.notifications()[-1]["kind"] == "inspection_matched"
    monkeypatch.setattr(a.inventory, "verify", pytest.fail)
    assert x.provider().on_wake(None) is None


def test_withdrawal_during_sandbox(tmp_path, monkeypatch):
    x = setup_provider(tmp_path)
    x.decide("designation")
    x.decide("review")

    def verify(_, pairs):
        x.provider().withdraw(x.point, "f" * 64)
        return [a.verify(*pair) for pair in pairs]

    monkeypatch.setattr(a.inventory, "verify", verify)
    with pytest.raises(PermissionError):
        x.host.on_wake(None)
    assert x.provider().on_wake(None) is None
    assert x.host.notifications()[-1]["kind"] == "withdrawn"
    x.state.actor = "writer"
    with pytest.raises(PermissionError):
        x.host.acquire(x.point, "verify")


def test_restart_after_lost_ack(tmp_path):
    x = setup_provider(tmp_path)
    x.decide("designation")
    x.state.actor = "review"
    seen = {}

    def receive(token, event):
        seen.setdefault(token, event)
        if event["seq"] == 2:
            raise InterruptedError
        return token

    with pytest.raises(InterruptedError):
        x.host.deliver("review", receive)
    assert len(seen) == 2

    def replay(token, event):
        assert seen[token] == event and event["seq"] == 2
        return token

    assert x.provider().deliver("review", replay) == 2
    assert x.provider().deliver("review", pytest.fail) == 2
    with pytest.raises(PermissionError):
        x.host.deliver("writer", pytest.fail)


@pytest.mark.parametrize(
    "fault", ["tamper", "expiry", "rollback", "principal", "operation", "publication", "revocation"]
)
def test_revalidation(tmp_path, monkeypatch, fault):
    x = setup_provider(tmp_path)
    authorize(x, monkeypatch)
    if fault == "tamper":
        x.event["record"]["ref"]["ttl"] = 100
        with pytest.raises(PermissionError):
            x.host.install(x.event)
        return
    if fault == "expiry":
        x.state.now = 100
    if fault == "rollback":
        x.state.now = 9
    if fault == "principal":
        x.state.actor = "review"
    if fault == "publication":
        x.export["writer_comparison"]["source edits"]["unchanged"] = False
    if fault == "revocation":
        x.state.checkpoint = None
    with pytest.raises((PermissionError, ValueError)):
        x.host.acquire(x.point, "dispatch" if fault == "operation" else "inspect")


@pytest.mark.skipif(
    "OZAGIA_AUTHORITY_TEST_SDK" not in os.environ,
    reason="requires pinned SDK Git object and bubblewrap",
)
def test_sdk_roundtrip(tmp_path):
    x = setup_provider(tmp_path)
    x.decide("designation")
    x.decide("review")
    report = x.provider().on_wake(Path(os.environ["OZAGIA_AUTHORITY_TEST_SDK"]))
    assert x.provider().on_wake(None) is None
    assert report["status"] == "matched_external_evidence" and not report["live_handover"]
