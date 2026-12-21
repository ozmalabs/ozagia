"""Bounded A3 proposal using recorded OpenAPI. Never update controller sources."""

import ast
import difflib
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from ozagia.core import inventory_review, media_regeneration
from ozagia.core.connected_fixture import DELIVERY_SNAPSHOTS, V76 as V76
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _unique
from ozagia.core.work_generation import digest

KIND = "controller-module-repair-v1"
CHECK = "controller-module-verification-v1"
REPORT = "0d2dcc364c7397ff79678e3595b466592fdcbe5dba79fe719e01b56cfc03b622"
ARCHIVE = "947bfab32bf7f33ab240a89dda91b6e5cfe6028cbde3d5af8aa5bc20e90d16ac"
SCHEMA = "20e214a7e4ddd38b0b57f205893bf640d911f04bf688a040ea0b9a741fbda356"
TABLE = "tools/controller_migration/capability_map.py"
BASE = "efd5542ae44d23de3c35c2c5432bf7996571bbaecfd805a0f1d2d712f5ab5969"
PRODUCT = "124d76b1748f87863f800cc8f6ff9407059d33a04c362f4c2aa7df440bcbfb82"
OPENAPI = "docs/controller-migration/openapi-working-tree.json"
NODES = {"/api/v1/nodes": "list_nodes", "/api/v1/nodes/{node_id}": "get_node"}
TOOLS = ("callback_graph", "ownership_map")
LIMITS = dict(approval=None, acceptance=None, dispatch_authorized=False, live_handover=False)


def require(ok):
    if not ok:
        raise ValueError("unbound controller inventory repair")


def propose(text):
    require(sha256(text.encode()).hexdigest() == BASE)
    edits = {
        '    "config": (CORE, P),': '    "core_node_http": (CORE, "registered-node gateway client; proposed for review"),',
        '    "media_optimization_worker": ("media", P),': '    "media_owner_trace": ("media", "I5 media-owner trace fixture; proposed for review"),',
    }
    lines = text.splitlines(True)
    for anchor, addition in edits.items():
        require(lines.count(anchor + "\n") == 1)
        lines.insert(lines.index(anchor + "\n") + 1, addition + "\n")
    candidate = "".join(lines)
    require(sha256(candidate.encode()).hexdigest() == PRODUCT)
    return candidate, "".join(
        difflib.unified_diff(text.splitlines(True), lines, "a/" + TABLE, "b/" + TABLE)
    )


def run(src, out, tool, overlay=None):
    require(tool in TOOLS)
    cmd = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        src,
        "/work",
        "--bind",
        out,
        "/work/docs/controller-migration",
    ]
    if overlay:
        cmd.extend(["--ro-bind", overlay, "/work/" + TABLE])
    return subprocess.run(
        [
            *cmd,
            "--chdir",
            "/work",
            "/usr/bin/python3",
            "-IB",
            "tools/controller_migration/" + tool + ".py",
        ],
        capture_output=True,
        timeout=60,
    )


def evaluate(callback, ownership):
    for report in (callback, ownership):
        inv = report["inventory"]
        require(
            inv["controller_files"] == 372
            and inv["controller_inventory_sha256"] == inventory_review.CURRENT
            and inv["openapi_working_tree_sha256"] == SCHEMA
            and inv["generator_sha256"][TABLE] == PRODUCT
        )
    gate = callback["gate"]
    summary = ownership["summary"]
    require(
        gate["pass"] is True
        and gate["unresolved_core_inversions"] == 0
        and not gate["unassigned_modules"]
        and summary["gate_pass"] is False
        and summary["paths_with_one_owner"] == len(ownership["paths"]) == 963
        and sorted(summary["core_owned_paths_with_rpc_to_capability"]) == sorted(NODES)
    )
    holds = []
    for path, handler in NODES.items():
        row = ownership["paths"][path]
        require(
            row["owner"] == "core"
            and row["handler"] == handler
            and row["methods"] == ["get"]
            and row["resolution"]["rpc_to"] == {"video-streams": ["stream"]}
        )
        holds.append(
            dict(path=path, handler=handler, location=row["location"], provider="video-streams")
        )
    return holds


