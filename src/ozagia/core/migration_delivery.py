"""Check the published migration rename against Ozagia's immutable proposal."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess

from ozagia.core.connected_fixture import V76
from ozagia.core.proposal_reconciliation import RENAME
from ozagia.core.work_generation import digest

BASE = "05ebf951180f7b2a18e675c0b0fb3ca76ee49441"
COMMIT = "bd867c969449abc91d1b55bba915e287b2156192"
TREE = "7f1c08657db75a3b96aaea927d7a570dd18948d6"
FILE = "conformance/suites/core/test_schema_migrations.py"
OLD = "test_pin_only_directory_residual_is_rejected_by_old_and_current_readers"
NEW = "test_directory_residual_accepted_by_old_and_current_rejected_by_downstream_pin"
KIND = "migration-delivery-v1"


def require(ok):
    if not ok:
        raise ValueError("unbound SDK migration delivery")


def original(root, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-C", root, *args],
        timeout=15,
        env=dict(
            PATH=os.environ["PATH"],
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_LAZY_FETCH="1",
            GIT_ALLOW_PROTOCOL="",
            GIT_TERMINAL_PROMPT="0",
        ),
    )


def inspect(member, reconciliation, proposal, verification):
    require(
        member["id"] == "ozma-sdk-coherence"
        and member["revision"] == BASE
        and member["observed"]["head"] == BASE
        and member["observed"]["state"] == "clean"
        and reconciliation["verified"] is True
        and reconciliation["approval"] is None
        and reconciliation["acceptance"] is None
        and reconciliation["dispatch_authorized"] is False
        and reconciliation["links"][RENAME]["revision"] == BASE
        and proposal["file"] == FILE
        and proposal["old"] == OLD
        and proposal["new"] == NEW
        and proposal["status"] == "review_required"
        and proposal["approval"] is None
        and proposal["dispatch_authorized"] is False
        and verification["verified"] is True
        and verification["scope"] == "test name only"
    )
    root = Path(member["root"])
    require(
        original(root, "show", "-s", "--format=%P %T", COMMIT).split()
        == [BASE.encode(), TREE.encode()]
    )
    require(
        original(
            root,
            "diff-tree",
            "--no-commit-id",
            "--name-status",
            "-r",
            "--no-renames",
            "-z",
            BASE,
            COMMIT,
        )
        == b"M\0" + FILE.encode() + b"\0"
    )
    for rev in (BASE, COMMIT):
        require(original(root, "ls-tree", rev, "--", FILE).startswith(b"100644 blob "))
    before = original(root, "show", BASE + ":" + FILE)
    after = original(root, "show", COMMIT + ":" + FILE)
    require(
        before.count(OLD.encode()) == 1
        and NEW.encode() not in before
        and after == before.replace(OLD.encode(), NEW.encode()) == proposal["candidate"].encode()
        and sha256(before).hexdigest() == proposal["base"]
        and sha256(after).hexdigest() == proposal["sha256"] == reconciliation["files"][FILE]
    )
    for label in ("before", "after"):
        run = verification[label]
        require(
            run["count"] == len(run["tests"]) == len(set(run["tests"])) == 4
            and run["errors"] == run["excluded"] == run["failed_tests"] == []
            and run["failures"] == 0
        )
    prefix = "test_schema_migrations.SchemaMigrations."
    tests = set(verification["before"]["tests"])
    require(
        prefix + OLD in tests
        and (tests - {prefix + OLD}) | {prefix + NEW} == set(verification["after"]["tests"])
    )
    return dict(
        commit=COMMIT,
        parent=BASE,
        tree=TREE,
        file=FILE,
        content=proposal["sha256"],
        verified=True,
        scope="local Git object comparison only",
        tests=4,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def register(work, stages, member):
    key = stages.get("proposal_reconciliation")
    if work.snapshot != V76 or key not in work.results:
        return
    link = work.results[key]["links"][RENAME]
    parents = [key, link["proposal"], link["verification"]]
    record = work.add(
        "ozma-sdk-coherence",
        KIND,
        [COMMIT, TREE, digest(Path(__file__).read_text())],
        lambda: inspect(member, *(work.results[k] for k in parents)),
        parents=parents,
    )
    if record in work.results:
        stages["migration_delivery"] = dict(record=record, **work.results[record])


def audit(graph, impl, queue, read):
    delivery = queue.get("migration_delivery")
    require(delivery == impl.get("migration_delivery"))
    if graph["snapshot_digest"] != V76:
        require(delivery is None)
        return
    require(isinstance(delivery, dict))
    record = read(delivery["record"], KIND)
    key = impl["proposal_reconciliation"]
    proof = read(key, "proposal-reconciliation-v1")
    link = proof["result"]["links"][RENAME]
    proposal = read(link["proposal"], "implementation-v1")
    verification = read(link["verification"], "independent-check-v1")
    require(
        record["scope"]["parents"]
        == {
            key: proof["digest"],
            link["proposal"]: proposal["digest"],
            link["verification"]: verification["digest"],
        }
        and verification["scope"]["parents"] == {link["proposal"]: proposal["digest"]}
    )
    (member,) = [m for m in graph["members"] if m["id"] == "ozma-sdk-coherence"]
    expected = inspect(member, proof["result"], proposal["result"], verification["result"])
    require(
        record["result"] == expected and delivery == dict(record=delivery["record"], **expected)
    )
