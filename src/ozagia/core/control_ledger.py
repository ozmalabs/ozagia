"""Fence offline coverage callbacks independently of the replaceable review report."""

from hashlib import sha256
import json
import os
import re

from ozagia.core.round_loop import save


def require(ok):
    if not ok:
        raise ValueError("unreconciled coverage history")


class Controls:
    def __init__(self, state, snapshot, revision):
        require(re.fullmatch("[a-f0-9]{64}", snapshot))
        self.state = state
        self.snapshot = snapshot
        self.revision = revision
        self.path = state / ("control-history-" + snapshot + ".json")
        self.marker = self.path.with_suffix(".initialized")
        self.shared = "shared-" + snapshot + "/"
        self.entries = {}
        require(
            not self.path.is_symlink()
            and not self.marker.is_symlink()
            and self.path.exists() == self.marker.exists()
        )
        if self.path.exists():
            data = json.loads(self.path.read_bytes())
            require(
                self.marker.read_text() == snapshot
                and data["snapshot"] == snapshot
                and data["revision"] == revision
                and data["approval"] is None
                and data["dispatch_authorized"] is False
            )
            self.entries = data["entries"]
            for name, checksum in self.entries.items():
                require(checksum is not None and self.check(name)[0] == checksum)
        previous = state / "review.json"
        if previous.exists():
            doc = json.loads(previous.read_bytes())
            if doc["snapshot"] == snapshot:
                for name, outcome in doc["coverage"].items():
                    if outcome != "pending":
                        self.enroll(name, outcome)
                for key, item in doc["shared"].items():
                    if item["outcome"] != "pending":
                        self.enroll(self.shared + "storage-suite.json", "suite_passed")
                        self.enroll(self.shared + key + ".json", item["outcome"])
                if doc["shared"] and (state / self.shared / "storage-suite.json").exists():
                    self.enroll(self.shared + "storage-suite.json", "suite_passed")

    def check(self, name):
        owner = name == self.shared + "storage-suite.json"
        shared = name.startswith(self.shared)
        require(
            owner
            or re.fullmatch((self.shared if shared else "probe-") + r"[a-f0-9]{64}\.json", name)
        )
        path = self.state / name
        require(path.is_file() and not path.is_symlink() and not path.parent.is_symlink())
        raw = path.read_bytes()
        row = json.loads(raw)
        require(
            row["revision"] == self.revision
            and row["snapshot"] == self.snapshot
            and row.get("approval") is None
            and row.get("dispatch_authorized", False) is False
        )
        if owner:
            result = row["result"]
            require(
                row["task"] == "ozma-sdk:storage:baseline"
                and row["status"] == "suite_passed"
                and row["executed"] is True
                and row["dispatch_authorized"] is False
                and len(set(result["tests"])) == len(result["tests"]) == result["count"] == 5
                and not any(result[k] for k in ("errors", "failed_tests", "failures", "excluded"))
            )
            outcome = row["status"]
        else:
            probe = row["probe"]
            outcome = row["outcome"]
            require(outcome in ("detected", "survived", "error_review"))

            def key(value):
                return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

            if shared:
                require(name == self.shared + key(probe) + ".json")
            else:
                scope = {k: row[k] for k in ("task", "revision", "snapshot", "probe")}
                require(name in ("probe-" + key(probe) + ".json", "probe-" + key(scope) + ".json"))
        return sha256(raw).hexdigest(), outcome

    def enroll(self, name, outcome):
        checksum, actual = self.check(name)
        require(actual == outcome)
        if self.path.exists():
            require(self.entries.get(name) == checksum)
        self.entries[name] = checksum

    def persist(self):
        save(
            self.path,
            dict(
                snapshot=self.snapshot,
                revision=self.revision,
                entries=self.entries,
                approval=None,
                dispatch_authorized=False,
            ),
        )
        if not self.marker.exists():
            with self.marker.open("x") as f:
                f.write(self.snapshot)
                f.flush()
                os.fsync(f.fileno())
        fd = os.open(self.state, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def initialize(self):
        if not self.path.exists():
            self.persist()

    def known(self, path):
        name = path.relative_to(self.state).as_posix()
        require(not path.is_symlink() and not path.parent.is_symlink())
        if not path.exists():
            require(name not in self.entries)
            return False
        require(name in self.entries and self.entries[name] == self.check(name)[0])
        return True

    def reserve(self, path):
        name = path.relative_to(self.state).as_posix()
        require(
            name not in self.entries
            and not path.exists()
            and not path.is_symlink()
            and not path.parent.is_symlink()
        )
        self.entries[name] = None
        self.persist()

    def finish(self, path):
        name = path.relative_to(self.state).as_posix()
        require(self.entries[name] is None)
        self.entries[name] = self.check(name)[0]
        self.persist()
