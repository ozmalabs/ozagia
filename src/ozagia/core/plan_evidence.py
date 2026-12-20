"""Decompose pinned plan sections and run only explicitly registered offline probes."""

import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile

from ozagia.core.coverage_probe import change
from ozagia.core.round_loop import save
from ozagia.core.supervised import propose

PINS = {
    "ozmaos": ("ozmads", "2fde1329b4828c9b948b7a3ca8847c6df83422e6"),
    "ozma-media": ("media-fulfilment", "853bd0e8f3357160cf5a8becd131046bb67aa4cf"),
}
MEDIA = "controller/media_contracts.py"
TEST = "tests/unit/controller/test_media_contracts.py"
SQLITE = [
    "providers/sqlite_reference.py",
    "providers/test_sqlite_reference.py",
    "docs/test-vectors/storage-provider-v1.json",
    "docs/test-vectors/storage-request-id-conflict-v1.json",
    "docs/test-vectors/file-entry-move-v1.json",
]


def section(lines, task):
    start = task["line"] - 1
    if not 0 <= start < len(lines) or not lines[start].startswith("### "):
        raise ValueError("unbound heading")
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"^#{1,3} ", lines[i])), len(lines)
    )
    requirements = []
    for i in range(start + 1, end):
        if not re.match(r"^(?:\*\*(?:Exit|(?:[\w ]+ )?[Aa]cceptance):\*\*|\d+\. )", lines[i]):
            continue
        if task["project"] == "ozma-media" and not lines[i].startswith("**"):
            continue
        j = i + 1
        while j < end and lines[j].strip() and not re.match(r"^(?:\d+\. |\*\*)", lines[j]):
            j += 1
        requirements.append(
            dict(
                line=i + 1,
                end=j,
                text=" ".join(lines[i:j]),
                kind="acceptance" if lines[i].startswith("**") else "step",
            )
        )
    if not any(x["kind"] == "acceptance" for x in requirements):
        raise ValueError("missing acceptance criteria")
    return dict(
        task=task["id"],
        source=task["source"],
        heading=lines[start],
        requirements=requirements,
        approval=None,
        dispatch_authorized=False,
    )


def inspect_sections(member, tasks, git):
    (plan,) = [p for p in member["plans"] if p["id"] == PINS[member["id"]][0]]
    names = {t["source"] for t in tasks}
    (source,) = names
    raw = git(Path(member["root"]), "show", member["revision"] + ":" + source)
    if sha256(raw).hexdigest() != plan["digest"] or len(tasks) != plan["task_count"]:
        raise ValueError("plan changed")
    lines = raw.decode().splitlines()
    return dict(
        revision=member["revision"],
        digest=plan["digest"],
        sections={t["id"]: section(lines, t) for t in tasks},
    )


def project_files(member, paths, git):
    if member["revision"] != PINS[member["id"]][1]:
        raise ValueError("unreviewed source")
    return {p: git(Path(member["root"]), "show", member["revision"] + ":" + p) for p in paths}


