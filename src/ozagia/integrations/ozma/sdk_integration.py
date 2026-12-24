"""Rehearse the checked-out SDK change in a private, local Git repository."""

import fcntl
import json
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
        from .storage_isolation import (
            ADDITION,
            MEDIA_CASE,
            REVISION_CASE,
            ITEM_CASE,
            EFFECT_CASE,
            REVOCATION_CASE,
            HEAD_CASE,
            QUOTA_CASE,
            STALE_CASE,
            LOOKUP_CASE,
            REJECTED_CASE,
            CONFLICT_CASE,
            DENIED_CASE, RETRY_CASE, CHANGE_CASE, SCOPE_CASE, REUSE_CASE, COLLECTION_CASE, CURSOR_CASE,
        )

        previous = git(root, "show", parent + ":" + path)
        revoked = (
            text + ADDITION + MEDIA_CASE + REVISION_CASE + ITEM_CASE + EFFECT_CASE + REVOCATION_CASE
        )
        through_reuse = (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE
                         + CONFLICT_CASE + DENIED_CASE + RETRY_CASE + CHANGE_CASE + SCOPE_CASE + REUSE_CASE)
        if previous == (through_reuse + COLLECTION_CASE).encode():
            text = previous.decode()
            addition = CURSOR_CASE
        elif previous == through_reuse.encode():
            text = previous.decode()
            addition = COLLECTION_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE + CONFLICT_CASE + DENIED_CASE + RETRY_CASE + CHANGE_CASE + SCOPE_CASE).encode():
            text = previous.decode()
            addition = REUSE_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE + CONFLICT_CASE + DENIED_CASE + RETRY_CASE + CHANGE_CASE).encode():
            text = previous.decode()
            addition = SCOPE_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE + CONFLICT_CASE + DENIED_CASE + RETRY_CASE).encode():
            text = previous.decode()
            addition = CHANGE_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE + CONFLICT_CASE + DENIED_CASE).encode():
            text = previous.decode()
            addition = RETRY_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE + CONFLICT_CASE).encode():
            text = previous.decode()
            addition = DENIED_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE + REJECTED_CASE).encode():
            text = previous.decode()
            addition = CONFLICT_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE).encode():
            text = revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE + LOOKUP_CASE
            addition = REJECTED_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE).encode():
            text = revoked + HEAD_CASE + QUOTA_CASE + STALE_CASE
            addition = LOOKUP_CASE
        elif previous == (revoked + HEAD_CASE + QUOTA_CASE).encode():
            text = revoked + HEAD_CASE + QUOTA_CASE
            addition = STALE_CASE
        elif previous == (revoked + HEAD_CASE).encode():
            text = revoked + HEAD_CASE
            addition = QUOTA_CASE
        elif previous == revoked.encode():
            text = revoked
            addition = HEAD_CASE
        elif (
            previous
            == (text + ADDITION + MEDIA_CASE + REVISION_CASE + ITEM_CASE + EFFECT_CASE).encode()
        ):
            text += ADDITION + MEDIA_CASE + REVISION_CASE + ITEM_CASE + EFFECT_CASE
            addition = REVOCATION_CASE
        elif previous == (text + ADDITION + MEDIA_CASE + REVISION_CASE + ITEM_CASE).encode():
            text += ADDITION + MEDIA_CASE + REVISION_CASE + ITEM_CASE
            addition = EFFECT_CASE
        elif previous == (text + ADDITION + MEDIA_CASE + REVISION_CASE).encode():
            text += ADDITION + MEDIA_CASE + REVISION_CASE
            addition = ITEM_CASE
        elif previous == (text + ADDITION + MEDIA_CASE).encode():
            text += ADDITION + MEDIA_CASE
            addition = REVISION_CASE
        elif previous == (text + ADDITION).encode():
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


def prepare_storage(root, *, review, stopped):
    """Build one private test commit from a selected SDK event. Never publish it."""
    with sdk_events.owner(root) as checkout:
        return _prepare_owned(checkout, review=review, stopped=stopped)


def candidate_folder(checkout, base):
    from . import sdk_storage_verifier

    return state_path(
        checkout,
        "sdk-candidates",
        base + "-" + digest(Path(sdk_storage_verifier.__file__).read_bytes().hex()),
    )


