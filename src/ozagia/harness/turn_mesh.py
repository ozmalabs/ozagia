"""Local coordinator transport. An existing model selection is the launch authority."""

import hashlib
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from ozagia.core.models import ModelSettings
from ozagia.harness.reasoning import GLIMMER
from ozagia.integrations.ozma.inference_mesh import WorkerMesh, request, sdk

QWEN = "llama-cpp/qwen4-35b-a3b"
LOCAL = (GLIMMER, QWEN)
TASKS = (
    "general",
    "design",
    "code_review",
    "module_build",
    "repo_scan",
    "test_triage",
    "escalation",
)


def local_graph(mesh):
    # Logical launch slots and bootstrap priors, not endpoint discovery or a paid quota.
    return sdk.materialize(
        mesh=mesh,
        expires_ms=10**15,
        models={
            m: dict(
                context=65536,
                capabilities=["tools", "code"],
                quality={task: 5000 for task in TASKS},
            )
            for m in LOCAL
        },
        accounts={"local": dict(window="local", used=0, budget=0)},
        pools={"host": dict(slots=12, busy=0, queue_ms=0, shadow_per_s=0)},
        offers={
            m: dict(
                model=m,
                account="local",
                pool="host",
                system="localhost",
                provider=m.split("/")[0],
                local=True,
                enabled=True,
                disclosure="full",
                input_rate=0,
                output_rate=0,
                switch_ms=0,
                tokens_s=80,
                ttft_ms=1000,
            )
            for m in LOCAL
        },
    )


def default_mesh(root):
    root = Path(root).resolve()
    folder = Path.home() / ".ozagia-inference"
    if folder.resolve().is_relative_to(root) or folder.is_symlink():
        raise PermissionError("Inference state must be outside the workspace")
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise PermissionError("Expected private inference state directory")
    mesh = "local-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:24]
    path = folder / (mesh + ".db")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if not path.is_file() or os.fstat(fd).st_uid != os.getuid() or os.fstat(fd).st_mode & 0o077:
            raise PermissionError("Expected private inference database")
    finally:
        os.close(fd)
    try:
        return _open_mesh(path, mesh)
    except sqlite3.Error as exc:
        raise OSError("Local inference database unavailable") from exc


def _open_mesh(path, mesh):
    owner = sdk.Mesh(path)
    graph = local_graph(mesh)
    try:
        current = owner.snapshot(mesh)
    except LookupError:
        try:
            owner.publish(graph, expected=None)
        except ValueError:
            pass  # A concurrent first launch may have initialized this graph.
        current = owner.snapshot(mesh)
    if current != graph:
        raise PermissionError("Local inference topology changed")
    principal = f"uid:{os.getuid()}"
    return WorkerMesh(
        owner,
        mesh,
        principal,
        authorize=lambda u, i, op: (
            u == principal
            and i == "inference:" + mesh
            and op in {"settings", "preferences", "resolve", "capabilities", "read", "usage"}
        ),
        permitted=lambda u, m, k, o: graph["offers"].get(k) == o,
        admit=lambda *_: False,
        launcher=None,
        disclosure="full",
        local_only=True,
    )


def routed_turn(host, transport, state, exe, options, prompt, emit, *, task, on_dispatch=None, **kwargs):
    """Reserve the pinned model. Only a provisioned host may vary its deployment.

    The launcher must bind the selected account/system and enforce demand ceilings.
    A continued session requires a shared OpenCode session store across launchers.
    """
    model = options[1] if options[0] == "--model" else None
    provisioned = host.launcher is not None
    if not model or (not provisioned and model not in LOCAL):
        raise PermissionError("No bound inference offer")
    cancellation = kwargs["cancellation"]
    ident = uuid4().hex
    graph = None if provisioned else local_graph(host.mesh)
    start = time.monotonic_ns()

    def dispatch(actor, mesh, key, offer, demand):
        if on_dispatch is not None:
            on_dispatch(ident)
        counts = []
        failed = False

        def collect(event, value):
            nonlocal failed
            if event == "Step":
                tokens = value.get("tokens") if isinstance(value, dict) else None
                if isinstance(tokens, dict) and all(
                    type(tokens.get(k)) is int and tokens[k] >= 0 for k in ("input", "output")
                ):
                    counts.append((tokens["input"], tokens["output"]))
                else:
                    failed = True
            elif event == "Agent error":
                failed = True
            emit(event, value)

        launch = host.launcher(actor, mesh, key, offer, demand) if provisioned else exe
        if not launch or cancellation.requested:
            raise PermissionError("Cancelled before launch")
        code = transport(state, str(launch), options, prompt, collect, **kwargs)
        if code or failed or not counts or cancellation.requested:
            raise ValueError("Incomplete local usage")
        return dict(
            id=ident,
            offer=key,
            input=sum(i for i, _ in counts),
            output=sum(o for _, o in counts),
            elapsed_ms=(time.monotonic_ns() - start) // 1000000,
            result="",
        )

    def permitted(actor, mesh, key, offer):
        if offer["model"] != model:
            return False
        if provisioned:
            return host.permitted(actor, mesh, key, offer) is True
        return key == model and offer == graph["offers"][model]

    def admit(actor, mesh, key, demand, selection):
        if cancellation.requested or demand["id"] != ident:
            return False
        if provisioned:
            return host.admit(actor, mesh, key, demand, selection) is True
        return key == model

    resolver = host.owner.bind(
        host.principal,
        authorize=host.authorize
        if provisioned
        else lambda u, i, op: (
            u == host.principal
            and i == "inference:" + host.mesh
            and op in {"resolve", "capabilities", "propose"}
        ),
        permitted=permitted,
        admit=admit,
        classify_request=lambda *_: task,
        dispatch=dispatch,
        local_only=host.local_only if provisioned else True,
        locks=host.locks,
        disclosure=host.disclosure,
    )
    try:
        resource = resolver.resolve("inference:" + host.mesh, host.principal)
        request(
            resource,
            ModelSettings(local_only=host.local_only if provisioned else True),
            "",
            request_id=ident,
            task=task,
            expected_revision=None if provisioned else graph["revision"],
            input_limit=55296,
            output_limit=10240,
            deadline_ms=host.owner.clock() + 86400000,
            policy={"require": {"model": model}},
            capabilities=("code", "tools"),
            execute=True,
        )
    except (LookupError, ValueError, RuntimeError, sqlite3.Error, PermissionError) as exc:
        # An OSError bypasses the planner's malformed-JSON retry and escalation logic.
        label = "Provisioned" if provisioned else "Local"
        raise OSError(f"{label} inference stopped ({ident}): {exc}") from exc
    return 0
