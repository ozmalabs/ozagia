"""Collect bounded local review context from an exported storage commit."""

import json
from pathlib import Path

from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from . import sdk_storage_verifier as verifier, storage_isolation as storage
from .local_authority import require


def packet(prepared):
    export = prepared["review_checkout"]
    repo = Path(export["path"])
    commit = prepared["candidate"]
    base = prepared["base"]
    local = prepared["local"]
    assessment = prepared["assessment"]
    require(
        export["commit"] == commit == local["revision"]
        and local["rollback_revision"] == base == assessment["base"]
    )
    require(
        local["status"] == "passed"
        and local["storage"]["status"] == "passed"
        and local["storage"]["revision"] == commit
    )
    require(
        assessment["verified"] is True
        and assessment["approval"] is None
        and assessment["verification"] == "local process"
    )
    require(
        git(repo, "rev-list", "--parents", "-n", "1", "HEAD").decode().split() == [commit, base]
    )
    tree = git(repo, "rev-parse", commit + "^{tree}").decode().strip()
    require(tree == prepared["tree"] == assessment["tree"] == local["readback"]["integrated_tree"])
    require(
        git(repo, "diff", "--name-only", "-z", "--no-renames", base, commit)
        == storage.TARGET.encode() + b"\0"
    )

    def pinned(path, blob):
        require(
            git(repo, "ls-tree", commit, "--", path) == f"100644 blob {blob}\t{path}\n".encode()
        )
        return git(repo, "show", commit + ":" + path)

    original = git(repo, "rev-parse", base + ":" + storage.TARGET).decode().strip()
    require(original in verifier.CASES)
    product, count, test = verifier.CASES[original]
    data = pinned(storage.TARGET, product)
    require(storage.case.checksum(data) == assessment["product"] == local["readback"]["product"])
    require(
        assessment["tests"] == local["storage"]["tests"]
        and len(set(assessment["tests"])) == count + int(count != 13)
    )
    require(
        assessment["detected"] == storage.MODULE + ".StorageSupplement." + test
        and assessment["detected"] in assessment["tests"]
    )
    model = pinned(storage.MODEL, "45f537d5753855a76198470f05794911d537db40")
    contract = json.loads(pinned(storage.CONTRACT, storage.CONTRACT_BLOB))
    guarantees = contract["operations"]["commit"]["guarantees"]
    before = git(repo, "show", base + ":" + storage.TARGET)
    require(data.startswith(before) and before.count(b"    def seed(self):") == 1)
    changed = verifier.control(model, count)
    require(
        assessment["results"]
        == dict(
            parent_with_fault_passed=count,
            candidate_passed=count + int(count != 13),
            candidate_with_fault_failed=[assessment["detected"]],
        )
    )
    context = dict(
        base=base,
        commit=commit,
        tree=tree,
        product=assessment["product"],
        file=storage.TARGET,
        addition=data[len(before) :].decode(),
        prior_test=before.decode().split("    def test_retry_item_conflict", 1)[-1]
        if count == 13
        else "",
        fixture=before.split(b"    def test_", 1)[0].decode(),
        reference_model=model.split(b"    def open(", 1)[0].decode(),
        contract=storage.CONTRACT,
        guarantees=guarantees[1:4],
        tests=assessment["tests"],
        detected=assessment["detected"],
        fault_only="\n".join(
            line
            for line in changed.decode().splitlines()
            if line not in model.decode().splitlines()
        ),
        results=assessment["results"],
        rollback=base,
        assessment_digest=digest(assessment),
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )
    require(len(json.dumps(context)) < 16384)
    return context
