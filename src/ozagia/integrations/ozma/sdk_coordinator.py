"""Import one verified worker commit into a private coordinator review ref."""

import os
import subprocess
from pathlib import Path

from ozagia.core.media_delivery import git
from .local_authority import require
from . import sdk_review_packet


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
