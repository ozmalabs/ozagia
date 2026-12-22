"""Bridge the Ozagia model catalog and host-provisioned SDK inference offers."""

from decimal import Decimal, ROUND_CEILING
import json
import os
import threading
import time
from urllib.parse import urlsplit

from ozagia.core import model_graph as graph, models
from ozagia.integrations.ozma._delta import inference_mesh as sdk


def local_settings(root, path, mesh):
    """Attach a private, already-provisioned database without granting dispatch."""
    if (
        not path.is_absolute()
        or path.is_symlink()
        or not path.is_file()
        or path.resolve().is_relative_to(root.resolve())
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
        or path.parent.stat().st_uid != os.getuid()
        or path.parent.stat().st_mode & 0o077
    ):
        raise ValueError("Expected a private operator database outside the checkout")
    owner = sdk.Mesh(path)
    try:
        owner.snapshot(mesh)
    except LookupError as exc:
        raise ValueError("Unknown mesh") from exc
    principal = f"uid:{os.getuid()}"

    def authorize(actor, identity, operation):
        return (
            actor == principal
            and identity == "inference:" + mesh
            and operation in {"resolve", "capabilities", "read", "settings", "preferences", "usage"}
        )

    return WorkerMesh(
        owner,
        mesh,
        principal,
        authorize=authorize,
        permitted=lambda *_: True,
        admit=lambda *_: False,
        launcher=None,
        disclosure="full",
        local_only=False,
    )


