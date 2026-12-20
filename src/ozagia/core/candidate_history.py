"""Single-host start and completion fences for the original candidate queue."""

from hashlib import sha256
import json
import os
import re


def identity(snapshot, task, version):
    return sha256(json.dumps([snapshot, task, version]).encode()).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("unreconciled candidate history")


def _bytes(row):
    return json.dumps(row, indent=2, allow_nan=False).encode()


def _running(snapshot, task):
    return dict(snapshot=snapshot, task=task, status="running", dispatch_authorized=False)


def _validate(row, snapshot, item):
    status = row["status"]
    require(
        row["snapshot"] == snapshot
        and row["task"] == item["task"]
        and row["dispatch_authorized"] is False
        and row.get("approval") is None
        and status
        in (
            "running",
            "blocked",
            "interrupted: review before retry",
            "review_required",
            "suite_passed",
            "suite_reused",
        )
    )
    if status in ("review_required", "suite_passed", "suite_reused") or "evidence" in row:
        ev = row["evidence"]
        require(
            ev["task"] == item["task"]
            and ev["snapshot"] == snapshot
            and ev["status"] == status
            and ev["approval"] is None
            and ev["dispatch_authorized"] is False
            and (item["revision"] is None or ev["revision"] == item["revision"])
        )
        if status in ("suite_passed", "suite_reused"):
            result = ev["result"]
            require(
                ev["inputs"]
                and ev["executed"] is (status == "suite_passed")
                and type(result["count"]) is int
                and result["count"] > 0
                and result["errors"] == []
                and type(result["failures"]) is int
                and result["failures"] == 0
                and not result.get("failed_tests")
            )
            if status == "suite_reused":
                require(ev["source_snapshot"] and ev["source_sha256"])


