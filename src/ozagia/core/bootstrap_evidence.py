"""Offline bootstrap evidence. No admission, ownership transfer or task acceptance."""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

from ozagia.core.work_generation import digest
from ozagia.core.round_loop import save


def inventory(graph, git, runtime):
    from ozagia.core.writer_review import inspect_writers

    (member,) = [m for m in graph["members"] if m["id"] == "ozagia-bootstrap"]
    root, rev = Path(member["root"]), member["revision"]
    commands = tomllib.loads(git(root, "show", rev + ":pyproject.toml").decode())["project"][
        "scripts"
    ]
    files = (
        git(
            root,
            "ls-tree",
            "-r",
            "--name-only",
            rev,
            "--",
            "src/ozagia/edit",
            "src/ozagia/harness",
            "rust/noncore",
            "src/ozagia/core",
        )
        .decode()
        .splitlines()
    )
    writers = [
        p for p in files if p.startswith("src/ozagia/edit/") or "journal" in p or "runner" in p
    ]
    return dict(
        revision=rev,
        commands=commands,
        writer_candidates=writers,
        writer_evidence=inspect_writers(member, git, runtime),
        tools=[p for p in files if "tool" in p or p.endswith("Cargo.toml")],
        members={
            m["id"]: dict(
                revision=m["revision"],
                plans=[p["id"] for p in m["plans"]],
                omissions=m["omissions"],
            )
            for m in graph["members"]
        },
        unresolved=len(graph["unresolved_dependencies"]),
        rejected=len(graph["rejected_rows"]),
        authority="inventory only; writer ownership unverified",
    )


IMPORT = """import sys,json
sys.path.insert(0,sys.argv[1])
from ozagia.core import portfolio
graph=portfolio.load(sys.argv[2])
task=sys.argv[3]
print(json.dumps(dict(graph=graph,brief=portfolio.brief(graph,task),impact=portfolio.impact(graph,task))))"""

PARSE = """import sys,json
sys.path.insert(0,sys.argv[1])
from ozagia.core import portfolio
spec=json.load(sys.stdin)
print(json.dumps([portfolio._parse_plan(spec['project'],spec['plan'],text) for text in spec['texts']]))"""


def parity(graph, queue, manifest, importer, client, client_hash):
    if sha256(client.read_bytes()).hexdigest() != client_hash:
        raise ValueError("client pin mismatch")
    task = next(
        e["from"]
        for e in graph["edges"]
        if e["kind"] == "impacts" and e["from"].startswith("ozma-sdk")
    )

    def read():
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", "-c", IMPORT, importer, manifest, task], timeout=30
            )
        )

    first, second = read(), read()
    if first != second or first["graph"] != graph:
        raise ValueError("non-repeatable import")
    raw = json.dumps(graph).encode()

    def project(*args):
        return json.loads(subprocess.check_output([client, *args], input=raw, timeout=15))

    path = project("critical-path")
    checks = dict(
        queue=project("queue") == queue,
        brief=project("brief", task) == first["brief"],
        impact=project("impact", task) == first["impact"],
        critical_path=path["snapshot"] == graph["snapshot_digest"]
        and path["critical_path"] == graph["critical_path"],
    )
    return dict(
        verified=all(checks.values()),
        checks=checks,
        task=task,
        imports=2,
        graph=digest(graph),
        client=client_hash,
        counts=graph["counts"],
        critical_path_state=graph["critical_path"]["state"],
    )


def compare_rows(before, after, proposed):
    rows, rejected = before
    changed, other = after
    if rejected != other or len(rows) != len(changed) or not rows:
        raise ValueError("import coverage changed")
    ids = {r["id"] for r in rows}
    if len(ids) != len(rows):
        raise ValueError("ambiguous source")
    added = []
    removed = []
    for old, new in zip(rows, changed, strict=True):
        if dict(old, needs=new["needs"]) != new:
            raise ValueError("non-dependency field changed")
        prefix = old["id"].rsplit(":", 1)[0] + ":"
        for token in (Counter(new["needs"]) - Counter(old["needs"])).elements():
            if prefix + token not in ids:
                raise ValueError("unknown new dependency")
            added.append([old["id"], prefix + token])
        for token in (Counter(old["needs"]) - Counter(new["needs"])).elements():
            if prefix + token in ids or not re.fullmatch(
                r"[A-Z]+\d+[a-z]?[-–][A-Z]+\d+[a-z]?", token
            ):
                raise ValueError("unexpected dependency removal")
            removed.append([old["id"], token])
    if sorted(added) != sorted(proposed) or not removed or not added:
        raise ValueError("proposal and import disagree")
    return dict(tasks=len(rows), removed_ranges=removed, added_edges=added, rejected=len(rejected))


