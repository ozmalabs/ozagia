"""Local mock identities for SDK evidence only. No member writes or operating grants."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

from ozagia.core import sdk_role_retention as retention, sdk_tracking_ci as ci
from ozagia.core.work_generation import Worklist, digest
from ._authority_sdk.delta_role_lease import RoleLeases
from .local_authority import require
from .role_session import RoleSession

SCOPE = "mock.sdk.local.evidence"
ROLES = {"writer": "project", "review": "test", "designation": "compare"}
MODULE = "ozagia.integrations.ozma.local_sdk_workers"


def local_session(folder, role, stopped, *, epoch=None):
    """A fixed local agent per function. Mock controller labels have no external standing."""
    now = time.time_ns() // 1000000
    if epoch is None:
        epoch = int(os.environ["OZAGIA_MOCK_START_MS"])
    end = epoch + 300000
    require(epoch <= now < end)
    refs = {r: "local." + r + "." + str(epoch) for r in ROLES}
    ref = refs[role]
    agents = {
        "mock." + r: dict(
            controller="mock.controller." + r, roles=[r], parents=[], generation=0, expiresAt=end
        )
        for r in ROLES
    }
    registry = dict(
        scope=SCOPE,
        graph=digest(ROLES),
        epoch=epoch,
        maxTtl=60000,
        expiresAt=end,
        sessions={refs[r]: dict(agent="mock." + r, expiresAt=end) for r in ROLES},
        agents=agents,
    )
    pin = digest(registry)
    session = RoleSession(
        scope=SCOPE, authenticated=lambda: ref, registry=lambda: registry, checkpoint=lambda: pin
    )

    def policy():
        return dict(
            session.control(),
            scope=SCOPE,
            roles={r: [op] for r, op in ROLES.items()},
            conflicts=[["writer", "review"], ["writer", "designation"], ["review", "designation"]],
        )

    return RoleLeases(
        folder / "mock-leases.sqlite",
        scope=SCOPE,
        authenticate=session.agent,
        policy=policy,
        eligible=session.eligible,
        stopped=stopped,
    )


def leased(folder, role, stopped, operation, *, epoch=None):
    leases = local_session(folder, role, stopped, epoch=epoch)
    receipt = leases.acquire(role, 60000, request_id=uuid.uuid4().hex)
    try:
        value = leases.fenced(receipt, ROLES[role], lambda *_: operation())
        return leases.fenced(
            receipt,
            ROLES[role],
            lambda *_: dict(
                value=value,
                agent=receipt["holder"]["agent"],
                provider="local-mock",
                generation=receipt["generation"],
                receipt=digest(receipt),
                dispatch_authorized=False,
                acceptance=None,
            ),
        )
    finally:
        leases.release(receipt, request_id=uuid.uuid4().hex)


def sdk_tests(state, revision, *, candidate=None, control=False):
    repo = retention.sdk_tip.tracking(state).parents[4]
    return checkout_tests(repo, revision, candidate=candidate, control=control)


def checkout_tests(repo, revision, *, candidate=None, control=False):
    git = retention.migration_delivery.original
    files = retention.compare(repo, revision)["files"]
    expanded = files[retention.TEST_PATH] == retention.REVERSE_TEST
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp)
        pkg = src / "ozma_sdk"
        pkg.mkdir()
        (pkg / "__init__.py").touch()
        for name in ("delta_ledger.py", "delta_role_lease.py"):
            (pkg / name).write_bytes(git(repo, "show", revision + ":python/ozma_sdk/" + name))
        original = git(
            repo, "show", revision + ":conformance/suites/python/test_delta_role_lease.py"
        )
        (src / "test_delta_role_lease.py").write_bytes(original if candidate is None else candidate)
        if control:
            module = pkg / "delta_role_lease.py"
            raw = module.read_bytes()
            require(raw.count(b"if role in pair:") == 1)
            module.write_bytes(
                raw.replace(b"if role in pair:", b'if role in pair and role != "author":')
            )
        result = subprocess.run(
            [
                "bwrap",
                "--unshare-all",
                "--die-with-parent",
                "--ro-bind",
                "/usr",
                "/usr",
                "--ro-bind",
                "/lib",
                "/lib",
                "--ro-bind",
                "/lib64",
                "/lib64",
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--tmpfs",
                "/tmp",
                "--ro-bind",
                tmp,
                "/src",
                "--chdir",
                "/src",
                "/usr/bin/python3",
                "-BS",
                "-m",
                "unittest",
                "-v",
                "test_delta_role_lease.RoleTests.test_checker_then_writer_after_release"
                if control
                else "test_delta_role_lease",
            ],
            env={"PATH": "/usr/bin"},
            capture_output=True,
            timeout=40,
        )
        log = result.stderr.decode()
        if control:
            require(
                result.returncode == 1
                and "FAIL: test_checker_then_writer_after_release" in log
                and "PermissionError not raised" in log
                and "FAILED (failures=1)" in log
            )
            return True
        passed = sorted(line.split()[0] for line in log.splitlines() if line.endswith(" ... ok"))
        count = 13 if candidate is not None or expanded else 12
        require(
            result.returncode == 0
            and len(set(passed)) == len(passed) == count
            and log.strip().endswith("OK")
        )
        return dict(revision=revision, passed=passed)


def stage(folder, state, capture, plan, pin, *, reverse=False):
    require(not folder.is_relative_to(state) and not state.is_relative_to(folder))

    def stopped():
        return any(
            os.path.lexists(root / name)
            for root in (folder, state, state.parent)
            for name in ("STOP", "PAUSE")
        )

    require(not stopped())
    observation = retention.reconcile(state)
    rev = observation["revision"]
    snapshot = observation["snapshot"]
    journal = folder / "stream-events.jsonl"
    if not journal.exists():
        journal.touch(exist_ok=False)
    else:
        require((folder / "mock-leases.sqlite").is_file() or not journal.stat().st_size)

    def allocate(tasks, done):
        require(not stopped() and len(tasks) <= 1)
        row = dict(
            snapshot=snapshot,
            selected=[t["id"] for t in tasks],
            dispatch_authorized=False,
            next_ms=None,
            deferred={},
        )
        if tasks:
            with journal.open("a") as f:
                print(json.dumps(row), file=f)
                f.flush()
                os.fsync(f.fileno())
        return row

    work = Worklist(folder, snapshot, allocate, require_journal=True)

    def compare():
        report = ci.reconcile(state, capture, plan_path=plan, pin=pin)
        require(
            report["verified"] is True
            and report["record"] == observation["record"]
            and report["revision"] == rev
        )
        return report

    stages = [
        ("writer", lambda: retention.reconcile(state)),
        ("review", lambda: sdk_tests(state, rev)),
        ("designation", compare),
    ]
    inputs = [observation["record"], rev, pin, digest(Path(__file__).read_text())]
    parents = []
    if reverse:
        from . import sdk_reverse_case as case

        compare()
        require(observation["files"] == retention.FILES)
        inputs.append(digest(Path(case.__file__).read_text()))

        def action(role):
            return case.run(
                role, folder, state, rev, stopped, [work.results[k]["value"] for k in parents]
            )

        stages = [(r, lambda r=r: action(r)) for r in ROLES]
    for role, callback in stages:
        key = work.add(
            "ozma-sdk",
            "mock-sdk-" + role,
            inputs,
            lambda: leased(folder, role, stopped, callback),
            heavy=True,
            parents=parents,
        )
        if key not in work.results:
            require(work.execute() and key in work.results)
            return False
        row = work.results[key]
        require(
            row["agent"] == "mock." + role
            and row["value"]["revision"] == rev
            and row["provider"] == "local-mock"
        )
        parents.append(key)
    require(not work.execute() and not stopped() and retention.reconcile(state) == observation)
    if reverse:
        case.reopen(folder, [work.results[k]["value"] for k in parents])
    else:
        require(
            work.results[parents[0]]["value"] == observation
            and work.results[parents[-1]]["value"] == compare()
        )
    require(not stopped())
    print(
        json.dumps(
            dict(
                revision=rev,
                record=observation["record"],
                results=work.results,
                live_handover=False,
            )
        )
    )
    return True


def solo(root, *, preview=False):
    root = Path(root).resolve(strict=True)
    git = retention.migration_delivery.original

    def current():
        require(
            not any(
                os.path.lexists(d / n) for d in (root, root / ".ozagia") for n in ("STOP", "PAUSE")
            )
        )
        return git(root, "rev-parse", "--verify", "HEAD").decode().strip()

    revision = current()
    report = dict(
        revision=revision,
        verification="self-check",
        independent_review=False,
        ci=None,
        acceptance=None,
        dispatch_authorized=False,
        scope="committed SDK role files only",
    )
    report["files"] = retention.compare(root, revision)["files"]
    try:
        if preview and report["files"] == retention.FILES:
            from . import sdk_reverse_case as case

            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                results = []
                for phase in ROLES:
                    results.append(
                        case.step(
                            phase,
                            folder,
                            root,
                            revision,
                            lambda: current() != revision,
                            results,
                            lambda **opts: checkout_tests(root, revision, **opts),
                        )
                    )
                case.reopen(folder, results)
                require(current() == revision)
                tree = case.candidate_tree(
                    root,
                    revision,
                    (folder / "sdk-review.patch").read_bytes(),
                    (folder / "proposal" / case.PATH).read_bytes(),
                )
                report.update(
                    candidate_tree=tree,
                    passed=results[1]["passed"],
                    preview=(folder / "sdk-review.patch").read_text(),
                    negative_control=True,
                    rollback=results[2]["rollback"],
                    integrated=False,
                )
        else:
            report["passed"] = checkout_tests(root, revision)["passed"]
            if report["files"][retention.TEST_PATH] == retention.REVERSE_TEST:
                from . import sdk_consumer

                def guard():
                    require(current() == revision)

                report["consumer"] = sdk_consumer.check(root, revision, guard)
                report["scope"] = "committed SDK role files and local Ozagia consumer"
            if preview:
                report["preview"] = None
        report["status"] = "passed"
    except FileNotFoundError:
        report.update(status="incomplete", reason="sandbox unavailable; source comparison only")
    require(current() == revision)
    return report


if __name__ == "__main__":
    if len(sys.argv) == 1:
        result = solo(Path.cwd())
        print(json.dumps(result))
        sys.exit(0 if result["status"] == "passed" else 2)
    reverse = "--reverse-case" in sys.argv
    if reverse:
        sys.argv.remove("--reverse-case")
    folder, state, capture, plan = map(Path, sys.argv[1:5])
    pin = sys.argv[5]
    require(
        folder.is_absolute()
        and state.resolve(strict=True) == state
        and folder.resolve(strict=True) == folder
        and folder.stat().st_uid == os.geteuid()
        and folder.stat().st_mode & 0o077 == 0
    )
    if len(sys.argv) == 6:
        import fcntl

        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.environ["OZAGIA_MOCK_START_MS"] = str(time.time_ns() // 1000000)
        for _ in range(4):
            child = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    "-m",
                    MODULE,
                    *sys.argv[1:],
                    str(fd),
                    *(["--reverse-case"] if reverse else []),
                ],
                pass_fds=(fd,),
            )
            if child.returncode == 0:
                break
            require(child.returncode == 10)
        else:
            raise RuntimeError("work did not drain")
    else:
        require(os.path.samestat(os.fstat(int(sys.argv[6])), folder.stat()))
        sys.exit(0 if stage(folder, state, capture, plan, pin, reverse=reverse) else 10)