class CandidateHistory:
    def __init__(self, state, snapshot, save):
        self.state = state
        self.snapshot = snapshot
        self.save = save
        self.path = state / ("candidate-starts-" + sha256(snapshot.encode()).hexdigest() + ".json")
        self.marker = self.path.with_suffix(".initialized")
        require(not self.path.is_symlink() and not self.marker.is_symlink())
        if self.marker.exists():
            require(self.path.is_file() and self.marker.read_text() == snapshot)
        self.rows = {}
        self.legacy = {}
        if self.path.exists():
            require(self.marker.exists())
            from ozagia.core.renewal_review import _read, _unique

            data = json.loads(_read(state, self.path.name), object_pairs_hook=_unique)
            require(
                data["snapshot"] == snapshot
                and data["dispatch_authorized"] is False
                and data["approval"] is None
            )
            self.rows = data["jobs"]
            self.legacy = data["legacy"]
            for key, checksum in self.legacy.items():
                require(re.fullmatch("[a-f0-9]{64}", key))
                path = state / (key + ".json")
                require(
                    not path.is_symlink()
                    and path.is_file()
                    and sha256(path.read_bytes()).hexdigest() == checksum
                )
            for key, item in self.rows.items():
                require(key == identity(snapshot, item["task"], item["version"]))
                self.check(key, item)
        latest = state / "latest.json"
        if latest.exists():
            previous = json.loads(latest.read_bytes())
            if previous.get("snapshot") == snapshot:
                for task, packet in previous["candidates"].items():
                    name = packet.get("record")
                    if name and packet.get("disposition") != "pending":
                        require(re.fullmatch(r"[0-9a-f]{64}\.json", name))
                        if name[:-5] not in self.rows:
                            if name[:-5] in self.legacy:
                                continue
                            require(
                                not self.path.exists()
                                and (state / name).is_file()
                                and not (state / name).is_symlink()
                            )
                            raw = (state / name).read_bytes()
                            old = json.loads(raw)
                            require(
                                old["task"] == task
                                and old["snapshot"] == snapshot
                                and old["dispatch_authorized"] is False
                            )
                            self.legacy[name[:-5]] = sha256(raw).hexdigest()
                        else:
                            require(self.rows[name[:-5]]["task"] == task)

    def persist(self):
        require(self.save is not None)
        self.save(
            self.path,
            dict(
                snapshot=self.snapshot,
                jobs=self.rows,
                legacy=self.legacy,
                approval=None,
                dispatch_authorized=False,
            ),
        )
        if not self.marker.exists():
            with self.marker.open("x") as out:
                out.write(self.snapshot)
                out.flush()
                os.fsync(out.fileno())
        fd = os.open(self.state, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def check(self, key, item):
        from ozagia.core.renewal_review import _read, _unique

        path = self.state / (key + ".json")
        require(path.is_file() and not path.is_symlink())
        raw = _read(self.state, path.name)
        row = json.loads(raw, object_pairs_hook=_unique)
        _validate(row, self.snapshot, item)
        if "prepared" in item:
            prepared = item["prepared"]
            _validate(prepared, self.snapshot, item)
            require(
                set(item)
                == {"task", "version", "revision", "prepared", "product", "running_sha256"}
                and prepared["status"] != "running"
                and item["product"] == sha256(_bytes(prepared)).hexdigest()
                and (
                    (
                        row["status"] == "running"
                        and set(row) == set(_running(self.snapshot, item["task"]))
                        and sha256(raw).hexdigest() == item["running_sha256"]
                    )
                    or raw == _bytes(prepared)
                )
            )
        elif item.get("sha256") is not None:
            require(item["sha256"] == sha256(raw).hexdigest() and item["status"] == row["status"])
        elif key in self.rows:
            require(
                set(item) == {"task", "version", "revision"}
                and row["status"] == "running"
                and set(row) == set(_running(self.snapshot, item["task"]))
            )
        return row

    def inspect(self, task, version, revision):
        key = identity(self.snapshot, task, version)
        path = self.state / (key + ".json")
        require(not path.is_symlink())
        item = dict(task=task, version=version, revision=revision)
        previous = self.rows.get(key)
        if previous is None and not path.exists():
            for prior_key, prior in self.rows.items():
                if prior["task"] == task:
                    if "prepared" in prior:
                        self.publish(prior_key)
                    require(
                        prior.get("status") in ("review_required", "suite_passed", "suite_reused")
                    )
            for legacy in self.legacy:
                prior = json.loads((self.state / (legacy + ".json")).read_bytes())
                if prior["task"] == task:
                    require(prior["status"] in ("review_required", "suite_passed", "suite_reused"))
            return None
        if previous is not None:
            require(all(previous[k] == v for k, v in item.items()))
            item = previous
        row = self.check(key, item)
        if "prepared" in item:
            return self.publish(key)
        if row["status"] == "running":
            require(previous is not None)
            return self.complete(
                key, dict(_running(self.snapshot, task), status="interrupted: review before retry")
            )
        if "sha256" not in item:
            require(
                key in self.legacy and self.legacy[key] == sha256(path.read_bytes()).hexdigest()
            )
            self.rows[key] = dict(item, status=row["status"], sha256=self.legacy.pop(key))
            self.persist()
        return row

    def reserve(self, task, version, revision):
        key = identity(self.snapshot, task, version)
        path = self.state / (key + ".json")
        require(key not in self.rows and not path.exists() and not path.is_symlink())
        self.rows[key] = dict(task=task, version=version, revision=revision)
        self.persist()

    def complete(self, key, entry):
        item = self.rows[key]
        require(
            self.save is not None
            and set(item) == {"task", "version", "revision"}
            and self.check(key, item)["status"] == "running"
        )
        _validate(entry, self.snapshot, item)
        require(entry["status"] != "running")
        item.update(
            prepared=entry,
            product=sha256(_bytes(entry)).hexdigest(),
            running_sha256=sha256((self.state / (key + ".json")).read_bytes()).hexdigest(),
        )
        self.persist()
        return self.publish(key)

    def publish(self, key):
        item = self.rows[key]
        require(self.save is not None and "prepared" in item)
        row = self.check(key, item)
        if row["status"] == "running":
            self.save(self.state / (key + ".json"), item["prepared"])
            row = self.check(key, item)
        require(row["status"] != "running")
        item.pop("prepared")
        item.pop("running_sha256")
        item.update(status=row["status"], sha256=item.pop("product"))
        self.persist()
        return row


def candidate_attention(state, snapshot):
    latest = state / "latest.json"
    if not latest.exists():
        return {}
    report = json.loads(latest.read_bytes())
    if report["snapshot"] != snapshot:
        return {}
    history = CandidateHistory(state, snapshot, None)
    held = {}
    for task, packet in report["candidates"].items():
        if "record" not in packet or packet["disposition"] == "pending":
            continue
        key = packet["record"][:-5]
        item = history.rows.get(key)
        require(
            item
            and item["task"] == task
            and item["revision"] == packet.get("revision")
            and "sha256" in item
        )
        if item["status"] in ("blocked", "interrupted: review before retry"):
            held["candidate:" + task] = item["status"]
    return held