def sandbox(files, mode, scratch, packages):
    allowed = {"sqlite": set(SQLITE), "media": {MEDIA, TEST}}
    if set(files) != allowed[mode]:
        raise ValueError("unexpected projection")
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
        ]
        if mode == "sqlite":
            code = """import sys,unittest,json,io
sys.path.insert(0,'/work/providers')
suite=unittest.defaultTestLoader.loadTestsFromName('test_sqlite_reference')
result=unittest.TextTestRunner(stream=io.StringIO()).run(suite)
if not result.wasSuccessful() or result.skipped or result.expectedFailures or result.testsRun!=6:sys.exit(1)
print(json.dumps({'passed':result.testsRun}))"""
        else:
            for package in (
                "pytest",
                "_pytest",
                "pluggy",
                "iniconfig",
                "packaging",
                "pygments",
                "py.py",
            ):
                cmd.extend(["--ro-bind", packages / package, "/deps/" + package])
            code = """import sys,json,io,contextlib
sys.path[:0]=['/deps','/work']
import pytest
class Report:
    def __init__(self):self.passed=[];self.failed=[]
    def pytest_runtest_logreport(self,report):
        if report.skipped or (report.when!='call' and report.failed):raise RuntimeError('incomplete test')
        if report.when=='call':(self.passed if report.passed else self.failed).append(report.nodeid)
report=Report()
with contextlib.redirect_stdout(io.StringIO()):
    result=pytest.main(['-p','no:terminal','-p','no:cacheprovider','tests/unit/controller/test_media_contracts.py'],plugins=[report])
if result not in (0,1) or bool(result)!=bool(report.failed):sys.exit(2)
print(json.dumps(vars(report)))"""
        return json.loads(
            subprocess.check_output([*cmd, "/usr/bin/python3", "-IB", "-c", code], timeout=25)
        )


def boundary(raw):
    matches = [
        n
        for n in ast.walk(ast.parse(raw))
        if isinstance(n, ast.Compare) and ast.unparse(n) == "self.requests_per_minute < 1"
    ]
    (node,) = matches
    return change(
        raw,
        dict(
            source_sha256=sha256(raw).hexdigest(),
            line=node.lineno,
            column=node.col_offset,
            operator="Lt",
        ),
    )


def observe(member, git, scratch, packages):
    mode = "sqlite" if member["id"] == "ozmaos" else "media"
    files = project_files(member, SQLITE if mode == "sqlite" else [MEDIA, TEST], git)
    row = dict(
        revision=member["revision"],
        digests={p: sha256(v).hexdigest() for p, v in files.items()},
        baseline=sandbox(files, mode, scratch, packages),
        approval=None,
        dispatch_authorized=False,
    )
    if mode == "media":
        if row["baseline"]["failed"] or len(row["baseline"]["passed"]) != 11:
            raise ValueError("unhealthy media contract suite")
        files[MEDIA] = boundary(files[MEDIA])
        row["control"] = sandbox(files, mode, scratch, packages)
        if sorted(row["baseline"]["passed"]) != sorted(
            row["control"]["passed"] + row["control"]["failed"]
        ):
            raise ValueError("changed test inventory")
    return row


def regression(text, failures):
    if failures != ("uncovered minimum",) or "def test_minimum_request_limit(" in text:
        raise ValueError("unsupported test scope")
    return (
        text.rstrip()
        + """\n\n\ndef test_minimum_request_limit():
    capability = ProviderCapability("search", CapabilityStatus.supported, requests_per_minute=1)
    assert capability.to_dict()["requests_per_minute"] == 1
    with pytest.raises(ValueError):
        ProviderCapability("search", CapabilityStatus.supported, requests_per_minute=0)
"""
    )


def generate(member, git, scratch, packages, packet, observed):
    files = project_files(member, [MEDIA, TEST], git)
    if (
        observed["control"] != observed["baseline"]
        or observed["revision"] != member["revision"]
        or observed["digests"] != {k: sha256(v).hexdigest() for k, v in files.items()}
    ):
        raise ValueError("unbound coverage gap")

    def check(data):
        baseline = sandbox({**files, TEST: data}, "media", scratch, packages)
        control = sandbox({TEST: data, MEDIA: boundary(files[MEDIA])}, "media", scratch, packages)
        if baseline["failed"]:
            raise ValueError("unhealthy baseline")
        if data == files[TEST]:
            if baseline != control or baseline != observed["baseline"]:
                raise ValueError("nonrepeatable control")
            return ["uncovered minimum"]
        if (
            control["failed"] == [TEST + "::test_minimum_request_limit"]
            and control["passed"] == observed["baseline"]["passed"]
        ):
            return []
        return ["unexpected outcome"]

    report, text = propose(
        Path(member["root"]),
        TEST,
        observed["digests"][TEST],
        packet,
        check,
        [("minimum request limit", regression)],
    )
    if text is None:
        raise ValueError("no distinguishing test")
    return dict(report, candidate=text)