def check_roles(folder, saved):
    import sqlite3
    from contextlib import closing
    from .local_sdk_workers import SCOPE, ROLES

    path = folder / "mock-leases.sqlite"

    def stable():
        require(path.is_file() and path.resolve() == path)
        require(
            not any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-journal", "-shm"))
        )
        info = path.stat()
        return info.st_dev, info.st_ino, info.st_ctime_ns

    before = stable()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        try:
            rows = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT ref FROM delta_ledger WHERE scope=? AND kind=? ORDER BY seq",
                    (SCOPE, "org.ozma.role-transition/1"),
                )
            ]
            require(
                db.execute(
                    "SELECT role,generation,lease FROM role_current WHERE scope=? ORDER BY role",
                    (SCOPE,),
                ).fetchall()
                == [("review", 1, None), ("writer", 1, None)]
            )
        except sqlite3.Error as exc:
            raise PermissionError("invalid local lease history") from exc
    require(stable() == before)
    pids = saved["writer_pid"], saved["assessment"]["pid"]
    require(
        len(rows) == 4 and len(set(pids)) == 2 and all(type(pid) is int and pid > 0 for pid in pids)
    )
    for role, proof, claim, release in [
        ("review", saved["assessment"]["review_lease"], *rows[:2]),
        ("writer", saved["writer_lease"], *rows[2:]),
    ]:
        require(
            claim["role"] == release["role"] == role
            and claim["agent"] == release["agent"] == proof["agent"] == "mock." + role
        )
        receipt = claim["result"]
        require(
            receipt["holder"]["agent"] == proof["agent"]
            and receipt["role"] == role
            and receipt["scope"] == SCOPE
            and receipt["operations"] == [ROLES[role]]
            and receipt["generation"] == receipt["revision"] == 1
        )
        require(
            claim["action"] == "acquire"
            and release["action"] == "release"
            and release["result"] == dict(id=claim["result"]["id"], revision=1, action="release")
        )
        require(
            proof["receipt"] == digest(claim["result"])
            and proof["provider"] == "local-mock"
            and proof["generation"] == 1
            and proof["dispatch_authorized"] is False
            and proof["acceptance"] is None
        )
    require(rows[0]["result"]["epoch"] == rows[2]["result"]["epoch"])


def candidate_readback(checkout, match, tests, detected, patch):
    """Link a direct integration to the exact local private commit, when present."""
    base = match["base"]
    folder = candidate_folder(checkout, base)
    if not os.path.lexists(folder):
        return None
    repo = folder / "repo"
    require(
        folder.resolve() == folder
        and repo.resolve() == repo
        and (repo / ".git").resolve() == repo / ".git"
    )
    require(folder.stat().st_uid == os.geteuid() and folder.stat().st_mode & 0o077 == 0)
    for name in ("verification.json", "change.patch"):
        path = folder / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size < 131072)
    saved = json.loads((folder / "verification.json").read_bytes())
    check_roles(folder, saved)
    raw = (folder / "change.patch").read_bytes()
    require(case.checksum(raw) == match["patch"] if patch is None else raw == patch.encode())
    assessment = saved["assessment"]
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    require(commit == saved["commit"] and not git(repo, "remote"))
    require(
        git(repo, "rev-list", "--parents", "-n", "1", commit).decode().split() == [commit, base]
    )
    tree = git(repo, "rev-parse", "HEAD^{tree}").decode().strip()
    require(
        match["candidate_tree_match"]
        and match["exact_single_file"]
        and tree == match["integrated_tree"]
    )
    require(
        assessment["verified"] is True
        and assessment["base"] == base
        and assessment["tree"] == tree
        and assessment["product"] == match["product"]
    )
    require(
        assessment["tests"] == tests
        and assessment["detected"] == detected
        and assessment["verification"] == "local process"
        and assessment["approval"] is None
    )
    return dict(
        commit=commit,
        assessment_digest=digest(assessment),
        tests=len(tests),
        detected=detected,
        approval=None,
    )


