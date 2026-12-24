"""Offline CI evidence for independently captured SDK tracking observations."""

from pathlib import Path
import re
from ozagia.core import consumer_intake, delivery_ci, sdk_tip, sdk_tracking
from ozagia.core.work_generation import digest

REVISION = "ac108f5ca5359378c2ae8ce89e7fafb1b0f5de02"
CAPTURE = "613aeb7e8c8fe6c46b4e77c1cf1d30c603034b12e2a62fe33a674bdc3249991d"
WORKFLOWS = {
    "Controller HTTP snapshot": (445076985, 51173675172, {"validate": 8}),
    "Protocol compatibility": (443561846, 51173675294, {"buf": 7}),
    "Core draft conformance": (
        440446556,
        51173675213,
        {
            "semantic-vectors": 16,
            "python-minimum": 10,
            "application-bindings": 7,
            "ozagia-repository-context": 11,
            "ozagia-instruction-map": 10,
        },
    ),
    "Live projections": (463006756, 51173675247, {"live-projections": 16}),
}


SUCCESSOR = "f314f0926f0150aeaf2ea7ad0910d1ff6b3cf18c"
SUCCESSOR_CAPTURE = "1fdf6c4d39b271c94d3355f9c4a0603f47fb00df2c1f53e420c4cc0c92d3382b"
SUCCESSOR_RUNS = {
    "Controller HTTP snapshot": 51190337845,
    "Protocol compatibility": 51190337852,
    "Core draft conformance": 51190337969,
    "Live projections": 51190338120,
}

ROLE_LEASE = "5fa4f82f693ab7bb29d31598eab4dfb4ad337d9b"
ROLE_CAPTURE = "e794b7f754f8dea1ac12eb737795997c1d72b1c6369eb7a8137d60824b7acc80"
ROLE_RUNS = {
    "Controller HTTP snapshot": 51205939347,
    "Protocol compatibility": 51205939252,
    "Core draft conformance": 51205939367,
}

RENEWAL = "1de942920c8955a27891b2d24f04dac8a2319a7e"
RENEWAL_CAPTURE = "ca5a31a526affca2a63ac5192651ad59a1676409f80bc6d68d845eddb506ba89"
RENEWAL_RUNS = {
    "Controller HTTP snapshot": 51210980675,
    "Protocol compatibility": 51210980735,
    "Core draft conformance": 51210980769,
}


def reviewed(tracking):
    if tracking in (ROLE_LEASE, RENEWAL):
        capture, runs = (
            (ROLE_CAPTURE, ROLE_RUNS) if tracking == ROLE_LEASE else (RENEWAL_CAPTURE, RENEWAL_RUNS)
        )
        return capture, {
            name: (WORKFLOWS[name][0], number, WORKFLOWS[name][2]) for name, number in runs.items()
        }
    if tracking == REVISION:
        return CAPTURE, WORKFLOWS
    if tracking == SUCCESSOR:
        return SUCCESSOR_CAPTURE, {
            name: (workflow, SUCCESSOR_RUNS[name], jobs)
            for name, (workflow, _, jobs) in WORKFLOWS.items()
        }
    raise ValueError("unreviewed SDK tracking scope")


def reviewed_input(plan, pin, revision):
    """Accept only separately pinned review metadata for an existing job profile."""
    if (
        type(plan) is not dict
        or set(plan) != {"schema", "revision", "capture", "runs"}
        or plan["schema"] != "org.ozagia.sdk-ci-review/1"
        or digest(plan) != pin
        or plan["revision"] != revision
        or type(revision) is not str
        or not re.fullmatch("[a-f0-9]{40}", revision)
        or type(plan["capture"]) is not str
        or not re.fullmatch("[a-f0-9]{64}", plan["capture"])
    ):
        raise ValueError("unbound SDK CI review")
    runs = plan["runs"]
    if (
        type(runs) is not dict
        or set(runs) not in (set(WORKFLOWS), set(ROLE_RUNS))
        or not all(type(i) is int and i > 0 for i in runs.values())
        or len(set(runs.values())) != len(runs)
    ):
        raise ValueError("invalid SDK workflow inventory")
    profile = plan["capture"], {k: (WORKFLOWS[k][0], i, WORKFLOWS[k][2]) for k, i in runs.items()}
    if revision in (REVISION, SUCCESSOR, ROLE_LEASE, RENEWAL) and profile != reviewed(revision):
        raise ValueError("conflicting SDK CI review")
    return profile


