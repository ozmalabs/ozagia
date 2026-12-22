import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ozagia.integrations.ozma import inference_accounts as accounts
from ozagia.integrations.ozma._delta.inference_mesh import Mesh, materialize


def _graph():
    return materialize(
        mesh="demo",
        expires_ms=10000,
        models={"m": {"context": 1000, "capabilities": [], "quality": {}}},
        accounts={
            "a": {"budget": 100, "used": 0, "window": "w", "token_limit": 1000, "tokens_used": 0}
        },
        pools={"p": {"slots": 1, "busy": 0, "queue_ms": 0, "shadow_per_s": 1}},
        offers={
            "o": {
                "model": "m",
                "account": "a",
                "pool": "p",
                "system": "s",
                "provider": "x",
                "local": False,
                "input_rate": 1,
                "output_rate": 1,
                "ttft_ms": 1,
                "tokens_s": 1,
                "switch_ms": 0,
                "disclosure": "none",
                "enabled": True,
            }
        },
    )


def test_signed_allowance_ingests_and_replay_fails(tmp_path):
    owner = Mesh(tmp_path / "mesh.db", clock=lambda: 100)
    graph = _graph()
    owner.publish(graph, expected=None)
    private = Ed25519PrivateKey.generate()
    event = accounts.advertisement(
        mesh="demo",
        account="a",
        sequence=1,
        observed_ms=90,
        expires_ms=500,
        window="w",
        budget=80,
        used=12,
        token_limit=800,
        tokens_used=50,
        signer="operator",
        private_key=private,
    )
    rev = accounts.ingest(
        owner,
        graph,
        {"a": event},
        mesh="demo",
        signer="operator",
        key=private.public_key(),
        expected=graph["revision"],
        ceilings={"a": {"budget": 100, "token_limit": 1000}},
    )
    assert owner.snapshot("demo")["accounts"]["a"]["used"] == 12
    assert owner.snapshot("demo")["expires_ms"] == 500
    changed = accounts.advertisement(
        mesh="demo",
        account="a",
        sequence=1,
        observed_ms=90,
        expires_ms=500,
        window="w",
        budget=70,
        used=12,
        token_limit=800,
        tokens_used=50,
        signer="operator",
        private_key=private,
    )
    with pytest.raises(ValueError):
        accounts.ingest(
            owner,
            owner.snapshot("demo"),
            {"a": changed},
            mesh="demo",
            signer="operator",
            key=private.public_key(),
            expected=rev,
            ceilings={"a": {"budget": 100, "token_limit": 1000}},
        )


def test_signed_allowance_moves_pinned_turn_between_hosts(tmp_path):
    from ozagia.harness import coordinator, turn_mesh
    from ozagia.harness.agent_service import AgentService, mesh_usage
    from ozagia.integrations.ozma.inference_mesh import WorkerMesh

    owner = Mesh(tmp_path / "mesh.db", clock=lambda: 100)
    graph = turn_mesh.local_graph("demo")
    data = {k: v for k, v in graph.items() if k not in ("schema", "revision")}
    base = data["offers"][turn_mesh.GLIMMER]
    data["offers"] = {
        "first": base,
        "second": dict(base, account="backup", system="west", tokens_s=40),
    }
    data["accounts"]["backup"] = dict(data["accounts"]["local"])
    graph = materialize(**data)
    owner.publish(graph, expected=None)
    launched = []

    def transport(state, exe, options, prompt, emit, **kwargs):
        launched.append((exe, options[1]))
        emit("Step", {"tokens": {"input": 10, "output": 5}})
        emit("Ozagia", "ok")
        return 0

    host = WorkerMesh(
        owner,
        "demo",
        "operator",
        authorize=lambda *_: True,
        permitted=lambda *_: True,
        admit=lambda *_: True,
        launcher=lambda u, m, k, o, d: o["system"],
    )
    service = AgentService(tmp_path, "unused", [], inference_mesh=host)

    def run():
        turn_mesh.routed_turn(
            service.turn_mesh,
            transport,
            None,
            "unused",
            ["--model", turn_mesh.GLIMMER],
            "private",
            lambda *_: None,
            task="module_build",
            cancellation=coordinator.WorkerCancellation(),
        )

    run()
    private = Ed25519PrivateKey.generate()
    cap = dict(budget=0, token_limit=65551)

    def ingest(seq, external):
        event = accounts.advertisement(
            mesh="demo",
            account="local",
            sequence=seq,
            observed_ms=90,
            expires_ms=500,
            window="local",
            used=0,
            tokens_used=external,
            signer="billing",
            private_key=private,
            **cap,
        )
        current = owner.snapshot("demo")
        accounts.ingest(
            owner,
            current,
            {"local": event},
            mesh="demo",
            signer="billing",
            key=private.public_key(),
            expected=current["revision"],
            ceilings={"local": cap},
        )

    ingest(2, 0)
    assert owner.snapshot("demo")["accounts"]["local"]["tokens_used"] == 0
    run()
    ingest(3, 1)
    with pytest.raises(ValueError):
        ingest(1, 0)
    run()
    assert launched == [(name, turn_mesh.GLIMMER) for name in ("localhost", "localhost", "west")]
    assert mesh_usage(host)["settled"] == 3
    host.admit = lambda *_: False
    with pytest.raises(OSError, match="denied"):
        run()
    assert len(launched) == 3
