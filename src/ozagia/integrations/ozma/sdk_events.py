"""Local wake hints select bounded work from the actual SDK checkout."""

import fcntl
import json
import os
from pathlib import Path

from ozagia.config import state_path
from ozagia.core.work_generation import Worklist, digest
from . import local_sdk_workers as workers, sdk_reverse_case as case
from .local_authority import require


def wake(root):
    root = Path(root).resolve(strict=True)
    folder = state_path(root, "sdk-events", digest(str(root)))

    def current():
        require(
            not any(
                os.path.lexists(d / name)
                for d in (root, root / ".ozagia", folder.parent.parent, folder)
                for name in ("STOP", "PAUSE")
            )
        )
        return (
            workers.retention.migration_delivery.original(root, "rev-parse", "--verify", "HEAD")
            .decode()
            .strip()
        )

    revision = current()
    files = workers.retention.compare(root, revision)["files"]
    task = "verify" if files[case.PATH] == workers.retention.REVERSE_TEST else "preview"
    require(folder.resolve() == folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(folder.stat().st_uid == os.geteuid() and folder.stat().st_mode & 0o077 == 0)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(current() == revision)
        snapshot = digest([str(root), revision, files])
        journal = folder / "stream-events.jsonl"
        if not journal.exists():
            journal.touch(exist_ok=False)

        def allocate(tasks, done):
            require(len(tasks) <= 1 and current() == revision)
            row = dict(
                snapshot=snapshot,
                selected=[t["id"] for t in tasks],
                dispatch_authorized=False,
                next_ms=None,
                deferred={},
            )
            if tasks:
                with journal.open("a") as f:
                    print(json.dumps(row), file=f)
                    f.flush()
                    os.fsync(f.fileno())
            return row

        def run():
            require(current() == revision)
            result = workers.solo(root, preview=task == "preview")
            require(
                result["revision"] == revision == current()
                and result["status"] == "passed"
                and result["files"] == files
            )
            return result

        work = Worklist(folder, snapshot, allocate, require_journal=True)
        key = work.add(
            "ozma-sdk",
            "local-sdk-" + task,
            [
                digest(Path(p).read_bytes().hex())
                for p in (__file__, workers.__file__, case.__file__, workers.retention.__file__)
            ],
            run,
            heavy=True,
        )
        executed = work.execute()
        if key not in work.results:
            return dict(
                status="held",
                task=task,
                record=key,
                revision=revision,
                reason=work.records[key]["status"],
                dispatch_authorized=False,
            )
        result = work.results[key]
        require(
            current() == revision == result["revision"]
            and result["files"] == files
            and result["status"] == "passed"
            and result["independent_review"] is False
            and result["dispatch_authorized"] is False
            and result["acceptance"] is None
        )
        return dict(result, record=key, task=task, reused=not executed)
    finally:
        os.close(fd)


def listen(root, stream):
    while line := stream.readline(65):
        if line != "wake\n":
            raise ValueError("expected one wake per line")
        result = wake(root)
        print(json.dumps(result, sort_keys=True), flush=True)
        if result["status"] != "passed":
            return 2
    return 0