class WorkerMesh:
    """Trusted host adapter: one reservation covers one bounded OpenCode assignment.

    The launcher factory must bind the exact account, system and model and enforce
    provider ceilings. Only the filtered resource result leaves the trusted host.
    """

    def __init__(
        self,
        owner,
        mesh,
        principal,
        *,
        authorize,
        permitted,
        admit,
        launcher,
        disclosure="none",
        local_only=True,
        locks=None,
    ):
        self.owner, self.mesh, self.principal = owner, mesh, principal
        self.authorize, self.permitted, self.admit = authorize, permitted, admit
        self.launcher, self.disclosure = launcher, disclosure
        self.local_only, self.locks = local_only, locks

    def settings(self):
        if self.authorize(self.principal, "inference:" + self.mesh, "settings") is not True:
            raise PermissionError("Inference settings access denied")
        return self.owner.settings(self.mesh, self.principal)

    def save(self, policy, expected):
        self.settings()
        if self.authorize(self.principal, "inference:" + self.mesh, "preferences") is not True:
            raise PermissionError("Inference settings change denied")
        self.owner.preferences(self.mesh, self.principal, policy, expected=expected)
        return self.settings()

    def preview(
        self,
        *,
        task,
        input_limit,
        output_limit,
        deadline_ms,
        settings,
        capabilities=(),
        policy=None,
    ):
        def deny(*_):
            raise PermissionError("Preview cannot dispatch")

        resolver = self.owner.bind(
            self.principal,
            authorize=self.authorize,
            permitted=self.permitted,
            dispatch=deny,
            disclosure=self.disclosure,
            local_only=self.local_only,
            locks=self.locks,
            classify_request=lambda *_: task,
        )
        resource = resolver.resolve("inference:" + self.mesh, self.principal)
        return request(
            resource,
            settings,
            "",
            request_id="preview",
            deadline_ms=deadline_ms,
            input_limit=input_limit,
            output_limit=output_limit,
            task=task,
            capabilities=capabilities,
            policy=policy,
        )

    def run(
        self,
        assignment,
        context,
        *,
        request_id,
        task,
        cwd,
        directory,
        edit_paths,
        cancellation,
        input_limit,
        output_limit,
        deadline_ms,
        settings,
        policy=None,
        verification_retry=False,
        execute=False,
        kind="implementation",
        emit=None,
    ):
        from ozagia.harness.coordinator import Coordinator

        if kind not in ("implementation", "investigation") or (
            kind == "implementation" and not edit_paths
        ):
            raise ValueError("Expected a bounded worker and explicit edit scope")
        if cancellation.requested or not 1 <= assignment.steps <= 32:
            raise ValueError("Stopped or invalid worker allowance")
        classification = sdk.classify(assignment.task, task=task)["task"]

        def dispatch(principal, mesh, key, offer, demand):
            exe = self.launcher(principal, mesh, key, offer, demand)
            remaining = (deadline_ms - time.time_ns() // 1_000_000) / 1000
            if remaining <= 0 or cancellation.requested:
                raise ValueError("Worker cancelled")
            worker = Coordinator(
                str(exe),
                ["--model", offer["model"]],
                emit or (lambda *_: None),
                cancellation,
                directory,
            )
            timer = threading.Timer(remaining, cancellation.cancel)
            timer.start()
            try:
                _, state, text, ident = worker.run(
                    assignment,
                    context,
                    kind,
                    None,
                    bounded=True,
                    edit_paths=edit_paths,
                    cwd=cwd,
                    verification_retry=verification_retry,
                )
            finally:
                timer.cancel()
                timer.join()
            row = json.loads((directory / (ident + ".json")).read_bytes())
            if (
                row["model"] != offer["model"]
                or not row["model_turns"]
                or row["failed_turns"]
                or row["model_turns"] != row["input_usage_observations"]
                or row["model_turns"] != row["output_usage_observations"]
            ):
                raise ValueError("Incomplete worker usage")
            return dict(
                id=request_id,
                offer=key,
                input=row["tokens_in"],
                output=row["tokens_out"],
                elapsed_ms=row["elapsed_ms"],
                result=json.dumps(dict(worker_id=ident, state=state, text=text)),
            )

        resolver = self.owner.bind(
            self.principal,
            authorize=self.authorize,
            permitted=self.permitted,
            dispatch=dispatch,
            disclosure=self.disclosure,
            local_only=self.local_only,
            locks=self.locks,
            classify_request=lambda *_: classification,
            admit=self.admit,
        )
        resource = resolver.resolve("inference:" + self.mesh, self.principal)
        return request(
            resource,
            settings,
            assignment.task,
            request_id=request_id,
            deadline_ms=deadline_ms,
            input_limit=input_limit,
            output_limit=output_limit,
            task=classification,
            capabilities=("tools", "code"),
            policy=policy,
            execute=execute,
        )


def _rate(price):
    if price is None:
        raise ValueError("Unknown token price; supply an explicit deployment rate")
    return int((Decimal(str(price)) * 1_000_000).to_integral_value(rounding=ROUND_CEILING))


def materialize(
    catalog, *, mesh, offers, pools, accounts, expires_ms, external=None, requirements=None
):
    """Use one discovery snapshot. Only trusted operators may publish these inputs."""
    snapshot = graph.graph(catalog.root, catalog=catalog, external=external)
    tasks = {k: graph.requirements(catalog.root, task=k) for k in graph.TASK_PROFILES}
    tasks.update(
        general=graph.Requirements(),
        design=graph.Requirements(capabilities=("reasoning",)),
        escalation=graph.Requirements(capabilities=("reasoning",)),
    )
    tasks.update(requirements or {})
    profiles, bindings = {}, {}
    for key, deployment in offers.items():
        node = snapshot.get(deployment["model"])
        if node is None or node.status != models.STATUS_AVAILABLE or not node.context:
            raise ValueError("Offer requires a discovered model and known context size")
        if node.local is False and deployment["local"]:
            raise ValueError("Remote catalog entry cannot be promoted to local")
        if catalog.settings.local_only and (node.local is not True or not deployment["local"]):
            continue
        offer = dict(deployment)
        for field in ("input", "output"):
            if field + "_rate" not in offer:
                offer[field + "_rate"] = _rate(getattr(node, field + "_cost"))
        quality = {}
        for task, req in tasks.items():
            if graph._filter_reasons(node, req):
                continue
            quality[task] = round(graph._match_score(node, req)[0] * 10000)
        capabilities = [
            *node.capabilities,
            *("tool:" + f for f in node.tool_formats),
            *("in:" + m for m in node.modalities_in),
            *("out:" + m for m in node.modalities_out),
        ]
        profiles[node.id] = dict(
            context=node.context,
            family=node.family,
            source=node.confidence,
            quality=quality,
            capabilities=sorted(set(capabilities)),
        )
        bindings[key] = offer
    return sdk.materialize(
        mesh=mesh,
        models=profiles,
        offers=bindings,
        accounts=accounts,
        pools=pools,
        expires_ms=expires_ms,
    )


def request(
    resource,
    settings,
    text,
    *,
    request_id,
    deadline_ms,
    input_limit,
    output_limit,
    task=None,
    capabilities=(),
    policy=None,
    execute=False,
    expected_revision=None,
):
    """Classify locally. The effect owner resolves prompt data separately by request ID."""
    classification = sdk.classify(text, task=task)
    kind = classification["task"]
    policy = dict(policy or {})
    if settings.local_only:
        policy["local_only"] = True
    preferred = settings.task_model(kind) or settings.default
    if preferred:
        policy["prefer"] = {"model": preferred, **policy.get("prefer", {})}
    setup = resource.capabilities()
    if expected_revision is not None and setup['revision'] != expected_revision:
        raise PermissionError('Inference topology changed')
    if setup["schema"] != sdk.REQUEST:
        raise ValueError("Unsupported inference request schema")
    demand = dict(
        schema=sdk.REQUEST,
        revision=setup["revision"],
        preferences=setup["preferences"],
        id=request_id,
        task=kind,
        input=input_limit,
        output=output_limit,
        capabilities=list(capabilities),
        deadline_ms=deadline_ms,
    )
    result = (resource.propose if execute else resource.read)(demand, policy=policy)
    return {**result, "classification": classification}


def chat_dispatch(resolve):
    """One OpenAI-compatible text call. Trusted host binds endpoint, credentials and exact input."""
    from ozagia.harness import native

    def send(principal, mesh, offer_id, offer, demand):
        endpoint, token, model, prompt = resolve(principal, mesh, offer_id, offer, demand)
        parsed = urlsplit(endpoint)
        loopback = parsed.hostname in {"127.0.0.1", "::1"}
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or (parsed.scheme != "https" and not (loopback and parsed.scheme == "http"))
        ):
            raise ValueError("Expected a trusted HTTPS or loopback inference endpoint")
        start = time.monotonic()
        remaining = (demand["deadline_ms"] - time.time_ns() // 1_000_000) / 1000
        response = native.http_json(
            "POST",
            endpoint.rstrip("/") + "/chat/completions",
            api_key=token,
            attempts=1,
            allow_redirects=False,
            allow_proxies=False,
            deadline=start + remaining,
            timeout_s=remaining,
            body={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": demand["output"],
                "stream": False,
            },
        )
        if response.get("model") != model:
            raise ValueError("Provider returned a different model")
        usage = response["usage"]
        return dict(
            id=demand["id"],
            offer=offer_id,
            result=native._text_answer(response),
            input=usage["prompt_tokens"],
            output=usage["completion_tokens"],
            elapsed_ms=round((time.monotonic() - start) * 1000),
        )

    return send