def verify(member, git, scratch, packages, proposal):
    files = project_files(member, [MEDIA, TEST], git)
    candidate = proposal["candidate"].encode()
    if (
        proposal["base"] != sha256(files[TEST]).hexdigest()
        or proposal["revision"] != member["revision"]
        or not candidate.startswith(files[TEST].rstrip() + b"\n")
        or proposal["approval"] is not None
        or proposal["attempts"][-1]["sha256"] != sha256(candidate).hexdigest()
    ):
        raise ValueError("candidate not bound")
    source = files[MEDIA]
    token = b"self.requests_per_minute < 1"
    if source.count(token) != 1:
        raise ValueError("ambiguous control")
    results = {}
    for label, replacement in [
        ("original", token),
        ("reject_minimum", token.replace(b"<", b"<=")),
        ("accept_zero", token.replace(b"1", b"0")),
    ]:
        results[label] = sandbox(
            {TEST: candidate, MEDIA: source.replace(token, replacement)}, "media", scratch, packages
        )
    expected = TEST + "::test_minimum_request_limit"
    clean = results["original"]
    verified = (
        not clean["failed"]
        and len(set(clean["passed"])) == 12
        and expected in clean["passed"]
        and all(
            run["failed"] == [expected]
            and sorted(run["passed"] + [expected]) == sorted(clean["passed"])
            for label, run in results.items()
            if label != "original"
        )
    )
    return dict(verified=verified, results=results, approval=None, dispatch_authorized=False)


def transaction_check(member, git, scratch, packages, proposal, verification):
    """Round-trip a reviewed strategy's test candidate only in private scratch storage."""
    from ozagia.edit import txn

    if (
        verification["verified"] is not True
        or proposal["file"] != TEST
        or proposal["revision"] != member["revision"]
        or proposal["approval"] is not None
        or proposal["dispatch_authorized"] is not False
    ):
        raise ValueError("unverified test candidate")
    files = project_files(member, [MEDIA, TEST], git)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        root = Path(temp)
        if not txn.state_path(root, "edits", "backups").resolve().is_relative_to(root.resolve()):
            raise ValueError("backup outside disposable checkout")
        target = root / TEST
        target.parent.mkdir(parents=True)
        target.write_bytes(files[TEST])

        def read():
            return txn.read_source(
                root, TEST, suffixes=(".py",), max_bytes=131072, error_cls=ValueError
            )

        original = read()
        txn.check_base(original, proposal["base"], ValueError)
        candidate = proposal["candidate"]
        if (
            sha256(txn.encode_text(original, candidate)).hexdigest()
            != proposal["attempts"][-1]["sha256"]
        ):
            raise ValueError("candidate changed")
        backup = txn.write_source(root, original, candidate, error_cls=ValueError)
        staged = read()
        if (
            Path(backup).read_bytes() != original.raw
            or staged.sha256 != proposal["attempts"][-1]["sha256"]
        ):
            raise ValueError("transaction differs from verified bytes")
        result = sandbox({**files, TEST: staged.raw}, "media", scratch, packages)
        txn.write_source(root, staged, original.text, error_cls=ValueError)
        if read().raw != original.raw or result != verification["results"]["original"]:
            raise ValueError("test or rollback mismatch")
        return dict(
            verified=True,
            original=original.sha256,
            candidate=staged.sha256,
            restored=read().sha256,
            tests=len(result["passed"]),
            disposable=True,
            integrated=False,
            approval=None,
            dispatch_authorized=False,
        )


