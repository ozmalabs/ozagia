"""Import one verified worker commit into a private coordinator review ref."""

import os
import subprocess
from pathlib import Path

from ozagia.core.media_delivery import git
from .local_authority import require
from . import sdk_review_packet


def reconcile(checkout, destination, event, *, successor=None, checkpoint=None):
    """Compare an integrated private candidate with the actual coordinator ref."""
    from .sdk_events import owner, git_inputs

    tracking = event.get("tracking_comparison") or {}
    readback = (event.get("proposal") or {}).get("readback") or {}
    if successor is not None:
        readback = tracking.get("integration") or {}
    candidate = readback.get("private_candidate")
    if not candidate:
        return event
    try:
        base = readback["base"]
        revision = readback["revision"]
        tree = readback["tree"] if successor is not None else readback["integrated_tree"]
        commit = candidate["commit"]
        ref = "refs/ozagia/review/" + base
        require(event["status"] == "passed")
        if successor is None:
            require(
                revision == event["revision"]
                and readback["candidate_tree_match"] is True
                and readback["exact_single_file"] is True
            )
        else:
            staged = event["prepared"]["coordinator"]
            require(
                callable(checkpoint)
                and readback["status"] == "matched"
                and event["revision"] == base
                and staged["status"] == "staged"
                and staged["base"] == base
                and staged["commit"] == commit == event["prepared"]["candidate"]
                and staged["tree"] == tree
                and staged["ref"] == ref
            )
        with owner(destination) as root:
            identity = root.stat()

            def check():
                if successor is not None:
                    checkpoint()
                now = root.stat(follow_symlinks=False)
                require(
                    os.path.samestat(identity, now)
                    and now.st_uid == os.geteuid()
                    and not now.st_mode & 0o077
                )
                require(
                    not any(
                        os.path.lexists(d / n)
                        for d in (root, root / ".ozagia", root.parent)
                        for n in ("STOP", "PAUSE")
                    )
                )
                require(
                    not any(
                        os.path.lexists(p)
                        for p in git_inputs(checkout)
                        if p.name in ("STOP", "PAUSE")
                    )
                )
                require(git(checkout, "rev-parse", "HEAD").decode().strip() == event["revision"])
                require(
                    git(root, "for-each-ref", "--format=%(objectname) %(refname)%(symref)", ref)
                    .decode()
                    .splitlines()
                    == [commit + " " + ref]
                )

            check()
            require(
                (root / ".git").is_dir()
                and not (root / ".git").is_symlink()
                and not os.path.lexists(root / ".git/commondir")
                and not os.path.lexists(root / ".git/objects/info/alternates")
                and not git(root, "remote")
            )
            for repo, tip in (
                (root, commit),
                (checkout if successor is None else successor, revision),
            ):
                require(
                    git(repo, "rev-list", "--parents", "-n", "1", tip).decode().split()
                    == [tip, base]
                )
                require(git(repo, "rev-parse", tip + "^{tree}").decode().strip() == tree)
            check()
        ci = (event.get("hosted_ci") if successor is None else tracking.get("hosted")) or {}
        if successor is not None:
            require(
                tracking["verified"] is True
                and ci.get("verified") is True
                and ci["revision"] == revision
                and ci["capture"]
                and ci["tree"] == tree
                and ci["private_commit"] == commit
            )
        result = dict(
            status="matched",
            commit=commit,
            revision=revision,
            tree=tree,
            ref=ref,
            assessment_digest=candidate["assessment_digest"],
            hosted_capture=ci.get("capture")
            if ci.get("verified") is True and ci.get("revision") == revision
            else None,
            approval=None,
            acceptance=None,
            dispatch_authorized=False,
        )
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        result = dict(status="held", error=type(exc).__name__, approval=None)
    return dict(event, coordinator_readback=result)


def transfer(prepared, destination, reviewer, guard):
    from .sdk_events import owner

    source = Path(prepared["review_checkout"]["path"])
    base = prepared["base"]
    commit = prepared["candidate"]
    ref = "refs/ozagia/review/" + base
    identity = Path(destination).stat()

    def check(root):
        guard()
        require(os.path.samestat(identity, root.stat(follow_symlinks=False)))
        require(
            root != source
            and root.stat().st_uid == os.geteuid()
            and not root.stat().st_mode & 0o077
        )
        require(
            (root / ".git").is_dir()
            and not (root / ".git").is_symlink()
            and not os.path.lexists(root / ".git/commondir")
        )
        require(
            not any(
                os.path.lexists(d / n)
                for d in (root, root / ".ozagia", root.parent)
                for n in ("STOP", "PAUSE")
            )
        )
        require(git(root, "rev-parse", "HEAD").decode().strip() == base and not git(root, "remote"))
        require(not git(root, "status", "--porcelain", "--untracked-files=all"))
        require(not os.path.lexists(root / ".git/objects/info/alternates"))
        require(sdk_review_packet.packet(prepared) == prepared["review_packet"])
        report = prepared["advisory"]
        require(report["status"] == "reported" and report["reviewer"] == reviewer.reviewer_id)

        def offline(_):
            raise PermissionError("review unavailable")

        offline.reviewer_id = reviewer.reviewer_id
        offline.available = False
        require(sdk_review_packet.advisory(prepared, offline, guard) == dict(report, reused=True))

    with owner(destination) as root:
        check(root)

        def current():
            return (
                git(root, "for-each-ref", "--format=%(objectname) %(refname)%(symref)", ref)
                .decode()
                .splitlines()
            )

        previous = current()
        expected = [commit + " " + ref]
        require(not previous or previous == expected)
        if not previous:
            env = dict(
                PATH="/usr/bin",
                GIT_CONFIG_GLOBAL="/dev/null",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_ALLOW_PROTOCOL="",
                GIT_NO_REPLACE_OBJECTS="1",
            )

            def run(repo, args, data):
                return subprocess.check_output(
                    ["git", "-c", "core.hooksPath=/dev/null", *args],
                    cwd=repo,
                    input=data,
                    env=env,
                    timeout=30,
                )

            pack = run(
                source,
                ["pack-objects", "--stdout", "--revs", "--threads=1"],
                f"{commit}\n^{base}\n".encode(),
            )
            require(len(pack) <= 1048576)
            check(root)
            run(root, ["unpack-objects", "-q", "--strict"], pack)
        require(
            git(root, "rev-list", "--parents", "-n", "1", commit).decode().split() == [commit, base]
        )
        require(git(root, "rev-parse", commit + "^{tree}").decode().strip() == prepared["tree"])
        if not previous:
            check(root)
            git(root, "update-ref", "--no-deref", ref, commit, "0" * 40)
        check(root)
        require(current() == expected)
        return dict(
            status="staged",
            ref=ref,
            commit=commit,
            base=base,
            tree=prepared["tree"],
            reused=bool(previous),
            approval=None,
            published=False,
            dispatch_authorized=False,
        )