def reimport(graph, batch, proposals, importer, git):
    if (
        batch["verified"] is not True
        or batch["approval"] is not None
        or batch["dispatch_authorized"] is not False
    ):
        raise ValueError("unverified batch")
    ((name, plan),) = batch["plans"].items()
    project, plan_id = name.split(":")
    (member,) = [m for m in graph["members"] if m["id"] == project]
    (source,) = [p for p in member["plans"] if p["id"] == plan_id]
    if plan["revision"] != member["revision"] or plan["base"] != source["digest"]:
        raise ValueError("stale plan")
    raw = git(Path(member["root"]), "show", member["revision"] + ":" + plan["path"])
    if sha256(raw).hexdigest() != plan["base"]:
        raise ValueError("changed base")
    lines = raw.decode().splitlines(keepends=True)
    for p in proposals:
        if p["base"] != plan["base"] or p["source"] != plan["path"]:
            raise ValueError("wrong proposal")
        lines[p["line"] - 1] = p["replacement"]
    candidate = "".join(lines)
    if sha256(candidate.encode()).hexdigest() != plan["candidate_sha256"]:
        raise ValueError("candidate mismatch")
    payload = dict(
        project=project, plan=dict(id=plan_id, path=plan["path"]), texts=[raw.decode(), candidate]
    )
    before, after = json.loads(
        subprocess.check_output(
            [sys.executable, "-IB", "-c", PARSE, importer],
            input=json.dumps(payload).encode(),
            timeout=15,
        )
    )
    return dict(
        compare_rows(before, after, batch["proposed_edges"]),
        verified=True,
        base=plan["base"],
        candidate=plan["candidate_sha256"],
        applied=False,
    )


