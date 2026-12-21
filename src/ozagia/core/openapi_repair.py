"""Review a bounded controller export repair. No live controller or schema writes."""

import difflib
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from ozagia.core import inventory_repair as prior
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _unique, _read
from ozagia.core.work_generation import digest

TOOL = "scripts/gen-controller-openapi.py"
EXPORT = "tools/controller_migration/openapi_working_tree.py"
ARCHIVE = "fb655a7b27d3b8022bdf22daacda775f224e6bc08571e0e516f1cd107fef6236"
DEPS = "49db500a44ebd274b31408a9ccd2ceada1fcf52429dfdf83633cd1837912c36c"
PYTHON = "f8188f8dec8f4ae9865dc6789323327c50bb275a5a301373d675464fdbbf933f"
BEFORE = [
    "48c0ace53438be1cc9565f2bd13f6351f65ce65d8682f139315ec8270b9aeb6d",
    "2aeb53d89b7999e19c31a84b07ad4ae0140f0d4b76ce17aca4eff350166d35fc",
]
AFTER = "5a3007e7c412a881eec76335f2fadd705a5a503adf7c17fa22f483fe2fb2182f"
PACKAGES = """PIL _cffi_backend.cpython-313-x86_64-linux-gnu.so aiohappyeyeballs aiohttp aiosignal
annotated_doc annotated_types anyio asyncvnc.py attr click cross_web cryptography dateutil fastapi
frozenlist graphql httpx idna keysymdef.py multidict nacl numpy opentelemetry propcache pydantic
pydantic_core pygments starlette strawberry typing_extensions.py typing_inspection yarl numpy.libs pillow.libs""".split()
PATHS = ("/api/v1/components/ext/{component_id}", "/api/v1/components/ext/{component_id}/{subpath}")
METHODS = ("delete", "get", "post", "put")
KIND = "openapi-id-repair-v1"
CHECK = "openapi-id-review-v1"
RUN = """import sys,runpy,shutil
sys.path.insert(0,'/deps')
for name in ('controller','scripts','tools'):shutil.copytree('/work/'+name,name)
print(runpy.run_path('tools/controller_migration/openapi_working_tree.py')['render'](),end='')"""
FIX = """    # Included multi-method routes can retain a hash-order-dependent ID.
    for path in ("/api/v1/components/ext/{component_id}",
                 "/api/v1/components/ext/{component_id}/{subpath}"):
        operations = spec["paths"][path]
        extension_methods = sorted(operations)
        if extension_methods != ["delete", "get", "post", "put"]:
            raise ValueError("unexpected extension operations")
        ids = {operations[m]["operationId"] for m in extension_methods}
        if len(ids) == 1:
            stem, _, suffix = ids.pop().rpartition("_")
            if not stem or suffix not in extension_methods:
                raise ValueError("unexpected extension operation ID")
            for method in extension_methods:
                operations[method]["operationId"] = stem + "_" + extension_methods[0]
"""


def require(ok):
    if not ok:
        raise ValueError("unbound OpenAPI repair")


PACKAGE_ROOT = "4787196bb394e9c3a1ebbbf4b61c1edaeb5738a7b685385a533add37cd359ba7"


def dependencies(packages, target):
    # The host's project directory is an alias. Only accept the reviewed destination.
    packages = packages.resolve(strict=True)
    require(sha256(str(packages).encode()).hexdigest() == PACKAGE_ROOT)
    rows = []
    for name in PACKAGES:
        root = packages / name
        require(root.exists() and root.resolve() == root)
        for p in [root] if root.is_file() else root.rglob("*"):
            require(not p.is_symlink())
            if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            rel = p.relative_to(packages)
            raw = p.read_bytes()
            rows.append((str(rel), sha256(raw).hexdigest()))
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_bytes(raw)
    require(
        sha256(json.dumps(sorted(rows, key=lambda row: Path(row[0]))).encode()).hexdigest() == DEPS
    )


def propose(text):
    anchor = "    groups: dict[str, list[tuple[str, str, dict]]] = {}"
    require(text.count(anchor) == 1)
    candidate = text.replace(anchor, FIX + anchor)
    return candidate, "".join(
        difflib.unified_diff(
            text.splitlines(True), candidate.splitlines(True), "a/" + TOOL, "b/" + TOOL
        )
    )


def render(src, deps, seed):
    require(seed in ("1", "2"))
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
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "PYTHONHASHSEED",
        seed,
        "--setenv",
        "OPENBLAS_NUM_THREADS",
        "1",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        sys.base_prefix,
        "/python",
        "--ro-bind",
        deps,
        "/deps",
        "--ro-bind",
        src,
        "/work",
        "--chdir",
        "/tmp",
        "/python/bin/python3.13",
        "-BPS",
        "-c",
        RUN,
    ]
    return subprocess.run(cmd, capture_output=True, check=True, timeout=50).stdout