def register(work, graph, git, packages):
    jobs = {}
    for member in graph["members"]:
        project = member["id"]
        if project not in PINS or member["revision"] != PINS[project][1]:
            continue
        tasks = [
            t for t in graph["tasks"] if t["project"] == project and t["plan"] == PINS[project][0]
        ]
        root = work.add(
            project,
            "plan-criteria-v1",
            member["revision"],
            lambda m=member, t=tasks: inspect_sections(m, t, git),
        )
        jobs[project] = dict(criteria=root)
        if root not in work.results:
            continue
        target = "ozmaos:ozmads:D0" if project == "ozmaos" else "ozma-media:media-fulfilment:Phase2"
        if target not in work.results[root]["sections"]:
            raise ValueError("missing task")
        key = work.add(
            project,
            "reference-slice-v1",
            target,
            lambda m=member: observe(m, git, work.state, packages),
            parents=[root],
            heavy=True,
        )
        jobs[project].update(task=target, observation=key)
        if (
            project == "ozma-media"
            and key in work.results
            and work.results[key]["baseline"] == work.results[key]["control"]
        ):
            packet = dict(task=dict(id=target), snapshot=work.snapshot, revision=member["revision"])
            proposal = work.add(
                project,
                "media-minimum-test-v1",
                packet,
                lambda m=member, k=key: generate(
                    m, git, work.state, packages, packet, work.results[k]
                ),
                heavy=True,
                parents=[key],
            )
            jobs[project]["proposal"] = proposal
            if proposal in work.results:
                jobs[project]["verification"] = work.add(
                    project,
                    "media-counterexamples-v1",
                    packet,
                    lambda m=member, p=proposal: verify(
                        m, git, work.state, packages, work.results[p]
                    ),
                    heavy=True,
                    parents=[proposal],
                )
                check = jobs[project]["verification"]
                if work.results.get(check, {}).get("verified") is True:
                    jobs[project]["transaction"] = work.add(
                        project,
                        "media-transaction-v1",
                        packet,
                        lambda m=member, p=proposal, c=check: transaction_check(
                            m, git, work.state, packages, work.results[p], work.results[c]
                        ),
                        heavy=True,
                        parents=[proposal, check],
                    )
    stages = json.loads((work.state / "implementation.json").read_bytes())
    if stages["snapshot"] != work.snapshot:
        raise ValueError("stale implementation report")
    for job in jobs.values():
        sections = work.results.get(job["criteria"], {}).get("sections", {})
        for task, details in sections.items():
            row = stages["requirements"].get(task)
            if not row or row["stage"] != "adapter_required":
                continue
            row.update(criteria=job["criteria"], criteria_count=len(details["requirements"]))
            if task != job.get("task") or job["observation"] not in work.results:
                continue
            row.update(stage="evidence_review", observation=job["observation"])
            if "proposal" in job:
                row.update(
                    proposal=job["proposal"],
                    stage="proposal_" + work.records[job["proposal"]]["status"],
                )
            if "verification" in job:
                key = job["verification"]
                row.update(verification=key, stage="verification_" + work.records[key]["status"])
                if key in work.results:
                    row["stage"] = (
                        "review_required"
                        if work.results[key]["verified"]
                        else "verification_failed"
                    )
    if 'ozmaos' in jobs:
        from ozagia.core import heading_review
        heading_review.register(work, graph, git, jobs['ozmaos']['criteria'], stages)
        from ozagia.core import sqlite_recovery
        os_member, = [m for m in graph['members'] if m['id']=='ozmaos']
        sqlite_recovery.register(work, os_member, git, jobs['ozmaos'], stages)
        from ozagia.core import rust_storage_review
        rust_storage_review.register_slices(work, os_member, git, stages)
        from ozagia.core import qualification_review
        qualification_review.register(work, os_member, git, jobs['ozmaos'], stages)
    save(work.state / "implementation.json", stages)
    save(
        work.state / "plan-evidence.json",
        dict(snapshot=work.snapshot, jobs=jobs, approval=None, dispatch_authorized=False),
    )
