"""Derive minimal read-only source projections for approved offline Python suites."""

import ast
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import tempfile

from ozagia.core.plan_evidence import PINS, project_files
from ozagia.core.round_loop import save
from ozagia.core.work_generation import digest

SUITES = {
    0: "test_routing/test_formats",
    3: "controller/test_media_identity",
    4: "controller/test_delivery_offers",
    5: "controller/test_media_owner_trace_invalidation",
    6: "controller/test_media_workflow",
    8: "controller/test_media_delivery",
}
COUNTS = {0: 82, 3: 6, 4: 11, 5: 3, 6: 21, 8: 14}
MODULES = frozenset(
    "routing.formats routing.model media_identity delivery_offers media_index media_placement media_optimization media_workflow media_workflow_runtime media_tuner media_acquisition media_owner_trace media_delivery".split()
)
PACKAGES = ("pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments", "py.py")
RUN = """import sys,json
sys.path[:0]=['/deps','/work']
import pytest
class Report:
    def __init__(self): self.collected=[]; self.passed=[]; self.failed=[]
    def pytest_collection_finish(self,session): self.collected=[item.nodeid for item in session.items]
    def pytest_runtest_logreport(self,report):
        if report.skipped or hasattr(report,'wasxfail') or (report.when!='call' and report.failed):
            raise RuntimeError('incomplete inventory')
        if report.when=='call': (self.passed if report.passed else self.failed).append(report.nodeid)
report=Report()
code=pytest.main(['-p','no:terminal','-p','no:cacheprovider',sys.argv[1]],plugins=[report])
print(json.dumps(dict(vars(report),code=int(code))))"""


def dependencies(raw, module):
    found = set()
    for node in ast.walk(ast.parse(raw)):
        if isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                if node.level != 1 or not module or not name:
                    raise ValueError("unresolved relative import")
                name = module.rpartition(".")[0] + "." + name
            names = [name]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        for name in names:
            if name.startswith("controller."):
                name = name[len("controller.") :]
            elif not name.startswith("routing."):
                continue
            if name not in MODULES:
                raise ValueError("outside reviewed source set")
            found.add(name)
    return found


def projection(member, phase, git):
    if member["id"] != "ozma-media" or member["revision"] != PINS["ozma-media"][1]:
        raise ValueError("unreviewed member")
    test = "tests/unit/" + SUITES[phase] + ".py"
    files = project_files(member, [test], git)
    pending = dependencies(files[test], None)
    seen = set()
    while pending:
        module = min(pending)
        pending.remove(module)
        seen.add(module)
        path = "controller/" + module.replace(".", "/") + ".py"
        files.update(project_files(member, [path], git))
        pending.update(dependencies(files[path], "controller." + module) - seen)
    return test, files


def run(member, phase, git, packages, scratch, *, overlay=None):
    test, files = projection(member, phase, git)
    if overlay is not None:
        allowed = {
            0: "controller/routing/formats.py",
            4: "controller/delivery_offers.py",
            6: "controller/media_workflow.py",
            8: "controller/media_delivery.py",
        }
        if (
            phase not in allowed
            or not set(overlay) <= {test, allowed[phase]}
            or not set(overlay) <= files.keys()
        ):
            raise ValueError("unreviewed change")
        files.update(overlay)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        for name, raw in files.items():
            path = Path(tmp) / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)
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
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            tmp,
            "/work",
            "--chdir",
            "/work",
            "--clearenv",
            "--setenv",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
            "1",
            "--setenv",
            "USER",
            "fixture",
        ]
        for package in PACKAGES:
            cmd.extend(["--ro-bind", packages / package, "/deps/" + package])
        raw = subprocess.check_output(
            [*cmd, "/usr/bin/python3", "-IB", "-c", RUN, test], timeout=50
        )
    return dict(
        test=test,
        revision=member["revision"],
        inputs={k: sha256(v).hexdigest() for k, v in files.items()},
        result=json.loads(raw),
        approval=None,
        dispatch_authorized=False,
    )


def test_names(raw):
    names = set()
    for node in ast.parse(raw).body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            names.update(
                node.name + "::" + fn.name
                for fn in node.body
                if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_")
            )
    return names


def verify(member, phase, git, record):
    test, files = projection(member, phase, git)
    expected = test_names(files[test])
    result = record["result"]
    ids = result["collected"]
    ok = (
        record["test"] == test
        and record["revision"] == member["revision"]
        and record["approval"] is None
        and record["dispatch_authorized"] is False
        and record["inputs"] == {k: sha256(v).hexdigest() for k, v in files.items()}
        and result["code"] == 0
        and not result["failed"]
        and len(set(ids)) == len(ids) == COUNTS[phase]
        and sorted(ids) == sorted(result["passed"])
        and all(x.startswith(test + "::") for x in ids)
        and {x.split("::", 1)[1].split("[", 1)[0] for x in ids} == expected
    )
    return dict(
        verified=ok,
        tests=len(ids),
        source_functions=len(expected),
        scope="offline unit tests only",
        acceptance=None,
        qualification="unassessed",
        approval=None,
        dispatch_authorized=False,
    )


def register(work, graph, git, packages):
    state = work.state
    plans = json.loads((state / "plan-evidence.json").read_bytes())
    stages = json.loads((state / "implementation.json").read_bytes())
    if plans["snapshot"] != work.snapshot or stages["snapshot"] != work.snapshot:
        raise ValueError("stale requirement inventory")
    parent = plans["jobs"].get("ozma-media", {}).get("criteria")
    if parent not in work.results:
        return
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-media"]
    for phase, suite in SUITES.items():
        task = "ozma-media:media-fulfilment:Phase" + str(phase)
        row = stages["requirements"].get(task)
        if not row or row.get("criteria") != parent or row["stage"] != "adapter_required":
            continue
        scope = [task, suite, digest(RUN), member["revision"]]
        record = work.add(
            "ozma-media",
            "offline-projection-v1",
            scope,
            lambda p=phase: run(member, p, git, packages, state),
            heavy=True,
            parents=[parent, row["check"]],
        )
        row.update(observation=record, stage="suite_" + work.records[record]["status"])
        if record not in work.results:
            continue
        check = work.add(
            "ozma-media",
            "projection-review-v1",
            scope,
            lambda p=phase, k=record: verify(member, p, git, work.results[k]),
            heavy=True,
            parents=[record],
        )
        row.update(verification=check, stage="verification_" + work.records[check]["status"])
        if check in work.results:
            row["stage"] = (
                "evidence_review" if work.results[check]["verified"] else "verification_failed"
            )
            if phase == 8 and work.results[check]["verified"]:
                from ozagia.core.endpoint_review import register as endpoint_review

                endpoint_review(work, member, git, packages, task, row, record, check)
            elif phase in (0, 4, 6) and work.results[check]["verified"]:
                from ozagia.core.numeric_review import register as numeric_review

                numeric_review(work, member, git, packages, task, row, record, check, phase)
    save(state / "implementation.json", stages)
