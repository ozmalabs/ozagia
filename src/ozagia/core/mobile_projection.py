"""Check a type-only supplement against the mobile generator's actual input."""

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core import schema_repair as schema
from ozagia.core.migration_delivery import original
from ozagia.core.renewal_review import _read
from ozagia.core.work_generation import digest

KIND = "mobile-path-supplement-v1"
CHECK = "mobile-path-review-v1"
SPEC = "docs/openapi-controller.json"
CLIENT = "mobile/src/api/generated.ts"
TYPES = "mobile/src/api/types.ts"
PACKAGE = "mobile/package.json"
PINS = "scripts/requirements-openapi.txt"
FILES = {
    SPEC: "e8e821b086b20e3d2cc0a703c1fffd19272a40a36a733d85487ff0f2e9c7322d",
    CLIENT: schema.MOBILE,
    TYPES: "2dc535a6e57eda9d2786a9316f3648a5ef7f89d30337b1138e66ae7262d30d9d",
    PACKAGE: "cc3d66c1d47608e3a44a5d90458d3f15217f1b773a3b2888f6866d552bbf0638",
    PINS: "a2fb15172331bb70d215dae1321582edfb2bea7df13ff8b24c0f757855b4b2d0",
}
NODE = "8d296de90627b8f2ecb308ccc2137bf60949c5bd70c079bd945c7e6083f4013c"
TSC = "31eb61464434cfc4cc280177a674523309fc3b15b6eeb319a8a402a15eb978b9"
GAPS = [
    "/api/v1/network/inventory",
    "/api/v1/network/inventory/{scope}/explain",
    "/api/v1/shares/verify",
]
LIMITS = schema.export.prior.LIMITS
REPORT = "329610e0fbc50dd055d3d0ccef89566fe8d102950055c04d6c37692eb0346640"


def require(ok):
    if not ok:
        raise ValueError("unbound mobile projection")


def sources(root):
    files = {}
    for name, pin in FILES.items():
        raw = original(
            root, "cat-file", "blob", schema.export.prior.inventory_review.PIN + ":" + name
        )
        require(sha256(raw).hexdigest() == pin)
        files[name] = raw
    return files


def inspect(files, candidate):
    package = schema.parse(files[PACKAGE])
    require(
        package["scripts"]["gen:api"]
        == "openapi-typescript ../docs/openapi-controller.json -o src/api/generated.ts"
        and package["devDependencies"]["typescript"] == "5.0.4"
    )
    spec = schema.parse(files[SPEC])["paths"]
    require(
        len(spec) == 923
        and len(candidate) == 963
        and all(digest(candidate[p]) == digest(v) for p, v in spec.items())
    )
    expected = {(p, m): v["operationId"] for p, row in spec.items() for m, v in row.items()}
    actual = {}
    path = None
    for line in files[CLIENT].decode().splitlines():
        if match := re.fullmatch(r'    "(/[^"\n]+)": \{', line):
            path = match[1]
        if "operations[" in line:
            match = re.fullmatch(r'        (\w+): operations\["([^"]+)"\];', line)
            require(match and (path, match[1]) not in actual)
            actual[path, match[1]] = match[2]
    require(
        len(actual) == 1110
        and actual.items() <= expected.items()
        and len(expected) == 1113
        and sorted(p for p, m in expected.keys() - actual.keys()) == GAPS
    )
    return spec


def supplement(spec):
    rows = [
        'import type {components} from "./generated";',
        'declare module "./generated" {',
        "  interface paths {",
    ]
    ops = ["  interface operations {"]
    for path in GAPS:
        ((method, op),) = spec[path].items()
        name = op["operationId"]
        rows.append(f'    "{path}": {{ {method}: operations["{name}"] }};')
        params = "path?: never; query?: never"
        responses = '200: { content: { "application/json": Record<string, unknown> } }'
        if path == GAPS[1]:
            params = "path: { scope: string }; query?: { operation?: string }"
            responses += '; 422: { content: { "application/json": components["schemas"]["HTTPValidationError"] } }'
        ops.append(f"    {name}: {{ parameters: {{ {params} }}; responses: {{ {responses} }} }};")
    return "\n".join(rows + ["  }"] + ops + ["  }", "}", ""])


