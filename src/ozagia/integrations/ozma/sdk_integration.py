"""Rehearse the checked-out SDK change in a private, local Git repository."""

import fcntl
import os
import tempfile
from pathlib import Path

from ozagia.config import state_path
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from . import sdk_events, sdk_reverse_case as case
from .local_authority import require


def storage_product():
    """Rebuild the selected test addition from the original Ozagia supplement."""
    from ozagia.core.storage_combined import SUPPLEMENT

    text = (
        "# SPDX-License-Identifier: MIT\n"
        '"""Boundary cases for the in-memory storage reference model."""\n' + SUPPLEMENT
    )
    for reason, message in [
        ("not_found", "committed receipt missing for original caller"),
        ("unavailable", "committed item unavailable to original caller"),
    ]:
        old = f"            self.assertNotEqual(str(exc), '{reason}')\n            raise"
        require(text.count(old) == 1)
        text = text.replace(
            old,
            f"            if str(exc) != '{reason}':\n                raise\n            self.fail('{message}')",
        )
    return text


def storage_candidate(root, parent):
    import difflib

    path = sdk_events.SUPPLEMENT
    text = storage_product()
    lines = []
    source = "/dev/null"
    if git(root, "ls-tree", parent, "--", path):
        from .storage_isolation import ADDITION, MEDIA_CASE

        previous = git(root, "show", parent + ":" + path)
        if previous == (text + ADDITION).encode():
            text += ADDITION
            addition = MEDIA_CASE
        else:
            require(previous == text.encode())
            addition = ADDITION
        lines = text.splitlines(True)
        source = "a/" + path
        text += addition
    patch = "".join(
        difflib.unified_diff(lines, text.splitlines(True), source, "b/" + path)
    ).encode()
    tree = case.candidate_tree(root, parent, patch, text.encode(), path=path)
    return dict(
        candidate_tree=tree,
        product=case.checksum(text.encode()),
        patch=case.checksum(patch),
        path=path,
        base=parent,
    )