def inspect(rows, *, tracking, plan=None, pin=None, diagnose=False):
    """Bind ordered step identities and results to the reviewed main push."""
    capture, workflows = (
        reviewed(tracking) if plan is None and pin is None else reviewed_input(plan, pin, tracking)
    )
    if type(rows) is not list or len(rows) != len(workflows):
        raise ValueError("unreviewed SDK tracking scope")
    try:
        checksum = digest(sorted(rows, key=lambda row: row["databaseId"]))
        if checksum != capture:
            raise ValueError("changed SDK tracking capture")
        result = delivery_ci.inspect_commit(rows, tracking, workflows)
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid SDK capture") from exc
    if not result["verified"] and diagnose is not True:
        raise ValueError("unverified SDK tracking results")
    if diagnose:
        if result["verified"] or any(
            item.get("status") != "completed"
            for run in rows
            for item in [run, *run["jobs"], *(s for j in run["jobs"] for s in j["steps"])]
        ):
            raise ValueError("expected completed failed SDK push")
        failed = []
        for run in rows:
            for job in run["jobs"]:
                for step in job["steps"]:
                    if step["conclusion"] == "failure":
                        if job["conclusion"] != "failure" or run["conclusion"] != "failure":
                            raise ValueError("inconsistent SDK failure")
                        failed.append(
                            dict(
                                workflow=run["name"],
                                run=run["databaseId"],
                                job=job["name"],
                                job_id=job["databaseId"],
                                step=step["number"],
                                name=step["name"],
                            )
                        )
        if not failed:
            raise ValueError("no failed SDK steps")
        result = dict(result, failed_steps=failed, repair_authorized=False)
    return dict(
        result,
        revision=tracking,
        capture=checksum,
        scope="hosted SDK push only",
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def reconcile(state, capture, *, plan_path=None, pin=None, diagnose=False):
    """Reopen the queue, tracking record and ref. No writes to watcher state."""
    from ozagia.core.bootstrap_review import read_pair, read_record
    from ozagia.core.review_portfolio import sdk_snapshot
    from ozagia.core.renewal_review import _read

    state, capture = Path(state), Path(capture)
    if state.resolve() != state or capture.resolve() != capture:
        raise ValueError("indirect evidence path")
    if (plan_path is None) != (pin is None):
        raise ValueError("review and independent pin required together")
    if plan_path is not None:
        plan_path = Path(plan_path)
        if plan_path.resolve(strict=True) != plan_path or plan_path == capture:
            raise ValueError("indirect or reused review path")

    def inputs():
        snapshot = sdk_snapshot(state.parent)
        queue, review = read_pair(state)
        if queue["snapshot"] != snapshot:
            raise ValueError("unverified portfolio packet")
        tracking = queue["sdk_tip"]
        revision = tracking["tracking"]
        plan_raw = None
        if plan_path is None:
            reviewed(revision)
        else:
            plan_raw = consumer_intake.load(plan_path)
            if not plan_raw:
                raise ValueError("missing SDK CI review")
            reviewed_input(consumer_intake.parse(plan_raw), pin, revision)
        if digest(tracking) != digest(
            dict(sdk_tracking.report(revision), record=tracking["record"])
        ):
            raise ValueError("changed SDK tracking claim")

        def read(key, kind):
            folder = state / ("generated-" + snapshot)
            row = read_record(folder, key, snapshot)
            if row["scope"]["kind"] != kind or digest(
                consumer_intake.parse(_read(folder, key + ".json"))
            ) != digest(row):
                raise ValueError("unexpected SDK record")
            return row

        sdk_tracking.audit(
            dict(snapshot_digest=snapshot), dict(sdk_tip=tracking), queue, read, state
        )
        raw = consumer_intake.load(capture)
        if raw is None:
            raise ValueError("missing SDK capture")
        return digest([queue, review]), tracking["record"], raw, revision, plan_raw, snapshot

    before = inputs()
    options = {} if before[4] is None else dict(plan=consumer_intake.parse(before[4]), pin=pin)
    if diagnose:
        options["diagnose"] = True
    report = inspect(consumer_intake.parse(before[2]), tracking=before[3], **options)
    if options:
        report["review_digest"] = pin
    if before != inputs() or sdk_tip.observe(sdk_tip.tracking(state)) != before[3]:
        raise consumer_intake.InputChanged("changed SDK tracking evidence")
    return dict(report, snapshot=before[5], record=before[1], portfolio_packet=before[0])


def discover(state):
    """List SDK push metadata only. Never substitute discovery for reviewed evidence."""
    import os

    state = Path(state).resolve(strict=True)
    revision = sdk_tip.observe(sdk_tip.tracking(state))
    if not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("invalid tracking revision")

    def guard():
        if any(os.path.lexists(d / n) for d in (state, state.parent) for n in ("PAUSE", "STOP")):
            raise PermissionError("SDK discovery paused")
        if sdk_tip.observe(sdk_tip.tracking(state)) != revision:
            raise consumer_intake.InputChanged("SDK tracking ref moved")

    return discover_revision(revision, guard)


def discover_revision(revision, guard):
    import tempfile
    import subprocess
    import os

    if not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("invalid tracking revision")
    guard()
    fields = (
        "attempt,conclusion,databaseId,event,headBranch,headSha,name,status,url,workflowDatabaseId"
    )
    with tempfile.TemporaryDirectory() as tmp:
        raw = subprocess.check_output(
            [
                "gh",
                "run",
                "list",
                "-R",
                "github.com/ozmalabs/ozma-sdk",
                "--branch",
                "main",
                "--event",
                "push",
                "--commit",
                revision,
                "--limit",
                "5",
                "--json",
                fields,
            ],
            cwd=tmp,
            timeout=45,
            env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_HOST="github.com"),
        )
    guard()
    rows = consumer_intake.parse(raw)
    if type(rows) is not list or len(rows) > len(WORKFLOWS):
        raise ValueError("unexpected SDK workflow inventory")
    runs = {}
    pending = []
    failed = []
    for row in rows:
        if type(row) is not dict or set(row) != set(fields.split(",")):
            raise ValueError("unexpected SDK run fields")
        name = row["name"]
        number = row["databaseId"]
        if (
            type(name) is not str
            or name not in WORKFLOWS
            or name in runs
            or type(number) is not int
            or number <= 0
            or number in runs.values()
            or row["workflowDatabaseId"] != WORKFLOWS[name][0]
            or type(row["attempt"]) is not int
            or row["attempt"] != 1
            or row["event"] != "push"
            or row["headBranch"] != "main"
            or row["headSha"] != revision
            or row["url"] != f"https://github.com/ozmalabs/ozma-sdk/actions/runs/{number}"
        ):
            raise ValueError("unexpected SDK run identity")
        runs[name] = number
        if row["status"] != "completed":
            pending.append(name)
        elif row["conclusion"] != "success":
            failed.append(name)
    missing = sorted(set(ROLE_RUNS) - runs.keys())
    guard()
    return dict(
        revision=revision,
        runs=runs,
        missing=missing,
        pending=sorted(pending),
        failed=sorted(failed),
        status="held" if pending or failed or missing else "review_required",
        verified=False,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )


