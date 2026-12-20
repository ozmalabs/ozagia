"""Offline integration driver. Run only in fresh private test directories."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from ozagia.edit import txn
from ozagia.harness import coordinator

VERIFY = Path(__file__).with_name("g07_verify.py")
CONSUMER = Path(__file__).with_name("g09_consume.py")
PRODUCT = Path("consumer.json")
TASK = "ozma-sdk:meta:G07"
OWNERS = ["Studio", "Ozagia", "OzmaOS", "controller"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def runner():
    paths = [
        Path(__file__),
        VERIFY,
        CONSUMER,
        Path(coordinator.__file__),
        Path(txn.__file__),
        Path(os.environ["G07_BRIDGE"]),
    ]
    return sha(json.dumps([sha(p.read_bytes()) for p in paths]).encode())


def journal(op, **kwargs):
    result = subprocess.run(
        [os.environ["G07_BRIDGE"]],
        check=True,
        capture_output=False,
        stdout=subprocess.PIPE,
        timeout=15,
        input=json.dumps(dict(op=op, runner=runner(), **kwargs)).encode(),
    )
    return json.loads(result.stdout)


def plan():
    return coordinator.Plan.parse(
        json.dumps(
            dict(
                goal="Describe missing G07 consumer evidence without granting acceptance",
                kind="implementation",
                workers=[
                    dict(id="G07", title="Producer", task="Describe missing attestations", steps=1),
                    dict(
                        id="G09",
                        title="Consumer",
                        task="Join fixture evidence by digest",
                        steps=1,
                        depends_on=["G07"],
                    ),
                ],
            )
        )
    )


def route(state, kind, data, **metadata):
    return journal("route", cursor=state["cursor"], evidence=dict(kind=kind, data=data, **metadata))


def begin(portfolio):
    require(not list(Path.cwd().iterdir()), "fresh directory required")
    graph = (portfolio / "graph.json").read_bytes()
    queue = (portfolio / "queue.json").read_bytes()
    data = json.loads(graph)
    tasks = {row["id"]: row for row in data["tasks"]}
    source = {row["id"]: row["observed"] for row in data["source_vector"]}
    task = tasks[TASK]
    require(
        task["needs"] == ["G03"]
        and task["ci"]["state"] == "unknown"
        and tasks["ozma-sdk:meta:G03"]["readiness"] == "verified_done"
        and tasks["ozma-sdk:meta:G06"]["readiness"] == "verified_done"
        and tasks["ozma-sdk:meta:G06"]["ci"]["observed_revision"] == source["ozma-sdk"]
        and tasks["ozma-sdk:meta:G09"]["needs"] == ["G06", "G07"]
        and tasks["ozma-sdk:meta:G09"]["blockers"] == [TASK]
        and source["ozma-sdk"] == source["ozma-sdk-coherence"],
        "changed graph",
    )
    request = dict(
        snapshot_digest=data["snapshot_digest"],
        graph_export_sha256=sha(graph),
        address=dict(
            portfolio_id="ozma",
            project_id=task["project"],
            plan_id=task["plan"],
            task_id=task["local_id"],
        ),
        source_revisions=source,
        current_source_revisions=source,
        expected_journal_revision=0,
        current_journal_revision=0,
        operator_approval_ref="",
        g2_approval_ref="",
        budget_required=1,
        budget_available=1,
        budget_unit="edits",
        capacity_required=1,
        capacity_available=1,
        capacity_unit="slots",
        paths=[str(PRODUCT)],
        owner="fixture-producer",
        generation=1,
        expires_at=10,
        decision_time=1,
        idempotency="fixture-claim",
        receipt=runner(),
    )
    state = journal("begin", graph=graph.decode(), queue=queue.decode(), request=request)
    recipe = plan()
    require([s.id for s in recipe.ready_wave({"G07", "G09"}, {})] == ["G07"], "bad frontier")
    trace = dict(
        task=TASK,
        prerequisite="G03",
        ci=task["ci"]["state"],
        missing=OWNERS,
        real_admission="InvalidApprovalReference",
        real_dependent="blocked",
        fixture_prerequisites=tasks["ozma-sdk:meta:G09"]["needs"],
        G06_at_import=tasks["ozma-sdk:meta:G06"]["readiness"],
    )
    state = route(
        state,
        "decision",
        dict(
            route=dict(id="offline", plan=recipe.payload(), trace=trace),
            graph_snapshot=data["snapshot_digest"],
            policy="fixture",
            estimator="fixed",
            exclusions=[],
            predictions=[],
            probability=None,
        ),
        operation_id="fixture-edit",
    )
    with PRODUCT.open("xb") as f:
        f.write(b"{}\n")
    src = txn.read_source(
        Path.cwd(), str(PRODUCT), suffixes=(".json",), max_bytes=4096, error_cls=ValueError
    )
    txn.check_base(src, sha(b"{}\n"), ValueError)
    state = route(state, "start", dict(workspace=src.sha256))
    require(state["status"] == "uncertain" and not state["cancelled"], "start refused")
    product = dict(
        task=trace["task"],
        revision=state["claim"]["source_revisions"][task["project"]],
        operation="consumer-attestation",
        direction="consumer-to-sdk",
        scope="fixture-only",
        owners=dict.fromkeys(trace["missing"]),
        ci=trace["ci"],
    )
    txn.write_source(
        Path.cwd(), src, json.dumps(product, sort_keys=True) + "\n", error_cls=ValueError
    )
    # Process dies after replace, before reporting the edit or recording finish.
    os._exit(73)


def recover(action):
    state = journal("read")
    require(not state["cancelled"], "revoked")
    control = state["coordinator"] or {}
    if control.get("status") == "paused":
        require(action in ("read", "replay"), "paused")
    verify_only = control.get("directive") == "verify-only"
    rows = state["rows"]
    require(len(rows) >= 2, "no durable start")
    decision = rows[0]["data"]["route"]
    recipe = coordinator.Plan.parse(json.dumps(decision["plan"]))
    require(recipe == plan(), "changed plan")
    if action == "replay":
        # Historical projection without workspace access, never an effect fence.
        workspace = rows[2]["data"]["workspace"] if len(rows) >= 3 else None
    else:
        require(not PRODUCT.is_symlink() and PRODUCT.stat().st_size <= 4096, "invalid product")
        raw = PRODUCT.read_bytes()
        workspace = sha(raw)
    if len(rows) == 2 and action == "resume":
        require(
            state["status"] == "uncertain" and workspace != rows[1]["data"]["workspace"],
            "effect unresolved; no retry",
        )
        state = route(
            state,
            "finish",
            dict(
                status="completed",
                workspace=workspace,
                failure=None,
                intervention=None,
                measurements=dict(operation_id="fixture-edit"),
                evidence=[workspace],
            ),
            acknowledgement="lost",
            recipient_effect="observed",
            recipient_effect_evidence=[workspace],
        )
    if len(state["rows"]) >= 3:
        require(state["rows"][2]["data"]["workspace"] == workspace, "changed effect")
    if len(state["rows"]) == 3 and action == "resume":
        check = json.loads(
            subprocess.check_output([sys.executable, "-I", "-B", VERIFY], input=raw, timeout=10)
        )
        require(check["workspace"] == workspace and type(check["passed"]) is bool, "bad verifier")
        state = route(
            state,
            "verdict",
            dict(
                result="accepted" if check["passed"] else "rejected",
                workspace=workspace,
                rubric=sha(VERIFY.read_bytes()),
                evidence=[workspace],
                dimensions=dict(fixture=check["passed"]),
                supersedes=None,
            ),
        )
    verified = False
    if len(state["rows"]) == 4:
        verdict = state["rows"][3]["data"]
        verified = (
            verdict["result"] == "accepted"
            and verdict["dimensions"]["fixture"] is True
            and verdict["evidence"] == [workspace]
            and verdict["rubric"] == sha(VERIFY.read_bytes())
        )
        if verified and not verify_only and state["revision"] == 0 and action == "resume":
            state = journal("commit", cursor=state["cursor"])
    done = (
        verified
        and not verify_only
        and state["revision"] == 1
        and state["commit"] == state["verdict"]
    )
    wave = recipe.ready_wave({"G09"}, {"G07"} if done else set())
    consumer = None
    if action == "consume":
        require(done and [step.id for step in wave] == ["G09"], "dependent blocked")
        payload = dict(state=state, product=json.loads(raw), rubric=sha(VERIFY.read_bytes()))
        output = subprocess.check_output(
            [sys.executable, "-IB", CONSUMER], input=json.dumps(payload).encode(), timeout=10
        )
        consumer = json.loads(output)
        require(
            consumer["vector"] == workspace
            and consumer["receipt"] == state["commit"]
            and consumer["check"] == payload["rubric"]
            and consumer["fixture_result"] == "passed"
            and consumer["dispatch_authorized"] is False
            and consumer["acceptance"] is None
            and consumer["live_handover"] is False,
            "changed dependent result",
        )
    return dict(
        state,
        trace=decision["trace"],
        ready=[step.id for step in wave],
        consumer=consumer,
        proposal=True,
        verified_fixture=verified,
        owner_acceptance=None,
        integrated=False,
        live_handover=False,
        dispatch_authorized=False,
    )


def restore_copy():
    # The caller supplies only a disposable copy, never the producer directory.
    original = Path("fixture-original.bin")
    require(
        original.is_file() and not original.is_symlink() and original.read_bytes() == b"{}\n",
        "invalid backup",
    )
    require(not Path(".ozagia").exists() and not Path(".ozagia").is_symlink(), "already attempted")
    state = recover("read")
    require(state["verified_fixture"] and state["ready"] == ["G09"], "uncommitted fixture")
    require(
        state["rows"][1]["data"]["workspace"] == sha(original.read_bytes()), "wrong initial bytes"
    )
    src = txn.read_source(
        Path.cwd(), str(PRODUCT), suffixes=(".json",), max_bytes=4096, error_cls=ValueError
    )
    txn.check_base(src, state["rows"][2]["data"]["workspace"], ValueError)
    backup = txn.write_source(Path.cwd(), src, original.read_bytes().decode(), error_cls=ValueError)
    require(
        Path(backup).read_bytes() == src.raw and PRODUCT.read_bytes() == original.read_bytes(),
        "rollback mismatch",
    )
    os._exit(74)  # interrupt before the host learns whether restoration finished


if __name__ == "__main__":
    require(Path.cwd().stat().st_mode & 0o777 == 0o700, "private fixture only")
    os.environ.pop("OZAGIA_STATE_DIR", None)
    # Serialize cooperating clients across journal read, edit and verification.
    fd = os.open(".", os.O_DIRECTORY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    action = sys.argv[1]
    if action == "begin":
        begin(Path(sys.argv[2]))
    elif action == "restore-copy":
        restore_copy()
    elif action in ("pause", "verify-only", "continue", "revoke"):
        print(json.dumps(journal(action)))
    elif action in ("read", "resume", "replay", "consume"):
        print(json.dumps(recover(action)))
    else:
        raise ValueError("unknown fixture action")
