import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ozagia.core import models
from ozagia.integrations.ozma import inference_mesh as bridge


def test_default_local_turns_share_policy_and_settle_once(tmp_path, monkeypatch):
    from ozagia.harness import coordinator, turn_mesh
    from ozagia.harness.agent_workflow import AgentWorkflow
    from ozagia.harness.terminal_workspace import Workspace
    from ozagia.integrations.opencode import inference

    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(inference, "default_model", lambda *_: turn_mesh.GLIMMER)
    calls = []

    def transport(state, exe, options, prompt, emit, **kwargs):
        calls.append(options[1])
        emit("Step", {"tokens": {"input": 100, "output": 20}})
        emit(
            "Ozagia",
            json.dumps(
                {
                    "goal": "Inspect fixture",
                    "workers": [{"title": "Inspect", "task": "Read fixture"}],
                }
            )
            if len(calls) == 1
            else "Finished",
        )
        return 0

    monkeypatch.setattr(coordinator, "run_turn", transport)
    flow = AgentWorkflow(Workspace(root), "opencode", [], lambda *_: None)
    flow.submit("Inspect fixture")
    host = turn_mesh.default_mesh(root)
    rows = host.owner.usage(host.mesh)
    assert calls == [turn_mesh.GLIMMER] * 2
    assert {row["decision"]["demand"]["task"] for row in rows} == {"design", "repo_scan"}
    assert all(row["receipt"]["input"] == 100 for row in rows)
    host.save({"locks": {"design": turn_mesh.QWEN}}, None)
    with pytest.raises(OSError, match="Local inference stopped"):
        flow.submit("Inspect again")
    assert len(calls) == 2


