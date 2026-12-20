"""Static public version evidence. Client and provider qualification stay open."""

import ast
from hashlib import sha256
import re

from ozagia.core.plan_evidence import project_files

TASK = "ozma-media:media-fulfilment:Phase7"
PLAN = "docs/media-fulfilment-plan.md"
SOURCE = "controller/jellyfin_compat.py"
TEST = "tests/unit/controller/test_jellyfin_compat.py"
PATHS = (PLAN, SOURCE, TEST)


def extract(files):
    lines = files[PLAN].decode().splitlines()
    (start,) = [
        i
        for i, line in enumerate(lines)
        if line == "### Phase 7 — Jellyfin client compatibility facade"
    ]
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("### Phase 8 "))
    (index,) = [i for i in range(start, end) if "advertises Jellyfin API baseline" in lines[i]]
    (version,) = re.findall(r"baseline (\d+\.\d+\.\d+) in$", lines[index])
    if not lines[index + 1].startswith("`/System/Info/Public`;"):
        raise ValueError("changed public path")
    (builder,) = [
        n
        for n in ast.parse(files[SOURCE]).body
        if isinstance(n, ast.FunctionDef) and n.name == "build_router"
    ]
    (handler,) = [
        n
        for n in builder.body
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "public_server_info"
    ]
    routes = [ast.unparse(d) for d in handler.decorator_list]
    if routes != ["router.get('/System/Info/Public')", "router.get('/emby/System/Info/Public')"]:
        raise ValueError("unexpected public route")
    (result,) = handler.body
    if not isinstance(result, ast.Return) or not isinstance(result.value, ast.Dict):
        raise ValueError("unsupported response")
    fields = [ast.literal_eval(k) for k in result.value.keys]
    if len(set(fields)) != len(fields) or "Version" not in fields:
        raise ValueError("ambiguous response")
    value = result.value.values[fields.index("Version")]
    if ast.literal_eval(value) != version:
        raise ValueError("version mismatch")
    statements = [
        "public_info = client.get('/System/Info/Public')",
        "assert public_info.status_code == 200",
        f"assert public_info.json()['Version'] == '{version}'",
    ]
    (fn,) = [
        n
        for n in ast.parse(files[TEST]).body
        if isinstance(n, ast.FunctionDef)
        and n.name == "test_compat_login_binding_persistence_revocation_and_api_isolation"
    ]
    anchors = []
    for stmt in statements:
        (line,) = [
            n.lineno
            for n in ast.walk(fn)
            if isinstance(n, (ast.Assign, ast.Assert)) and ast.unparse(n) == stmt
        ]
        anchors.append(line)
    if anchors != list(range(anchors[0], anchors[0] + 3)):
        raise ValueError("unbound version check")
    return dict(
        task=TASK,
        version=version,
        plan_line=index + 1,
        route_line=handler.decorator_list[0].lineno,
        version_line=value.lineno,
        test_line=anchors[0],
        inputs={p: sha256(files[p]).hexdigest() for p in PATHS},
        executed=False,
        qualification="unassessed",
        approval=None,
        dispatch_authorized=False,
    )


def verify(files, report):
    lines = {p: [s.strip() for s in files[p].decode().splitlines()] for p in PATHS}
    anchors = [
        (
            PLAN,
            "plan_line",
            ["The compatibility facade advertises Jellyfin API baseline 10.10.7 in"],
        ),
        (
            SOURCE,
            "route_line",
            [
                '@router.get("/System/Info/Public")',
                '@router.get("/emby/System/Info/Public")',
                "async def public_server_info() -> dict[str, Any]:",
            ],
        ),
        (SOURCE, "version_line", ['"Version": "10.10.7",']),
        (
            TEST,
            "test_line",
            [
                'public_info = client.get("/System/Info/Public")',
                "assert public_info.status_code == 200",
                'assert public_info.json()["Version"] == "10.10.7"',
            ],
        ),
    ]
    for path, key, expected in anchors:
        start = report[key] - 1
        if start < 0 or lines[path][start : start + len(expected)] != expected:
            raise ValueError("changed version anchor")
    if (
        report["inputs"] != {p: sha256(files[p]).hexdigest() for p in PATHS}
        or report["task"] != TASK
        or report["version"] != "10.10.7"
        or report["executed"] is not False
        or report["qualification"] != "unassessed"
        or report["approval"] is not None
        or report["dispatch_authorized"] is not False
    ):
        raise ValueError("unbound profile")
    return dict(
        verified=True,
        scope="static public version only",
        executed=False,
        tests=0,
        outstanding=[
            "real desktop client matrix",
            "provider-backed profile",
            "native backend matrix",
        ],
        qualification="unassessed",
        acceptance=None,
        approval=None,
        dispatch_authorized=False,
    )


def register(work, member, git, parent, stages):
    row = stages["requirements"].get(TASK)
    if not row or row.get("criteria") != parent or row["stage"] != "adapter_required":
        return
    scope = [TASK, member["revision"], PATHS]
    key = work.add(
        member["id"],
        "public-version-v1",
        scope,
        lambda: extract(project_files(member, PATHS, git)),
        parents=[parent, row["check"]],
    )
    row.update(observation=key, stage="profile_" + work.records[key]["status"])
    if key not in work.results:
        return
    check = work.add(
        member["id"],
        "public-version-check-v1",
        scope,
        lambda: verify(project_files(member, PATHS, git), work.results[key]),
        parents=[key],
    )
    row.update(verification=check, stage="verification_" + work.records[check]["status"])
    if check in work.results and work.results[check]["verified"]:
        row.update(
            stage="evidence_review",
            qualification="unassessed",
            outstanding=work.results[check]["outstanding"],
        )
