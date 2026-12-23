"""Collect bounded local review context from an exported storage commit."""

import json
import os
import tempfile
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
    extending = count == 13 and test == "test_retry_item_conflict"
    data = pinned(storage.TARGET, product)
    require(storage.case.checksum(data) == assessment["product"] == local["readback"]["product"])
    require(
        assessment["tests"] == local["storage"]["tests"]
        and len(set(assessment["tests"])) == count + int(not extending)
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
    changed = verifier.control(model, count, test)
    require(
        assessment["results"]
        == dict(
            parent_with_fault_passed=count,
            candidate_passed=count + int(not extending),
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
        if extending
        else "",
        fixture=before.split(b"    def test_", 1)[0].decode(),
        reference_model=model.split(b"\ndef exclude_members(", 1)[0].decode(),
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


def advisory(prepared, reviewer, guard):
    """Request one advisory report from a trusted host's local reviewer."""
    context = prepared["review_packet"]
    root = Path(prepared["review_checkout"]["path"])

    def check():
        guard()
        require(
            root.resolve() == root
            and root.parent.stat().st_uid == os.geteuid()
            and not root.parent.stat().st_mode & 0o077
        )
        require(
            not any(
                os.path.lexists(d / n)
                for d in (root.parent, root, root / ".ozagia")
                for n in ("STOP", "PAUSE")
            )
        )
        require(
            packet(prepared) == context
            and not git(root, "status", "--porcelain", "--untracked-files=all")
        )

    check()
    identity = getattr(reviewer, "reviewer_id", None)
    require(type(identity) is str and identity.strip() and len(identity) <= 128)
    token = digest([identity, context])
    folder = root.parent / ("review-" + token)
    report = folder / "report.json"
    if not getattr(reviewer, "available", True) and not folder.exists():
        return dict(status="held", reason="local reviewer unavailable", approval=None)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        require(
            folder.resolve() == folder
            and folder.is_dir()
            and folder.stat().st_uid == os.geteuid()
            and not folder.stat().st_mode & 0o077
        )
        if not report.exists():
            return dict(
                status="held",
                reason="review request needs reconciliation",
                packet=token,
                approval=None,
            )
        require(report.is_file() and not report.is_symlink() and report.stat().st_size <= 131072)
        saved = json.loads(report.read_bytes())
        require(
            saved["packet"] == token
            and saved["commit"] == context["commit"]
            and saved["digest"] == digest([token, saved["text"]])
        )
        text = saved["text"]
        reused = True
    else:
        check()
        text = reviewer(json.loads(json.dumps(context)))
        check()
        require(reviewer.reviewer_id == identity)
        require(type(text) is str and text.strip() and len(text.encode()) <= 16384)
        saved = dict(
            packet=token, commit=context["commit"], text=text, digest=digest([token, text])
        )
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(json.dumps(saved, ensure_ascii=False).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
        check()
        os.link(tmp.name, report)
        os.unlink(tmp.name)
        reused = False
    check()
    require(type(text) is str and text.strip() and len(text.encode()) <= 16384)
    return dict(
        status="reported",
        reviewer=identity,
        packet=token,
        text=text,
        reused=reused,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
    )