def compile_check(files, spec, lib, scratch, text):
    require(sha256(Path("/usr/bin/node").read_bytes()).hexdigest() == NODE)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        work = Path(tmp)
        ts = work / "ts"
        ts.mkdir()
        inventory = []
        for p in sorted(lib.iterdir()):
            if p.name in ("tsc.js", "_tsc.js") or p.name.endswith(".d.ts"):
                require(not p.is_symlink())
                raw = p.read_bytes()
                (ts / p.name).write_bytes(raw)
                inventory.append((p.name, sha256(raw).hexdigest()))
        require(sha256(json.dumps(inventory).encode()).hexdigest() == TSC)
        for name in (CLIENT, TYPES):
            (work / Path(name).name).write_bytes(files[name])
        tests = [
            'import type {paths, operations} from "./generated";',
            "type Same<A,B> = [A,B] extends [B,A] ? true : false;",
            "type Check<T extends true> = T;",
        ]
        for path, row in spec.items():
            for method, op in row.items():
                name = op["operationId"]
                tests.append(
                    f'export type Test{len(tests)} = Check<Same<paths["{path}"]["{method}"],operations["{name}"]>>;'
                )
        (work / "probe.ts").write_text("\n".join(tests))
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
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            work,
            "/work",
            "--chdir",
            "/work",
            "/usr/bin/node",
            "ts/tsc.js",
            "--strict",
            "--noEmit",
            "--noUnusedLocals",
            "--noUnusedParameters",
            "--noImplicitReturns",
            "--pretty",
            "false",
            "generated.ts",
            "types.ts",
            "probe.ts",
        ]
        baseline = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        errors = baseline.stdout.splitlines()
        require(
            baseline.returncode == 2
            and not baseline.stderr
            and len(errors) == 6
            and all("error TS2339:" in e for e in errors)
        )
        (work / "supplement.d.ts").write_text(text)
        checked = subprocess.run([*cmd, "supplement.d.ts"], capture_output=True, timeout=60)
        require(checked.returncode == 0 and not checked.stdout and not checked.stderr)
        return errors


def attempt(root, state, parent, lib):
    files = sources(root)
    raw = _read(state, "display-" + parent + ".json")
    require(sha256(raw).hexdigest() == schema.PRODUCT)
    spec = inspect(files, schema.parse(raw)["paths"])
    text = supplement(spec)
    return dict(
        text=text, errors=compile_check(files, spec, lib, state, text), attempts=1, **LIMITS
    )


def review(spec, report):
    require(digest(report) == REPORT)
    expected = []
    for path in GAPS:
        ((method, op),) = spec[path].items()
        name = op["operationId"]
        require(f'"{path}": {{ {method}: operations["{name}"] }};' in report["text"])
        expected.extend(
            [
                f"Property '{path}' does not exist on type 'paths'.",
                f"Property '{name}' does not exist on type 'operations'.",
            ]
        )
    require([line.split("error TS2339: ")[-1] for line in report["errors"]] == expected)


def verify(root, result):
    files = sources(root)
    spec = schema.parse(files[SPEC])["paths"]
    review(spec, result)
    # Cross-check operation declarations, independently of the path parser.
    text = files[CLIENT].decode().split("export interface operations {", 1)[1]
    names = re.findall(r"^    (\w+): \{$", text, re.M)
    wanted = [
        op["operationId"] for path, row in spec.items() if path not in GAPS for op in row.values()
    ]
    require(sorted(names) == sorted(wanted) and len(names) == 1110)
    return dict(
        status="generator_review_required",
        paths=923,
        existing_operations=1110,
        checked_operations=1113,
        missing=GAPS,
        compiler="5.9.3",
        project_compiler="5.0.4",
        project_build=False,
        scope="offline type supplement only; migration-only paths excluded",
        **LIMITS,
    )


def scope():
    return [FILES, NODE, TSC, REPORT, digest(Path(__file__).read_text())]


def register(work, stages, member, lib):
    if work.snapshot not in schema.export.prior.DELIVERY_SNAPSHOTS or "schema_repair" not in stages:
        return
    root = Path(member["root"])
    parent = stages["schema_repair"]
    key = work.add(
        "ozma-controller",
        KIND,
        scope(),
        lambda: attempt(root, work.state, parent["proposal"], lib),
        parents=[parent["verification"]],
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
        stages["mobile_projection"] = dict(proposal=key, verification=check, **work.results[check])


def audit(graph, impl, queue, read):
    link = queue.get("mobile_projection")
    if graph["snapshot_digest"] not in schema.export.prior.DELIVERY_SNAPSHOTS:
        require(link is None)
        return
    require(isinstance(link, dict) and digest(link) == digest(impl.get("mobile_projection")))
    parent = queue["schema_repair"]["verification"]
    a, b = link["proposal"], link["verification"]
    row, check = read(a, KIND), read(b, CHECK)
    require(
        row["scope"]["parents"] == {parent: read(parent, schema.CHECK)["digest"]}
        and check["scope"]["parents"] == {a: REPORT}
        and all(
            r["scope"]["project"] == "ozma-controller" and r["scope"]["inputs"] == digest(scope())
            for r in (row, check)
        )
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-controller"]
    verified = verify(Path(member["root"]), row["result"])
    require(
        check["digest"] == digest(verified)
        and digest(link) == digest(dict(proposal=a, verification=b, **verified))
    )
