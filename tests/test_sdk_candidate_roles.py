import time
import sqlite3
from contextlib import closing

import pytest
from ozagia.integrations.ozma import local_sdk_workers as workers, sdk_integration as integration


@pytest.mark.parametrize(
    "fault",
    ["none", "same_pid", "swapped", "changed", "missing", "active", "extra", "role", "link", "wal"],
)
def test_candidate_lease_history(tmp_path, fault):
    epoch = time.time_ns() // 1000000

    def take(role):
        proof = workers.leased(tmp_path, role, lambda: False, lambda: role, epoch=epoch)
        assert proof.pop("value") == role
        return proof

    review = take("review")
    writer = take("writer")
    saved = dict(writer_pid=1, writer_lease=writer, assessment=dict(pid=2, review_lease=review))
    path = tmp_path / "mock-leases.sqlite"
    if fault == "same_pid":
        saved["writer_pid"] = 2
    if fault == "swapped":
        saved["writer_lease"] = review
    if fault == "changed":
        review["receipt"] = "0" * 64
    if fault == "role":
        writer["agent"] = "mock.review"
    if fault == "missing":
        path.unlink()
    if fault == "wal":
        tmp_path.joinpath("mock-leases.sqlite-wal").touch()
    if fault == "active":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE role_current SET lease='invalid'")
    if fault == "extra":
        take("writer")
    if fault == "link":
        path.symlink_to(path.rename(tmp_path / "elsewhere"))
    if fault == "none":
        integration.check_roles(tmp_path, saved)
    else:
        with pytest.raises(PermissionError):
            integration.check_roles(tmp_path, saved)
