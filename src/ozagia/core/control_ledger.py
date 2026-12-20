"""Fence offline coverage callbacks independently of the replaceable review report."""

from hashlib import sha256
import json
import os
import re

from ozagia.core.round_loop import save
from ozagia.core.renewal_review import _read, _unique


def require(ok):
    if not ok:
        raise ValueError("unreconciled coverage history")


class Controls:
    def __init__(self, state, snapshot, revision, *, allow_prepared=False):
        require(re.fullmatch("[a-f0-9]{64}", snapshot))
        self.state = state
        self.snapshot = snapshot
        self.revision = revision
        self.path = state / ("control-history-" + snapshot + ".json")
        self.marker = self.path.with_suffix(".initialized")
        self.shared = "shared-" + snapshot + "/"
        self.entries = {}
        self.prepared = None
        require(
            not self.path.is_symlink()
            and not self.marker.is_symlink()
            and self.path.exists() == self.marker.exists()
        )
        if self.path.exists():
            data = json.loads(_read(state, self.path.name), object_pairs_hook=_unique)
            require(
                _read(state, self.marker.name) == snapshot.encode()
                and data["snapshot"] == snapshot
                and data["revision"] == revision
                and data["approval"] is None
                and data["dispatch_authorized"] is False
            )
            self.entries = data["entries"]
            if "prepared" in data:
                require(allow_prepared)
                self.prepared = data["prepared"]
                name = self.prepared["name"]
                require(name in self.entries and self.entries[name] is None)
                self._check_prepared()
            for name, checksum in self.entries.items():
                if self.prepared and name == self.prepared["name"]:
                    continue
                require(checksum is not None and self.check(name)[0] == checksum)
        previous = state / "review.json"
        if previous.exists():
            doc = json.loads(_read(state, previous.name), object_pairs_hook=_unique)
            if doc["snapshot"] == snapshot:
                for name, outcome in doc["coverage"].items():
                    if outcome != "pending":
                        self.enroll(name, outcome)
                for key, item in doc["shared"].items():
                    if item["outcome"] != "pending":
                        self.enroll(self.shared + "storage-suite.json", "suite_passed")
                        self.enroll(self.shared + key + ".json", item["outcome"])
                if (
                    doc["shared"]
                    and (state / self.shared / "storage-suite.json").exists()
                    and not (
                        self.prepared
                        and self.prepared["name"] == self.shared + "storage-suite.json"
                    )
                ):
                    self.enroll(self.shared + "storage-suite.json", "suite_passed")

    def check(self, name):
        raw = _read(self.state, name)
        return sha256(raw).hexdigest(), self.validate(
            name, json.loads(raw, object_pairs_hook=_unique)
        )

    def validate(self, name, row):
        owner = name == self.shared + "storage-suite.json"
        shared = name.startswith(self.shared)
        require(
            owner
            or re.fullmatch((self.shared if shared else "probe-") + r"[a-f0-9]{64}\.json", name)
        )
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
        return outcome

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
                **({"prepared": self.prepared} if self.prepared else {}),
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
            self.prepared is None
            and name not in self.entries
            and not path.exists()
            and not path.is_symlink()
            and not path.parent.is_symlink()
        )
        self.entries[name] = None
        self.persist()

    def _check_prepared(self):
        item = self.prepared
        require(set(item) == {"name", "result", "product", "running"})
        name, row = item["name"], item["result"]
        self.validate(name, row)
        if name == self.shared + "storage-suite.json":
            running = {"status": "interrupted"}
        elif name.startswith(self.shared):
            running = dict(outcome="interrupted", probe=row["probe"])
        else:
            running = dict(
                probe=row["probe"],
                outcome="interrupted: inspect before retry",
                task=row["task"],
                revision=self.revision,
                snapshot=self.snapshot,
            )
        raw = _read(self.state, name)
        product = json.dumps(row, indent=2, allow_nan=False).encode()
        require(
            item["product"] == sha256(product).hexdigest()
            and item["running"]
            == sha256(json.dumps(running, indent=2, allow_nan=False).encode()).hexdigest()
            and (raw == product or sha256(raw).hexdigest() == item["running"])
        )
        return raw == product

    def complete(self, path, row, check_owner):
        name = path.relative_to(self.state).as_posix()
        require(self.prepared is None and self.entries[name] is None)
        self.prepared = dict(
            name=name,
            result=row,
            product=sha256(json.dumps(row, indent=2, allow_nan=False).encode()).hexdigest(),
            running=sha256(_read(self.state, name)).hexdigest(),
        )
        require(not self._check_prepared())
        check_owner()
        self.persist()
        self.publish(check_owner)

    def publish(self, check_owner):
        if self.prepared is None:
            return
        check_owner()
        item = self.prepared
        name = item["name"]
        require(
            _read(self.state, self.path.name)
            == json.dumps(
                dict(
                    snapshot=self.snapshot,
                    revision=self.revision,
                    entries=self.entries,
                    prepared=item,
                    approval=None,
                    dispatch_authorized=False,
                ),
                indent=2,
                allow_nan=False,
            ).encode()
        )
        if not self._check_prepared():
            save(self.state / name, item["result"])
        require(self._check_prepared())
        fd = os.open((self.state / name).parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        check_owner()
        self.entries[name] = item["product"]
        self.prepared = None
        self.persist()
