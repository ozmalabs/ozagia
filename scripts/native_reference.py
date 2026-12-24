"""Offline routing comparison. Run with -IB in the disposable reference venv."""

import hashlib
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("primary", "backup", "remote")
MESSAGES = [{"role": "user", "content": "Return the deployment name."}]


def compare(folder, server):
    from litellm import Router, ServiceUnavailableError
    from ozagia.integrations.ozma._delta import inference_mesh as sdk

    print(sys.version.split()[0], {p: version(p) for p in ("litellm", "openai", "httpx")})
    for path in (Path(__file__), Path(sdk.__file__)):
        print(path.name, hashlib.sha256(path.read_bytes()).hexdigest())
    base = f"http://127.0.0.1:{server.server_port}"

    def dispatch(actor, mesh, key, offer, demand):
        body = json.dumps(dict(model="gpt-4o-mini", messages=MESSAGES)).encode()
        with urlopen(Request(f"{base}/{key}/v1/chat/completions", body), timeout=5) as r:
            reply = json.load(r)
        return dict(
            id=demand["id"],
            offer=key,
            input=reply["usage"]["prompt_tokens"],
            output=reply["usage"]["completion_tokens"],
            elapsed_ms=1,
            result=reply["choices"][0]["message"]["content"],
        )

    for case, down, local, expected in [
        ("healthy", (), False, "primary"),
        ("known-down", ("primary",), False, "backup"),
        ("remote-allowed", NAMES[:2], False, "remote"),
        ("local-only", NAMES[:2], True, None),
        ("unexpected-503", (), False, "primary"),
    ]:
        surprise = case == "unexpected-503"
        server.failed = ("primary",) if surprise else down
        server.calls = []
        # LiteLLM locality is encoded by the operator in the fallback list.
        targets = ["backup"] if local else ["backup", "remote"]
        router = Router(
            model_list=[
                dict(
                    model_name=k,
                    litellm_params=dict(
                        model="openai/gpt-4o-mini",
                        api_base=f"{base}/{k}/v1",
                        api_key="unused",
                        max_retries=0,
                    ),
                )
                for k in NAMES
            ],
            num_retries=0,
            timeout=5,
            fallbacks=[{"primary": targets}],
        )
        try:
            response = router.completion(model="primary", messages=MESSAGES)
            result = response.choices[0].message.content
        except ServiceUnavailableError:
            result = None
        lite_calls = server.calls.copy()
        print(case, "LiteLLM", lite_calls, result, flush=True)
        assert result == ("backup" if surprise else expected)
        assert lite_calls == list(server.failed) + ([result] if result else [])

        server.calls.clear()
        owner = sdk.Mesh(folder / f"{case}.db", clock=lambda: 100)
        graph = sdk.materialize(
            mesh="lab",
            expires_ms=100000,
            models={"chat": dict(context=4096, capabilities=[], quality={"general": 9000})},
            offers={
                k: dict(
                    model="chat",
                    account="shared",
                    pool="pool",
                    system=k,
                    provider="stub",
                    local=k != "remote",
                    enabled=k not in down,
                    disclosure="full",
                    input_rate=1000000,
                    output_rate=1000000,
                    ttft_ms=10 + i * 100,
                    tokens_s=80,
                    switch_ms=0,
                )
                for i, k in enumerate(NAMES)
            },
            pools={"pool": dict(busy=0, slots=4, shadow_per_s=0, queue_ms=0)},
            accounts={"shared": dict(window="day", used=0, budget=3)},
        )
        owner.publish(graph, expected=None)

        def resource(actor):
            resolver = owner.bind(
                actor,
                authorize=lambda *_: True,
                permitted=lambda *_: True,
                admit=lambda *_: True,
                dispatch=dispatch,
                disclosure="full",
                local_only=local,
            )
            return resolver.resolve("inference:lab", actor)

        demand = dict(
            schema=sdk.REQUEST,
            revision=graph["revision"],
            id="first",
            task="general",
            input=2,
            output=1,
            capabilities=[],
            deadline_ms=90000,
        )
        policy = dict(disclosure="full", weights={"latency": 1}, local_only=False)
        route = resource("alice")

        def denied(method):
            try:
                method(demand, policy=policy)
            except LookupError as error:
                assert str(error) == "No eligible inference resource"
            else:
                raise AssertionError("Expected no eligible offer")

        if expected is None:
            denied(route.read)
            denied(route.propose)
            assert not owner.usage("lab") and not server.calls
        else:
            assert route.read(demand, policy=policy)["route"]["offer"] == expected
            assert not owner.usage("lab") and not server.calls
            try:
                reply = route.propose(demand, policy=policy)
            except RuntimeError as error:
                assert surprise and "outcome unknown" in str(error)
            else:
                assert not surprise and reply["result"] == expected
            denied(resource("bob").propose)
            (row,) = owner.usage("lab")
            assert row["reserved"] == 3 and row["actual"] == (None if surprise else 3)
            assert server.calls == [expected]
        print(case, "Ozagia", server.calls, "pending" if surprise else expected)


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        name = self.path.split("/")[1]
        self.server.calls.append(name)
        assert name in NAMES and self.path == f"/{name}/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["messages"] == MESSAGES and body["model"] == "gpt-4o-mini"
        failed = name in self.server.failed
        data = (
            dict(error=dict(message="unavailable", type="server_error"))
            if failed
            else dict(
                id="chatcmpl-stub",
                created=1,
                object="chat.completion",
                model=body["model"],
                choices=[
                    dict(
                        index=0, message=dict(role="assistant", content=name), finish_reason="stop"
                    )
                ],
                usage=dict(prompt_tokens=2, completion_tokens=1, total_tokens=3),
            )
        )
        self.send_response(503 if failed else 200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


if __name__ == "__main__":
    if not sys.flags.isolated or not __debug__:
        sys.exit("Run with -IB and assertions enabled")
    sys.path.insert(0, str(ROOT / "src"))
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Stub) as server:
        os.chdir(tmp)
        os.environ.clear()
        os.environ.update(
            HOME=tmp,
            TMPDIR=tmp,
            LITELLM_LOCAL_MODEL_COST_MAP="True",
            LITELLM_TELEMETRY="False",
            PYTHON_DOTENV_DISABLED="1",
        )
        blocked = []

        def guard(event, args):
            if (event == "socket.connect" and args[1] != server.server_address) or (
                event == "socket.getaddrinfo" and args[0] != "127.0.0.1"
            ):
                blocked.append(event)
                raise PermissionError("Only the fixture is reachable")

        sys.addaudithook(guard)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            compare(Path(tmp), server)
            assert not blocked, blocked
        finally:
            server.shutdown()