def rehearse(root, *, review=None, check_owner=None):
    root = Path(root).resolve(strict=True)

    def head(repo):
        return git(repo, "rev-parse", "--verify", "HEAD").decode().strip()

    revision = head(root)
    chain = git(root, "rev-list", "--parents", "-n", "1", revision).decode().split()
    require(len(chain) == 2)
    parent = chain[1]
    before = case.retention.compare(root, parent)["files"]
    after = case.retention.compare(root, revision)["files"]
    require(after[case.PATH] == case.retention.REVERSE_TEST)
    storage = before == after
    require(storage or before == case.retention.FILES)
    target = sdk_events.SUPPLEMENT if storage else case.PATH
    require(
        git(
            root,
            "diff",
            "--name-only",
            "--no-renames",
            "--ignore-submodules=none",
            "-z",
            parent,
            revision,
        )
        == target.encode() + b"\0"
    )
    tree = git(root, "rev-parse", revision + "^{tree}").decode().strip()
    folder = state_path(root, "sdk-rehearsals", digest([str(root), revision]))
    repo = folder / "scratch"

    def guard():
        if check_owner is not None:
            check_owner(revision)
        require(
            head(root) == revision
            and not any(
                os.path.lexists(d / n)
                for d in (
                    root,
                    root / ".ozagia",
                    folder.parent.parent,
                    folder,
                    repo,
                    repo / ".ozagia",
                )
                for n in ("STOP", "PAUSE")
            )
        )

    guard()
    require(folder.resolve() == folder and not os.environ.get("OZAGIA_STATE_DIR"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(folder.stat().st_uid == os.geteuid() and folder.stat().st_mode & 0o077 == 0)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guard()
        if not repo.exists():
            objects = (
                git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
                .decode()
                .rstrip("\n")
            )
            require(Path(objects).is_absolute() and "\n" not in objects)
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                fresh = Path(tmp) / "new"
                fresh.mkdir(mode=0o700)
                git(fresh, "init", "-q", "--template=")
                (fresh / ".git/objects/info/alternates").write_text(objects + "\n")
                # Git init creates a symbolic HEAD even on an unborn branch.
                # Only replace it unconditionally inside the unpublished new repo.
                git(fresh, "update-ref", "--no-deref", "HEAD", parent)
                require(
                    head(fresh) == parent and (fresh / ".git/HEAD").read_text().strip() == parent
                )
                guard()
                fresh.rename(repo)
        require(
            repo.resolve() == repo and (repo / ".git").is_dir() and not (repo / ".git").is_symlink()
        )
        require(git(repo, "rev-parse", "--absolute-git-dir").decode().strip() == str(repo / ".git"))
        transition = folder / "integrated"
        current = head(repo)
        require(current in (parent, revision))
        assessment = None
        if storage:
            candidate = storage_candidate(root, parent)
            require(candidate["candidate_tree"] == tree)
        if review is not None:
            require(storage and git(root, "ls-tree", parent, "--", target))
            if current == revision:
                assessment = review(root, parent, None, tree, guard)
                require(
                    assessment["base"] == parent and assessment["product"] == candidate["product"]
                )
        if current == parent and not transition.exists():
            guard()
            proposal = sdk_events.wake(repo)
            require(proposal["status"] == "passed")
            if storage:
                require(proposal["revision"] == parent and proposal["task"] == "verify")
                if git(root, "ls-tree", parent, "--", target):
                    proposed = proposal["proposal"]
                    if proposed["status"] == "verified":
                        proposed = proposed["followup"]
                    require(
                        proposed["status"] == "review_required"
                        and proposed["candidate_tree"] == tree
                        and proposed["product"] == candidate["product"]
                    )
                    if review is not None:
                        guard()
                        assessment = review(root, parent, proposed, tree, guard)
                        require(
                            assessment["base"] == parent
                            and assessment["tree"] == tree
                            and assessment["product"] == proposed["product"]
                            and assessment["verified"] is True
                        )
                else:
                    require(proposal["storage"] is None)
            else:
                require(proposal["task"] == "preview" and proposal["candidate_tree"] == tree)
            guard()
            git(repo, "update-ref", "--no-deref", "HEAD", revision, parent)
        guard()
        require(head(repo) == revision)
        if review is not None:
            require(assessment["tree"] == tree and assessment["verified"] is True)
        verified = sdk_events.wake(repo)
        match = verified.get("readback")
        if storage:
            result = verified.get("storage")
            require(
                result
                and result["status"] == "passed"
                and result["revision"] == revision
                and verified["revision"] == revision
            )
            observed = git(repo, "rev-parse", "HEAD^{tree}").decode().strip()
            changed = git(
                repo,
                "diff",
                "--no-renames",
                "--ignore-submodules=none",
                "--name-only",
                "-z",
                parent,
                "HEAD",
            )
            require(case.checksum(git(repo, "show", "HEAD:" + target)) == candidate["product"])
            if assessment is not None:
                require(
                    assessment["product"] == candidate["product"] and assessment["base"] == parent
                )
            match = dict(
                candidate,
                revision=revision,
                candidate_tree_match=candidate["candidate_tree"] == observed,
                exact_single_file=changed == target.encode() + b"\0",
                integrated_tree=observed,
                acceptance=None,
            )
            verified = dict(verified, role_readback=verified.get("readback"), readback=match)
        require(
            verified["status"] == "passed"
            and match
            and match["candidate_tree_match"] is True
            and match["exact_single_file"] is True
            and match["integrated_tree"] == tree
        )
        guard()
        # The rollback drill uses a second private ref. Never move the source or replay a completed drill.
        ref = "refs/ozagia/rollback"
        if not transition.exists():
            position = git(repo, "for-each-ref", "--format=%(objectname)", ref).decode().strip()
            if not position:
                git(repo, "update-ref", "--no-deref", ref, revision, "0" * 40)
                position = revision
            guard()
            if position == revision:
                git(repo, "update-ref", "--no-deref", ref, parent, revision)
            require(git(repo, "rev-parse", ref).decode().strip() == parent)
            with transition.open("x") as f:
                f.write(digest(match))
        require(
            transition.read_text() == digest(match)
            and git(repo, "rev-parse", ref).decode().strip() == parent
            and head(repo) == revision
        )
        guard()
        return dict(
            verified,
            assessment=assessment,
            rollback_revision=parent,
            scope="private SDK integration rehearsal",
            published=False,
            live_handover=False,
        )
    finally:
        os.close(fd)