SUITES = {
    "writers": (
        "pytest",
        "tests/test_outcomes.py::test_idempotent_duplicate_and_payload_conflict",
        "tests/test_outcomes.py::test_torn_tail_is_truncated_on_recovery",
        "tests/test_outcomes.py::test_malformed_interior_fails_closed",
        "tests/test_outcomes.py::test_concurrent_process_writers_serialize",
        "tests/test_evidence_store.py::test_concurrent_duplicate_writes_store_one_record",
        "tests/test_evidence_store.py::test_malformed_interior_line_fails_closed",
        "tests/test_edit_txn.py::test_toctou_change_between_read_and_replace_is_refused",
        "tests/test_edit_txn.py::test_two_writes_in_one_second_keep_distinct_backups",
        "tests/test_edit_txn.py::test_adapters_write_only_through_the_txn_helper",
    ),
    "journal": ("cargo", "project-task-journal"),
    "admission": ("cargo", "portfolio-admission"),
    "scoped_journal": ("cargo", "scoped-journal"),
    "portfolio": ("pytest", "tests/test_portfolio.py"),
    "recovery": ("pytest", "tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply"),
    "coordination": (
        "pytest",
        "tests/test_work_generation.py::test_durable_preparation_survives_process_exit",
        "tests/test_work_generation.py::test_unconfirmed_terminal_row_cannot_upgrade_a_start",
        "tests/test_work_generation.py::test_restart_finishes_prepared_result_once",
        "tests/test_work_generation.py::test_blocked_diagnostic_restart",
        "tests/test_work_generation.py::test_reject_changed_diagnostic",
        "tests/test_drain_review.py::test_frontier_reconstruction",
        "tests/test_drain_review.py::test_operator_work_status",
        "tests/test_dependency_evidence.py::test_scoped_prerequisite_review",
        "tests/test_dependency_evidence.py::test_prerequisite_sources",
        "tests/test_prerequisite_suite.py::test_prerequisite_inventory",
        "tests/test_access_projection.py::test_access_projection",
        "tests/test_completion_checkpoint.py::test_held_drain_evidence",
        "tests/test_stream_host.py::test_plan_reconciliation",
        "tests/test_stream_host.py::test_plan_fanout_and_join",
        "tests/test_schedule_review.py",
        "tests/test_followup_history.py",
        "tests/test_selection_history.py",
        "tests/test_enrollment.py",
        "tests/test_candidate_history.py::test_candidate_preparation",
        "tests/test_control_ledger.py::test_prepared_control",
        "tests/test_intent_review.py",
        "tests/test_delta_portfolio.py",
        "tests/test_renewal_checks.py::test_renewal_completion_never_recreates_a_reservation",
        "tests/test_renewal_index.py::test_reviewed_publication_rechecks_evidence_before_rename",
        "tests/test_renewal_index.py::test_renewal_window_crossing",
        "tests/test_media_delivery.py::test_receipt_refresh_does_not_reuse_old_proposal",
        "tests/test_media_delivery.py::test_combined_inventory",
        "tests/test_media_delivery.py::test_combined_drain_identity",
        "tests/test_result_checks.py",
        "tests/test_migration_delivery.py",
        "tests/test_delivery_ci.py",
        "tests/test_plan_delivery.py",
        "tests/test_sdk_evidence.py",
        "tests/test_sdk_drift.py",
        "tests/test_inventory_review.py",
        "tests/test_inventory_repair.py",
        "tests/test_openapi_repair.py",
        "tests/test_schema_repair.py",
        "tests/test_mobile_projection.py",
        "tests/test_bootstrap_evidence.py::test_handover_report_drift",
        "tests/test_bootstrap_evidence.py::test_regression_identity",
        "tests/test_bootstrap_evidence.py::test_import_identity",
        "tests/test_bootstrap_evidence.py::test_reimport_identity",
        "tests/test_bootstrap_evidence.py::test_recovery_witness",
        "tests/test_bootstrap_evidence.py::test_writer_inventory",
        "tests/test_bootstrap_evidence.py::test_external_reviews",
        "tests/test_bootstrap_evidence.py::test_inventory_brief",
        "tests/test_bootstrap_evidence.py::test_inventory_subject",
        "tests/test_bootstrap_evidence.py::test_review_withdrawal",
        "tests/test_control_classification.py::test_control_audit",
        "tests/test_control_classification.py::test_gap_review",
        "tests/test_control_classification.py::test_cursor_boundary",
        "tests/test_control_classification.py::test_storage_boundaries",
        "tests/test_control_classification.py::test_storage_combined",
        "tests/test_control_classification.py::test_receipt_repair",
        "tests/test_control_classification.py::test_storage_delivery",
        "tests/test_control_classification.py::test_owner_comparison",
        "tests/test_control_classification.py::test_storage_bundle",
        "tests/test_control_classification.py::test_storage_review",
        "tests/test_control_classification.py::test_storage_deferral",
        "tests/test_control_classification.py::test_handover_deferral",
        "tests/test_control_classification.py::test_review_publication",
        "tests/test_control_classification.py::test_pair_commit",
        "tests/test_control_classification.py::test_pair_deferral",
        "tests/test_control_classification.py::test_connected_review",
        "tests/test_control_classification.py::test_transfer_review",
        "tests/test_control_classification.py::test_sdk_successor",
        "tests/test_control_classification.py::test_path_review",
        "tests/test_control_classification.py::test_plan_depth",
        "tests/test_control_classification.py::test_bundle_regression",
        "tests/test_control_classification.py::test_owner_repair",
        "tests/test_receipt_refresh.py::test_consumer_requires_published_refresh",
        "tests/test_media_handoff.py",
        "tests/test_media_impact.py",
        "tests/test_media_regeneration.py",
        "tests/test_consumer_intake.py::test_independent_contract",
        "tests/test_consumer_intake.py::test_only_state_changes_schedule_wake",
        "tests/test_consumer_intake.py::test_consumer_pair_race",
        "tests/test_consumer_intake.py::test_checker_uses_verified_bytes",
        "tests/test_consumer_intake.py::test_audit_refuses_opposite_verdict",
        "tests/test_project_runner.py",
        "tests/test_split_project_runner.py",
    ),
}
EXPECTED = {
    "journal": 76,
    "admission": 23,
    "scoped_journal": 12,
    "portfolio": 41,
    "coordination": 936,
    "recovery": 1,
    "writers": 9,
}