def test_default_mesh_concurrent_start_and_cancellation(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from ozagia.harness import coordinator, turn_mesh

    monkeypatch.setenv('HOME', str(tmp_path))
    root = tmp_path / 'repo'
    with ThreadPoolExecutor(max_workers=4) as workers:
        hosts = list(workers.map(turn_mesh.default_mesh, [root] * 4))
    assert len({h.owner.path for h in hosts}) == 1
    host = hosts[0]
    cancel = coordinator.WorkerCancellation()

    def transport(*args, **kwargs):
        cancel.cancel()
        return 1

    def launch():
        turn_mesh.routed_turn(host, transport, None, 'pinned', ['--model', turn_mesh.GLIMMER],
                              'inspect', lambda *_: None, task='repo_scan', cancellation=cancel)

    with pytest.raises(OSError, match='unknown'):
        launch()
    with pytest.raises(OSError, match='denied'):
        launch()
    row, = hosts[1].owner.usage(host.mesh)
    assert row['actual'] is None


def test_default_project_turn_keeps_unknown_usage_reserved(tmp_path, monkeypatch):
    from ozagia.harness import coordinator, project_runner, turn_mesh

    monkeypatch.setenv("HOME", str(tmp_path))
    host = turn_mesh.default_mesh(tmp_path / "repo")
    calls = []

    def transport(state, exe, options, prompt, emit, **kwargs):
        calls.append((exe, options[1], kwargs["env"]["OZAGIA_EDIT_TICKET"]))
        emit("Step", {"reason": "stop"})
        return 0

    with pytest.raises(OSError, match="unknown"):
        turn_mesh.routed_turn(
            host,
            transport,
            None,
            "pinned",
            ["--model", project_runner.MODEL],
            "PRIVATE_SENTINEL",
            lambda *_: None,
            task="module_build",
            cancellation=coordinator.WorkerCancellation(),
            env={"OZAGIA_EDIT_TICKET": "ticket"},
        )
    assert calls == [("pinned", turn_mesh.QWEN, "ticket")]
    (row,) = host.owner.usage(host.mesh)
    assert row["actual"] is None and "PRIVATE_SENTINEL" not in repr(row)


def test_browser_mesh_change_requires_bound_review_and_fresh_sign_in():
    from types import SimpleNamespace as NS
    from ozagia import console

    writes = []
    grants = set()
    current = dict(mesh="lab", principal="operator", revision=None)

    def rpc(op, **fields):
        if op == "inference_preferences":
            return current
        if op == "inference_route_preview":
            return {"available": True}
        assert op == "set_inference_preferences"
        writes.append(fields)
        return fields

    oidc = NS(
        has_reauth=lambda s, d: d in grants,
        consume_reauth=lambda s, d: d in grants and grants.remove(d) is None,
    )
    state = NS(
        public_read_only=False,
        allow_remote_writes=True,
        agent_bridge=NS(mesh_settings=rpc),
        oidc=oidc,
    )
    handler = NS(server=NS(state=state))
    caller = NS(mode="oidc", session=NS(session_id="id"), grants=NS(system_allowed=True))

    def send(op, **body):
        return console._ConsoleHandler._dispatch_write(
            handler, "/api/system/inference/mesh/" + op, body, caller
        )

    policy = {"local_only": True}
    preview = send("preview", policy=policy, expected=None, task="general", input=50, output=20)
    digest = preview["binding_digest"]
    change = dict(policy=policy, expected=None, binding_digest=digest)
    with pytest.raises(console.RequestError):
        send("select", **change)
    grants.add(digest)
    with pytest.raises(console.RequestError):
        send("select", **dict(change, policy={}))
    current["mesh"] = "other"
    with pytest.raises(console.RequestError):
        send("select", **change)
    current["mesh"] = "lab"
    assert not writes
    assert send("select", **change)["binding"] == ["lab", "operator"]
    with pytest.raises(console.RequestError):
        send("select", **change)
    assert len(writes) == 1


def test_worker_route_settings_and_incomplete_usage(tmp_path, monkeypatch):
    from ozagia.harness import coordinator
    from ozagia.harness.agent_service import AgentService

    root = tmp_path / "repo"
    root.mkdir()
    tmp_path.chmod(0o700)
    path = tmp_path / "mesh.db"
    owner = bridge.sdk.Mesh(path)
    path.chmod(0o600)
    model = "local/chat"
    deadline = time.time_ns() // 1_000_000 + 60000
    graph = bridge.sdk.materialize(
        mesh="pilot",
        expires_ms=deadline,
        models={
            model: dict(context=5000, capabilities=["tools", "code"], quality={"general": 9000})
        },
        offers={
            "desk": dict(
                model=model,
                account="a",
                pool="gpu",
                system="desk",
                provider="local",
                local=True,
                enabled=True,
                disclosure="full",
                input_rate=0,
                output_rate=0,
                ttft_ms=10,
                tokens_s=80,
                switch_ms=0,
            )
        },
        pools={"gpu": dict(busy=0, slots=1, shadow_per_s=1, queue_ms=0)},
        accounts={"a": dict(window="day", used=0, budget=0)},
    )
    owner.publish(graph, expected=None)
    service = AgentService(
        root, "stub", [], inference_mesh=bridge.local_settings(root, path, "pilot")
    )

    def rpc(op, **kwargs):
        return service.handle(dict(protocol=1, op=op, **kwargs))

    assert rpc("inference_preferences")["revision"] is None
    prefs = dict(locks={"general": model}, disclosure="full")
    assert rpc("set_inference_preferences", policy=prefs, expected=None)["policy"] == prefs
    with pytest.raises(ValueError):
        rpc("set_inference_preferences", policy={}, expected=None)
    assert (
        rpc("inference_route_preview", task="general", input=100, output=20, deadline_ms=deadline)[
            "route"
        ]["offer"]
        == "desk"
    )
    assert not owner.usage("pilot")

    def turn(state, exe, options, prompt, emit, **kwargs):
        assert options[1] == model and exe == "pinned"
        emit("Ozagia", "finished")
        emit(
            "Step",
            {"reason": "stop", "tokens": {"input": 12, "output": 3}}
            if "complete usage" in prompt
            else {},
        )
        return 0

    monkeypatch.setattr(coordinator, "run_turn", turn)
    host = bridge.WorkerMesh(
        owner,
        "pilot",
        f"uid:{os.getuid()}",
        authorize=lambda *_: True,
        permitted=lambda *_: True,
        admit=lambda *_: True,
        launcher=lambda *_: "pinned",
    )

    def run(text, ident):
        return host.run(
            coordinator.Assignment("Inspect", text, 2),
            "",
            request_id=ident,
            task="general",
            cwd=root,
            directory=tmp_path / "workers",
            edit_paths=(),
            cancellation=coordinator.WorkerCancellation(),
            input_limit=100,
            output_limit=20,
            deadline_ms=deadline,
            settings=models.ModelSettings(),
            kind="investigation",
            execute=True,
        )

    assert "route" not in run("complete usage", "a")
    with pytest.raises(RuntimeError, match="unknown"):
        run("missing", "b")
    assert {row["request"]: row["actual"] for row in owner.usage("pilot")} == {"a": 0, "b": None}


def test_catalog_to_mesh_and_account_dispatch(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))

    def discover(argv, timeout):
        return subprocess.CompletedProcess(argv, 0, "openai/gpt-5\n9router/gpt-6.3-astra\n", "")

    cat = models.catalog(tmp_path, runner=discover)
    now = time.time_ns() // 1_000_000
    offer = dict(
        model="openai/gpt-5",
        account="first",
        pool="api",
        system="east",
        provider="openai",
        local=False,
        ttft_ms=100,
        tokens_s=30,
        switch_ms=0,
        disclosure="full",
        enabled=True,
    )
    mesh = bridge.sdk.Mesh(tmp_path / "mesh.db")
    config = dict(
        mesh="lab",
        offers={"standard": offer, "alternate": dict(offer, account="second", system="west")},
        accounts={k: dict(budget=100000, used=0, window="week") for k in ("first", "second")},
        pools={"api": dict(slots=2, busy=0, queue_ms=0, shadow_per_s=0)},
        expires_ms=now + 60000,
    )
    graph = bridge.materialize(cat, **config)
    assert graph["offers"]["standard"]["input_rate"] > 0
    assert graph["models"]["openai/gpt-5"]["quality"]["design"] > 0
    assert mesh.publish(graph, expected=None) == graph["revision"]
    assert mesh.snapshot("lab") == graph
    mesh.preferences(
        "lab",
        "user",
        dict(prefer={"account": "second"}, locks={"design": "openai/gpt-5"}),
        expected=None,
    )
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    dict(
                        model="gpt-5",
                        usage=dict(prompt_tokens=10, completion_tokens=3),
                        choices=[dict(finish_reason="stop", message=dict(content="answer"))],
                    )
                ).encode()
            )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def resolve(user, mesh, key, binding, demand):
            assert (user, mesh, key, binding["account"], demand["id"]) == (
                "user",
                "lab",
                "alternate",
                "second",
                "req",
            )
            return (
                f"http://127.0.0.1:{server.server_port}/v1",
                None,
                "gpt-5",
                "Design a distributed scheduler",
            )

        resource = mesh.bind(
            "user",
            authorize=lambda *_: True,
            permitted=lambda *_: True,
            admit=lambda *_: True,
            disclosure="full",
            dispatch=bridge.chat_dispatch(resolve),
        ).resolve("inference:lab", "user")

        def ask(**kw):
            return bridge.request(
                resource,
                cat.settings,
                "Design a distributed scheduler",
                request_id="req",
                deadline_ms=now + 30000,
                input_limit=100,
                output_limit=30,
                **kw,
            )

        try:
            preview = ask(policy={"disclosure": "full"})
            assert not calls and preview["route"]["offer"] == "alternate"
            assert preview["classification"]["task"] == "design"
            result = ask(execute=True)
            assert result["result"] == "answer" and "route" not in result
            assert len(calls) == 1 and calls[0]["model"] == "gpt-5"
            assert "distributed scheduler" not in json.dumps(mesh.usage("lab"))
        finally:
            server.shutdown()
            thread.join()
    with pytest.raises(ValueError, match="context"):
        bridge.materialize(
            cat, **{**config, "offers": {"unknown": dict(offer, model="9router/gpt-6.3-astra")}}
        )