def stage_review(checkout, prepared, destination, stopped):
    """Materialize a local review checkout without advancing any shared ref."""
    import contextlib

    base = prepared["base"]
    commit = prepared["candidate"]
    source = candidate_folder(checkout, base) / "repo"
    parent = Path(destination).resolve(strict=True)
    require(parent != checkout and checkout not in parent.parents)
    require(
        parent.is_dir()
        and parent.stat().st_uid == os.geteuid()
        and parent.stat().st_mode & 0o077 == 0
    )
    target = parent / commit

    def guard():
        require(
            not stopped()
            and not any(
                os.path.lexists(d / n)
                for d in (
                    checkout,
                    checkout / ".ozagia",
                    parent,
                    target,
                    target / ".ozagia",
                    source.parent,
                    source.parent.parent,
                )
                for n in ("STOP", "PAUSE")
            )
        )
        require(
            git(checkout, "rev-parse", "HEAD").decode().strip() == base
            and git(source, "rev-parse", "HEAD").decode().strip() == commit
        )

    def check(path):
        guard()
        require(
            path.resolve() == path
            and (path / ".git").resolve() == path / ".git"
            and (path / ".git").is_dir()
        )
        require(
            not os.path.lexists(path / ".git/objects/info/alternates")
            and (path / ".git/HEAD").read_text().strip() == commit
        )
        require((path / ".git/shallow").read_text().strip() == base)
        require(
            not git(path, "remote")
            and not git(path, "status", "--porcelain", "--untracked-files=all")
        )
        require(
            git(path, "rev-parse", "HEAD").decode().strip() == commit
            and git(path, "rev-parse", "HEAD^{tree}").decode().strip() == prepared["tree"]
        )
        require(
            git(path, "rev-list", "--parents", "-n", "1", "HEAD").decode().split() == [commit, base]
        )

    guard()
    with contextlib.ExitStack() as stack:
        fd = os.open(parent, os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        reused = os.path.lexists(target)
        if not reused:
            with tempfile.TemporaryDirectory(dir=parent) as scratch:
                fresh = Path(scratch) / "review"
                fresh.mkdir(mode=0o700)
                git(fresh, "init", "-q", "--template=")
                objects = source / ".git/objects"
                require(objects.resolve() == objects and "\n" not in str(objects))
                (fresh / ".git/objects/info/alternates").write_text(str(objects) + "\n")
                (fresh / ".git/shallow").write_text(base + "\n")
                git(fresh, "checkout", "--quiet", "--detach", commit)
                git(fresh, "-c", "pack.threads=1", "repack", "-a", "-d")
                (fresh / ".git/objects/info/alternates").unlink()
                git(fresh, "fsck", "--connectivity-only", "--no-dangling")
                check(fresh)
                guard()
                require(not os.path.lexists(target))
                fresh.rename(target)
        check(target)
        return dict(path=str(target), commit=commit, reused=reused, approval=None)


def _prepare_owned(checkout, *, review, stopped, event=None):
    import time
    from . import sdk_storage_verifier, local_sdk_workers

    builtin = review is sdk_storage_verifier.review
    require(event is None or builtin)
    base = git(checkout, "rev-parse", "HEAD").decode().strip()
    folder = state_path(checkout, "sdk-candidates", base)
    if builtin:
        # A custom host's assessment cannot substitute for the built-in checker.
        folder = candidate_folder(checkout, base)
    require(not os.environ.get("OZAGIA_STATE_DIR") and folder.resolve() == folder)

    def guard():
        require(
            not stopped()
            and not any(
                os.path.lexists(d / name)
                for d in (
                    checkout,
                    checkout / ".ozagia",
                    folder.parent / base,
                    folder.parent,
                    folder,
                )
                for name in ("STOP", "PAUSE")
            )
        )
        require(git(checkout, "rev-parse", "HEAD").decode().strip() == base)

    guard()
    if event is None:
        event = sdk_events.wake(checkout)
    require(
        event["status"] == "passed"
        and event["revision"] == base
        and event["storage"]["status"] == "passed"
    )
    proposal = event["proposal"]
    if proposal["status"] == "verified":
        proposal = (
            proposal.get('cursor_check') or proposal.get('collection_check') or proposal.get('reuse_check') or proposal.get('scope_check') or proposal.get('denied_change_check') or proposal.get('denied_retry_check') or proposal.get('denied_check') or proposal.get('conflict_check') or proposal.get('rejected_check') or proposal.get('lookup_check') or proposal.get('stale_check') or proposal.get('quota_check') or proposal.get("head_check")
            or proposal.get("revocation_check")
            or proposal.get("effect_check")
            or proposal.get("item_check")
            or proposal.get("revision_check")
            or proposal["followup"]
        )
    require(proposal["status"] == "review_required" and proposal["revision"] == base)
    expected = storage_candidate(checkout, base)
    tree = expected["candidate_tree"]
    require(
        proposal["candidate_tree"] == tree
        and proposal["product"] == expected["product"]
        and case.checksum(proposal["preview"].encode()) == expected["patch"]
    )

    def validate(assessment):
        require(
            assessment["verified"] is True
            and assessment["base"] == base
            and assessment["tree"] == tree
            and assessment["product"] == expected["product"]
        )
        require(
            assessment.get("approval") is None
            and assessment.get("acceptance") is None
            and not assessment.get("dispatch_authorized")
        )

    def inspect(repo):
        guard()
        require(
            not git(repo, "remote")
            and git(repo, "rev-parse", "HEAD^{tree}").decode().strip() == tree
        )
        commit = git(repo, "rev-parse", "HEAD").decode().strip()
        require(
            git(repo, "rev-list", "--parents", "-n", "1", commit).decode().split() == [commit, base]
        )
        return commit

    guard()
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        folder.parent.stat().st_uid == os.geteuid() and folder.parent.stat().st_mode & 0o077 == 0
    )
    reused = folder.exists()
    if not reused:
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            stage = Path(tmp) / "candidate"
            stage.mkdir(mode=0o700)
            epoch = time.time_ns() // 1000000
            assessment = review(
                checkout,
                base,
                proposal,
                tree,
                guard,
                **(dict(stage=stage, epoch=epoch) if builtin else {}),
            )
            guard()
            validate(assessment)

            def install():
                guard()
                repo = stage / "repo"
                repo.mkdir(mode=0o700)
                git(repo, "init", "-q", "--template=")
                objects = (
                    git(checkout, "rev-parse", "--path-format=absolute", "--git-path", "objects")
                    .decode()
                    .rstrip("\n")
                )
                require(Path(objects).is_absolute() and "\n" not in objects)
                (repo / ".git/objects/info/alternates").write_text(objects + "\n")
                git(repo, "read-tree", base)
                (stage / "change.patch").write_text(proposal["preview"])
                git(repo, "apply", "--cached", "--whitespace=error", "../change.patch")
                require(git(repo, "write-tree").decode().strip() == tree)
                guard()
                commit = (
                    git(
                        repo,
                        "-c",
                        "user.name=Ozagia local worker",
                        "-c",
                        "user.email=ozagia@localhost.invalid",
                        "commit-tree",
                        tree,
                        "-p",
                        base,
                        "-m",
                        "Exercise storage retry semantics (private candidate)",
                    )
                    .decode()
                    .strip()
                )
                guard()
                git(repo, "update-ref", "--no-deref", "HEAD", commit)
                require(inspect(repo) == commit)
                return commit

            saved = dict(assessment=assessment)
            if builtin:

                def blocked():
                    guard()
                    return any(os.path.lexists(stage / n) for n in ("STOP", "PAUSE"))

                writer = local_sdk_workers.leased(stage, "writer", blocked, install, epoch=epoch)
                saved.update(
                    commit=writer.pop("value"), writer_pid=os.getpid(), writer_lease=writer
                )
                check_roles(stage, saved)
            else:
                saved["commit"] = install()
            (stage / "verification.json").write_text(json.dumps(saved))
            guard()
            stage.rename(folder)
    repo = folder / "repo"
    require(repo.resolve() == repo and (repo / ".git").resolve() == repo / ".git")
    commit = inspect(repo)
    saved = json.loads((folder / "verification.json").read_bytes())
    if builtin:
        check_roles(folder, saved)
    require(saved["commit"] == commit)
    assessment = saved["assessment"]
    validate(assessment)
    require(case.checksum((folder / "change.patch").read_bytes()) == expected["patch"])
    guard()
    result = rehearse(repo, check_owner=lambda _: guard())
    guard()
    require(
        result["status"] == "passed"
        and result["revision"] == commit
        and result["readback"]["integrated_tree"] == tree
        and inspect(repo) == commit
    )
    return dict(
        candidate=commit,
        writer_lease=saved.get("writer_lease"),
        base=base,
        tree=tree,
        reused=reused,
        assessment=assessment,
        local=result,
        approval=None,
        dispatch_authorized=False,
        live_handover=False,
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
                        proposed = (
                            proposed.get('cursor_check') or proposed.get('collection_check') or proposed.get('reuse_check') or proposed.get('scope_check') or proposed.get('denied_change_check') or proposed.get('denied_retry_check') or proposed.get('denied_check') or proposed.get('conflict_check') or proposed.get('rejected_check') or proposed.get('lookup_check') or proposed.get('stale_check') or proposed.get('quota_check') or proposed.get("head_check")
                            or proposed.get("revocation_check")
                            or proposed.get("effect_check")
                            or proposed.get("item_check")
                            or proposed.get("revision_check")
                            or proposed["followup"]
                        )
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