def attempt(root, folder, packages):
    require(sha256(Path(sys.executable).read_bytes()).hexdigest() == PYTHON)
    raw = original(root, "archive", prior.inventory_review.PIN, "--", "controller", TOOL, EXPORT)
    require(sha256(raw).hexdigest() == ARCHIVE)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        src, deps = Path(tmp) / "source", Path(tmp) / "deps"
        dependencies(packages, deps)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            require(all(m.isfile() or m.isdir() for m in tar))
            tar.extractall(src, filter="data")
        output = []
        for phase in ("before", "after"):
            if phase == "after":
                candidate, patch = propose((src / TOOL).read_text())
                (src / TOOL).write_text(candidate)
            for seed in ("1", "2"):
                output.append(render(src, deps, seed))
        hashes = [sha256(x).hexdigest() for x in output]
        require(hashes == BEFORE + [AFTER, AFTER])
        folder.mkdir(mode=0o700)
        for i, raw in enumerate(output):
            with (folder / f"{i}.json").open("xb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        for directory in (folder, folder.parent):
            fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return dict(hashes=hashes, patch=patch, attempts=1, **prior.LIMITS)


def compare(old, first, second, candidate):
    require(old["paths"].keys() == candidate["paths"].keys())
    for doc in (first, second):
        for path in PATHS:
            require(sorted(doc["paths"][path]) == list(METHODS))
            for method in METHODS:
                op = doc["paths"][path][method]
                expected = old["paths"][path][method]["operationId"]
                require(op["operationId"] != expected)
                op["operationId"] = expected
        require(digest(doc) == digest(candidate))
    ids = [
        op["operationId"]
        for row in candidate["paths"].values()
        for op in row.values()
        if isinstance(op, dict) and "operationId" in op
    ]
    require(len(ids) == len(set(ids)))
    return dict(
        paths=len(candidate["paths"]),
        unique_ids=len(ids),
        repaired_ids=len(PATHS) * len(METHODS),
        remaining_paths=sorted(k for k, v in old["paths"].items() if v != candidate["paths"][k]),
        components_changed=old["components"] != candidate["components"],
    )


def verify(root, folder, proposal):
    def blob(name):
        return original(root, "cat-file", "blob", prior.inventory_review.PIN + ":" + name)

    def parse(raw):
        return json.loads(raw, object_pairs_hook=_unique)

    old = blob(prior.OPENAPI)
    require(
        sha256(old).hexdigest() == prior.SCHEMA
        and not folder.stat().st_mode & 0o077
        and sorted(p.name for p in folder.iterdir()) == [f"{i}.json" for i in range(4)]
    )
    files = [_read(folder, f"{i}.json") for i in range(4)]
    hashes = [sha256(raw).hexdigest() for raw in files]
    _, patch = propose(blob(TOOL).decode())
    require(
        hashes == BEFORE + [AFTER, AFTER]
        and files[2] == files[3]
        and digest(proposal) == digest(dict(hashes=hashes, patch=patch, attempts=1, **prior.LIMITS))
    )
    result = compare(parse(old), *map(parse, files[:3]))
    return dict(
        **result,
        scope="isolated OpenAPI comparison only",
        status="schema_review_required",
        inventory_accepted=False,
        **prior.LIMITS,
    )


def scope():
    return [ARCHIVE, PACKAGE_ROOT, DEPS, PYTHON, digest(Path(__file__).read_text())]


def register(work, stages, member, packages):
    if work.snapshot not in prior.DELIVERY_SNAPSHOTS or "inventory_repair" not in stages:
        return
    parent = stages["inventory_repair"]["verification"]
    root = Path(member["root"])
    key = work.add(
        "ozma-controller",
        KIND,
        scope(),
        lambda: attempt(root, folder, packages),
        parents=[parent],
        heavy=True,
    )
    folder = work.state / ("openapi-" + key)
    if key not in work.results:
        return
    check = work.add(
        "ozma-controller",
        CHECK,
        scope(),
        lambda: verify(root, folder, work.results[key]),
        parents=[key],
        heavy=True,
    )
    if check in work.results:
        stages["openapi_repair"] = dict(proposal=key, verification=check, **work.results[check])


def audit(state, graph, impl, queue, read):
    link = queue.get("openapi_repair")
    if graph["snapshot_digest"] not in prior.DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("openapi_repair")))
    parent = queue["inventory_repair"]["verification"]
    a, b = link["proposal"], link["verification"]
    proposal, check = read(a, KIND), read(b, CHECK)
    require(
        proposal["scope"]["parents"] == {parent: read(parent, prior.CHECK)["digest"]}
        and check["scope"]["parents"] == {a: proposal["digest"]}
        and all(
            r["scope"]["project"] == "ozma-controller" and r["scope"]["inputs"] == digest(scope())
            for r in (proposal, check)
        )
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-controller"]
    result = verify(Path(member["root"]), state / ("openapi-" + a), proposal["result"])
    require(
        check["digest"] == digest(result)
        and digest(link) == digest(dict(proposal=a, verification=b, **result))
    )