def hosted(state, *, plan_path=None, pin=None, diagnose=False, check_local=None):
    """Fetch only reviewed SDK workflow attempts. Never derive a review pin from the response."""
    import json
    import os
    import subprocess
    import tempfile

    state = Path(state).resolve(strict=True)
    revision = sdk_tip.observe(sdk_tip.tracking(state))

    def guard():
        if check_local is not None:
            check_local(revision)
        if any(
            os.path.lexists(folder / name)
            for folder in (state, state.parent)
            for name in ("STOP", "PAUSE")
        ):
            raise PermissionError("SDK CI read paused")
        if sdk_tip.observe(sdk_tip.tracking(state)) != revision:
            raise consumer_intake.InputChanged("SDK tracking ref moved")

    guard()
    if plan_path is None and pin is None:
        _, profile = reviewed(revision)
    elif plan_path is not None and pin is not None:
        raw = consumer_intake.load(plan_path)
        if not raw:
            raise ValueError("missing SDK CI review")
        _, profile = reviewed_input(consumer_intake.parse(raw), pin, revision)
    else:
        raise ValueError("review and independent pin required together")
    fields = "attempt,conclusion,databaseId,event,headBranch,headSha,jobs,name,status,url,workflowDatabaseId"
    with tempfile.TemporaryDirectory() as tmp:
        rows = []
        for number in sorted(item[1] for item in profile.values()):
            guard()
            raw = subprocess.check_output(
                [
                    "gh",
                    "run",
                    "view",
                    str(number),
                    "-R",
                    "github.com/ozmalabs/ozma-sdk",
                    "--json",
                    fields,
                ],
                cwd=tmp,
                timeout=45,
                env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_HOST="github.com"),
            )
            row = consumer_intake.parse(raw)
            if row["databaseId"] != number or row["headSha"] != revision or row["attempt"] != 1:
                raise ValueError("unexpected SDK workflow attempt")
            rows.append(row)
        guard()
        capture = Path(tmp).resolve() / "capture.json"
        capture.write_text(json.dumps(rows, sort_keys=True))
        result = reconcile(state, capture, plan_path=plan_path, pin=pin, diagnose=diagnose)
        guard()
        return result