def rust_inventory(text):
    # A test that launches another libtest process can split the parent status
    # line. Count only complete top-level batches; children here are filtered.
    counts = re.findall(
        r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;",
        text,
        re.M,
    )
    names = list(dict.fromkeys(re.findall(r"^test (\S+) \.\.\. (?:ok)?$", text, re.M)))
    return names if len(names) == sum(map(int, counts)) else []


def offline_check(name, runtime, scratch, target):
    kind, *args = SUITES[name]
    # Journal files require private ancestors. Bind the coordination scratch
    # at /tmp only in the test's private mount and network namespace.
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        env = dict(
            PATH=os.environ["PATH"],
            HOME=temp,
            TMPDIR=temp,
            LANG="C.UTF-8",
            CARGO_NET_OFFLINE="true",
            CARGO_BUILD_JOBS="1",
            CARGO_TARGET_DIR=str(target),
            CARGO_HOME=os.environ.get("CARGO_HOME", str(Path.home() / ".cargo")),
            RUSTUP_HOME=os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup")),
            PYTHONDONTWRITEBYTECODE="1",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            NO_PROXY="127.0.0.1,localhost",
        )
        if kind == "cargo":
            cmd = [
                "cargo",
                "test",
                "--locked",
                "--offline",
                "--manifest-path",
                f"rust/noncore/{args[0]}/Cargo.toml",
                "--",
                "--test-threads=1",
            ]
        else:
            cmd = [
                str(runtime / ".venv/bin/python"),
                "-B",
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "-v",
                "--tb=short",
                "--basetemp",
                temp + "/test",
                *args,
            ]
        if name in ("journal", "scoped_journal"):
            cmd = [
                "unshare", "-Ur", "-m", "-n", "--propagation", "private",
                "/bin/sh", "-ec", '/usr/bin/mount --bind "$TMPDIR" /tmp\nexport TMPDIR=/tmp HOME=/tmp\nexec "$@"',
                "journal", *cmd,
            ]
        proc = subprocess.run(
            cmd, cwd=runtime, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=160
        )
        text = proc.stdout.decode(errors="replace")
        tests = (
            rust_inventory(text)
            if kind == "cargo"
            else re.findall(r"^(tests/\S+) PASSED", text, re.M)
        )
        failed = re.findall(r"^(?:FAILED |test )(\S+)(?: \.\.\. FAILED| - |$)", text, re.M)
        ok = (
            proc.returncode == 0
            and len(tests) == EXPECTED[name]
            and not failed
            and not re.search(r"\b(?:SKIPPED|XFAIL|XPASS|[1-9]\d* ignored)\b", text)
        )
        report = dict(
            verified=ok,
            tests=tests,
            failed=failed,
            returncode=proc.returncode,
            log_sha256=sha256(proc.stdout).hexdigest(),
            scope="offline regression only",
            live_handover=False,
        )
        if name == "recovery" and ok:
            (path,) = [
                p
                for p in Path(temp + "/test").glob("*/b4-report.json")
                if not p.parent.is_symlink()
            ]
            from ozagia.core.recovery_witness import capture
            from ozagia.core.renewal_review import _unique
            proof = json.loads(path.read_bytes(), object_pairs_hook=_unique)
            witness = capture(path.parent, proof)
            report.update(
                witness=witness,
                interruption=proof["interrupted"]["status"],
                reconciliation=proof["reconciliation"]["status"],
                verifier=proof["review"]["verifier_sha256"],
                report_digest=digest(proof),
                witness_digest=digest(witness),
                before=proof["review"]["before"]["returncode"],
                after=proof["review"]["after"]["returncode"],
            )
            report["verified"] = (
                report["interruption"] == "lost_edit_reply"
                and report["reconciliation"] == "committed_no_replay"
                and report["before"] == 1
                and report["after"] == 0
            )
        return report