def attempt(root, state):
    raw = original(
        root,
        "archive",
        inventory_review.PIN,
        "--",
        "controller",
        "tools/controller_migration",
        "scripts/gen-controller-openapi.py",
        "docs/openapi-controller.json",
        "capabilities",
        "docs/media-migration",
    )
    require(sha256(raw).hexdigest() == ARCHIVE)
    schema = original(root, "cat-file", "blob", inventory_review.PIN + ":" + OPENAPI)
    require(sha256(schema).hexdigest() == SCHEMA)
    with tempfile.TemporaryDirectory(dir=state) as scratch:
        tmp = Path(scratch)
        src, out = tmp / "source", tmp / "out"
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            require(all(m.isfile() or m.isdir() for m in tar))
            tar.extractall(src, filter="data")
        (src / "docs/controller-migration").mkdir()
        out.mkdir()
        (out / "openapi-working-tree.json").write_bytes(schema)
        failures = []
        for tool in TOOLS:
            result = run(src, out, tool)
            require(
                result.returncode == 1
                and not result.stdout
                and b"modules without a row: ['core_node_http', 'media_owner_trace']"
                in result.stderr
            )
            failures.append(result.stderr.decode().strip())
        candidate, patch = propose((src / TABLE).read_text())
        overlay = tmp / "proposal.py"
        overlay.write_text(candidate)
        for tool, code in zip(TOOLS, [0, 1], strict=True):
            result = run(src, out, tool, overlay)
            require(result.returncode == code and not result.stderr)
        require((out / "openapi-working-tree.json").read_bytes() == schema)
        reports = [
            json.loads((out / name).read_bytes(), object_pairs_hook=_unique)
            for name in ("callback-graph.json", "ownership-map.json")
        ]
        return dict(
            base=BASE,
            product=PRODUCT,
            patch=patch,
            baseline=failures,
            attempts=1,
            holds=evaluate(*reports),
            recorded_openapi=SCHEMA,
            openapi_refreshed=False,
            callback_pass=True,
            ownership_pass=False,
            status="blocked_core_rpc",
            **LIMITS,
        )


def verify(root, proposal):
    require(digest(proposal) == REPORT)

    def blob(name):
        return original(root, "cat-file", "blob", inventory_review.PIN + ":" + name)

    source = blob(TABLE).decode()
    candidate, patch = propose(source)
    require(patch == proposal["patch"])

    def module_table(text):
        (table,) = [
            n.value
            for n in ast.parse(text).body
            if isinstance(n, ast.AnnAssign)
            and isinstance(n.target, ast.Name)
            and n.target.id == "MODULE_TABLE"
        ]
        rows = {k.value: ast.dump(v) for k, v in zip(table.keys, table.values, strict=True)}
        require(len(rows) == len(table.keys))
        return rows

    old, new = module_table(source), module_table(candidate)
    require(
        new.keys() - old.keys() == {"core_node_http", "media_owner_trace"}
        and old.items() <= new.items()
    )
    handlers = ast.parse(blob("controller/api.py"))
    calls = {}
    for hold in proposal["holds"]:
        (handler,) = [
            n
            for n in ast.walk(handlers)
            if isinstance(n, ast.AsyncFunctionDef)
            and n.name == hold["handler"]
            and "controller/api.py:" + str(n.lineno) == hold["location"]
        ]
        require(
            any(
                isinstance(d, ast.Call)
                and d.args
                and isinstance(d.args[0], ast.Constant)
                and d.args[0].value == hold["path"]
                for d in handler.decorator_list
            )
        )
        refs = {
            n.func.attr: n.lineno
            for n in ast.walk(handler)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id == "streams"
        }
        require(set(refs) == {"stream_url", "stream_type"})
        calls[handler.name] = refs
    return dict(
        status="blocked_core_rpc",
        proposed_modules=sorted(new.keys() - old.keys()),
        source_calls=calls,
        scope="static proposal only; recorded OpenAPI",
        gate_pass=False,
        **LIMITS,
    )


def scope():
    return [ARCHIVE, SCHEMA, REPORT, digest(Path(__file__).read_text())]


def register(work, stages, member):
    if work.snapshot not in DELIVERY_SNAPSHOTS or "media_regeneration" not in stages:
        return
    parent = stages["media_regeneration"]["record"]
    root = Path(member["root"])
    key = work.add(
        "ozma-controller",
        KIND,
        scope(),
        lambda: attempt(root, work.state),
        parents=[parent],
        heavy=True,
    )
    if key not in work.results:
        return
    check = work.add(
        "ozma-controller",
        CHECK,
        scope(),
        lambda: verify(root, work.results[key]),
        parents=[key],
        heavy=True,
    )
    if check in work.results:
        stages["inventory_repair"] = dict(proposal=key, verification=check, **work.results[check])


def audit(graph, impl, queue, read):
    link = queue.get("inventory_repair")
    if graph["snapshot_digest"] not in DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("inventory_repair")))
    parent = queue["media_regeneration"]["record"]
    a, b = link["proposal"], link["verification"]
    proposal, check = read(a, KIND), read(b, CHECK)
    require(
        proposal["scope"]["parents"] == {parent: read(parent, media_regeneration.KIND)["digest"]}
        and check["scope"]["parents"] == {a: REPORT}
        and all(
            r["scope"]["project"] == "ozma-controller" and r["scope"]["inputs"] == digest(scope())
            for r in (proposal, check)
        )
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-controller"]
    verified = verify(Path(member["root"]), proposal["result"])
    require(
        check["digest"] == digest(verified)
        and digest(link) == digest(dict(proposal=a, verification=b, **verified))
    )
