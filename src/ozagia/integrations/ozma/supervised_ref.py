"""Reconcile one supervised merge on a coordinator's tracking-ref update."""

import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import select
import subprocess

from ozagia.core.media_delivery import git
from .supervised_ci import digest, hosted, load, parse, require

REF = "refs/remotes/origin/dev/supervised-execution"


def observe(root, path, pin, merged, lock, controls):
    root, path = Path(root).absolute(), Path(path).absolute()
    repo = root / ".git"
    require(
        root.resolve(strict=True) == root and repo.resolve(strict=True) == repo and repo.is_dir()
    )
    plan = parse(load(path) or b"")
    require(digest(plan) == pin and plan["base_branch"] == "dev/supervised-execution")
    require(
        git(root, "config", "--local", "--get", "remote.origin.url").strip()
        == b"https://github.com/ozmalabs/ozagia.git"
    )
    parent = (repo / REF).parent
    require(parent.resolve(strict=True) == parent and parent.is_dir())
    controls = Path(controls).absolute()
    require(controls.resolve(strict=True) == controls and controls.is_dir())
    dirs = {root, repo, parent, path.parent, Path.cwd(), controls}
    config = (repo / "config").stat()
    lock_info = Path(lock).stat()
    states = {root / ".ozagia", Path.cwd() / ".ozagia"}
    dirs.update(directory for directory in states if directory.is_dir())
    identities = {d: d.stat() for d in dirs}

    def guard():
        require(os.path.samestat(config, (repo / "config").stat()))
        require(os.path.samestat(lock_info, Path(lock).stat()))
        require(all(d.is_dir() == (d in dirs) for d in states))
        require(all(os.path.samestat(d.stat(), info) for d, info in identities.items()))
        require(
            not any(
                os.path.lexists(d / n)
                for d in (*dirs, root / ".ozagia", Path.cwd() / ".ozagia")
                for n in ("STOP", "PAUSE")
            )
        )
        require(digest(parse(load(path) or b"")) == pin)

    def tip():
        guard()
        return git(root, "rev-parse", "--verify", REF).decode().strip()

    with ExitStack() as scope:
        owner = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
        scope.callback(os.close, owner)
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guard()
        cmd = [
            "setpriv",
            "--pdeathsig",
            "TERM",
            "--",
            "inotifywait",
            "-m",
            "-e",
            "close_write,moved_to,moved_from,delete,create,move_self,delete_self",
            "--format",
            "%e",
            "--",
            *sorted(dirs),
        ]
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"PATH": "/usr/bin", "LC_ALL": "C"},
            bufsize=0,
        ) as proc:
            try:
                for _ in range(2):
                    require(select.select([proc.stderr], [], [], 10)[0])
                    line = proc.stderr.readline()
                require(line.strip() == b"Watches established.")
                while (revision := tip()) == plan["base_revision"]:
                    event = proc.stdout.readline()
                    require(event and b"SELF" not in event)
            finally:
                proc.terminate()
        with Path(lock).open("rb") as heavy:
            fcntl.flock(heavy, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(lock_info, os.fstat(heavy.fileno())))

            def checkpoint():
                require(tip() == revision)

            checkpoint()
            require(
                git(root, "config", "--local", "--get", "remote.origin.url").strip()
                == b"https://github.com/ozmalabs/ozagia.git"
            )
            parents = git(root, "show", "-s", "--format=%P", revision).decode().split()
            require(parents == [plan["base_revision"], plan["revision"]])
            tree = git(root, "rev-parse", revision + "^{tree}").decode().strip()
            require(git(root, "rev-parse", plan["revision"] + "^{tree}").decode().strip() == tree)
            result = hosted(path, pin, merged=merged, checkpoint=checkpoint)
            checkpoint()
            require(result["merge"] == revision and result["tree"] == tree)
            return dict(result, tracking_ref=REF)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "plan", "pin", "run", "jobs", "capture", "lock", "controls"):
        parser.add_argument(name)
    args = parser.parse_args()
    print(
        json.dumps(
            observe(
                args.root,
                args.plan,
                args.pin,
                (args.run, args.jobs, args.capture),
                args.lock,
                args.controls,
            )
        )
    )