def joined(root, state, *, plan_path=None, pin=None, review=None):
    """Keep successful local work even when a reviewed hosted capture is unavailable."""
    import os
    import subprocess
    from ozagia.integrations.ozma import sdk_events, sdk_integration
    from ozagia.core.migration_delivery import original

    state = Path(state).resolve()

    def guard(revision):
        if any(
            os.path.lexists(d / name)
            for d in (state, state.parent, checkout, checkout / ".ozagia")
            for name in ("STOP", "PAUSE")
        ):
            raise PermissionError("SDK check paused")
        if original(checkout, "rev-parse", "--verify", "HEAD").decode().strip() != revision:
            raise consumer_intake.InputChanged("checkout revision changed")

    with sdk_events.owner(root) as checkout:
        revision = original(checkout, "rev-parse", "--verify", "HEAD").decode().strip()
        guard(revision)
        local = sdk_integration.rehearse(checkout, review=review, check_owner=guard)
        guard(revision)
        if (
            local["revision"] != revision
            or local["status"] != "passed"
            or local["readback"]["candidate_tree_match"] is not True
        ):
            raise ValueError("unverified local integration")
        candidate = None
        if local.get("storage") and local.get("proposal"):
            from ozagia.integrations.ozma import storage_isolation

            match = local["readback"]
            blob = local["storage"]["files"][storage_isolation.TARGET]
            detected = {
                storage_isolation.EXPANDED: storage_isolation.TEST,
                storage_isolation.MEDIA_BLOB: storage_isolation.MEDIA_TEST,
                storage_isolation.REVISION_BLOB: storage_isolation.REVISION_TEST,
                storage_isolation.ITEM_BLOB: storage_isolation.ITEM_TEST,
                storage_isolation.EFFECT_BLOB: storage_isolation.ITEM_TEST,
                storage_isolation.REVOCATION_BLOB: storage_isolation.REVOCATION_TEST,
                storage_isolation.HEAD_BLOB: storage_isolation.HEAD_TEST,
                storage_isolation.QUOTA_BLOB: storage_isolation.QUOTA_TEST,
                storage_isolation.STALE_BLOB: storage_isolation.STALE_TEST,
            }.get(blob)
            if detected:
                candidate = sdk_integration.candidate_readback(
                    checkout, match, local["storage"]["tests"], detected, None
                )
                guard(revision)
        result = dict(
            local=local,
            private_candidate=candidate,
            revision=revision,
            acceptance=None,
            dispatch_authorized=False,
            live_handover=False,
        )
        try:
            ci = hosted(state, plan_path=plan_path, pin=pin, check_local=guard)
            guard(revision)
            if ci["revision"] != revision or ci["verified"] is not True:
                raise ValueError("unmatched SDK evidence")
        except (
            ValueError,
            OSError,
            subprocess.SubprocessError,
            consumer_intake.InputChanged,
        ) as exc:
            return dict(result, status="held", hosted=None, reason=type(exc).__name__)
        return dict(result, status="passed", hosted=ci)


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("capture", type=Path, nargs="?")
    parser.add_argument(
        "--hosted",
        action="store_true",
        help="read the pinned SDK runs using gh instead of a saved capture",
    )
    parser.add_argument("--review", type=Path)
    parser.add_argument("--review-pin")
    parser.add_argument(
        "--rehearse",
        type=Path,
        metavar="SDK",
        help="with --hosted, verify local integration before matching the watcher and CI",
    )
    parser.add_argument("--diagnose-failure", action="store_true")
    parser.add_argument(
        "--discover",
        action="store_true",
        help="list unverified SDK main push metadata for independent review",
    )
    args = parser.parse_args()
    if args.discover:
        if (
            args.hosted
            or args.capture
            or args.review
            or args.review_pin is not None
            or args.rehearse
            or args.diagnose_failure
        ):
            parser.error("--discover takes only the state directory")
        result = discover(args.state)
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(2 if result["status"] == "held" else 0)
    if args.hosted == bool(args.capture):
        parser.error("choose one capture file or --hosted")
    if args.rehearse:
        if not args.hosted or args.diagnose_failure:
            parser.error("--rehearse requires --hosted without --diagnose-failure")
        result = joined(
            args.rehearse,
            args.state,
            plan_path=args.review.absolute() if args.review else None,
            pin=args.review_pin,
        )
        print(json.dumps(result, sort_keys=True))
        raise SystemExit(0 if result["status"] == "passed" else 2)
    print(
        json.dumps(
            (hosted if args.hosted else reconcile)(
                args.state.absolute(),
                *([] if args.hosted else [args.capture.absolute()]),
                plan_path=args.review.absolute() if args.review else None,
                pin=args.review_pin,
                diagnose=args.diagnose_failure,
            ),
            sort_keys=True,
        )
    )