def bootstrap(work, graph, queue, git, runtime, importer, manifest, client, client_hash, target):
    """Register regression evidence only. Portfolio dependencies and approvals remain intact."""
    if graph["snapshot_digest"] != work.snapshot or queue["snapshot_digest"] != work.snapshot:
        raise ValueError("changed bootstrap snapshot")
    revision = git(runtime, "rev-parse", "HEAD").decode().strip()
    source = git(importer.parent, "rev-parse", "HEAD").decode().strip()
    pins = dict(runtime=revision, importer=source, client=client_hash)
    keys = {}

    def add(label, callback, parents=(), heavy=True):
        key = work.add(
            "ozagia-bootstrap", "bootstrap-" + label, pins, callback, parents=parents, heavy=heavy
        )
        keys[label] = key
        return key

    inv = add("inventory", lambda: inventory(graph, git, runtime), heavy=True)
    if inv in work.results:
        add("parity", lambda: parity(graph, queue, manifest, importer, client, client_hash), [inv])
    for label in SUITES:
        add(label, lambda name=label: offline_check(name, runtime, work.state, target))
    impl = json.loads((work.state / "implementation.json").read_bytes())
    if impl["snapshot"] != work.snapshot:
        raise ValueError("stale proposal batch")
    batch = impl.get("combined_ranges")
    if batch in work.results and work.results[batch].get("verified") is True:
        proposals = [
            entry["proposal"]
            for entry in impl["requirements"].values()
            if entry.get("proposal") in work.results
            and "changes" in work.results[entry["proposal"]]
        ]
        add(
            "reimport",
            lambda: reimport(
                graph, work.results[batch], [work.results[k] for k in proposals], importer, git
            ),
            [batch, *proposals],
        )
    from ozagia.core import candidate_review, connected_fixture, dependent_evidence

    links = candidate_review.register(work, graph, queue, keys.get("parity"), pins, runtime, target)
    if links:
        impl["candidate_review"] = links
        evidence = dependent_evidence.register(work, graph, impl)
        if evidence:
            impl["dependent_evidence"] = evidence
            from ozagia.core import sdk_dispatch_tests
            sdk_dispatch_tests.register(work, graph, impl)
            from ozagia.core import sdk_interaction_tests
            sdk_interaction_tests.register(work, graph, impl)
        if work.snapshot in connected_fixture.BINDINGS:
            link = connected_fixture.register(work, impl, keys, pins, runtime, target, Path(manifest).parent)
            if link:
                impl["connected_fixture"] = link
    from ozagia.core import storage_review
    storage_review.register(work, graph, impl)
    from ozagia.core import sdk_receipt_tests
    sdk_receipt_tests.register(work, graph, impl)
    from ozagia.core import sdk_stack
    sdk_stack.register(work, graph, impl)
    from ozagia.core import sdk_meta_review
    sdk_meta_review.register(work, graph, impl)
    from ozagia.core import path_review
    path_review.register(work, graph, impl, keys.get('parity'))
    from ozagia.core import plan_depth
    plan_depth.register(work, graph, impl, keys.get('reimport'))
    save(work.state / "implementation.json", impl)
    status = {}
    for label, key in keys.items():
        result = work.results.get(key, {})
        status[label] = dict(
            record=key,
            status=work.records[key]["status"],
            verified=result.get("verified"),
            tests=len(result.get("tests", [])),
        )
    save(
        work.state / "bootstrap.json",
        dict(
            snapshot=work.snapshot,
            pins=pins,
            checks=status,
            expected_tests=EXPECTED,
            regression_checks_passed=all(status[k]["verified"] is True for k in SUITES),
            review_required=[
                label
                for label, row in status.items()
                if row["status"] in ("blocked", "interrupted") or row["verified"] is False
            ],
            authority_required=[
                "independent evidence acceptance",
                "trusted claim authority",
                "operator-approved live pilot",
                "scope owner release and claim with rollback drill",
            ],
            approval=None,
            live_handover=False,
            dispatch_authorized=False,
        ),
    )
    from ozagia.core.bootstrap_review import register

    register(work, graph)
