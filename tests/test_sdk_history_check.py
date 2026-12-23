import json
import pytest
from ozagia.integrations.ozma import sdk_history_check as history


@pytest.mark.parametrize(
    "fault", ["ok", "tree", "extra", "pin", "branch", "gap", "repeat", "drift", "pause", "partial"]
)
def test_history(tmp_path, monkeypatch, fault):
    rows = []
    manifest = tmp_path / "history.json"
    for n in (1, 2):
        rev = str(n) * 40
        plan = dict(runs=dict(history.ci.ROLE_RUNS))
        if fault == "partial":
            plan["runs"].pop("Controller HTTP snapshot")
        (tmp_path / f"sdk-{rev[:8]}-review.json").write_text(json.dumps(plan))
        (tmp_path / f"sdk-{rev[:8]}-ci.json").write_text(json.dumps([n]))
        rows.append(
            dict(
                number=n,
                mergeCommit=dict(oid=rev),
                baseRefOid=str(n - 1) * 40,
                headRefOid="e" * 40,
                headTree="d" * 40,
                state="MERGED",
                baseRefName="main",
                review_pin=history.digest(plan),
            )
        )
    if fault == "branch":
        rows[0]["baseRefName"] = "other"
    if fault == "gap":
        rows[1]["baseRefOid"] = "3" * 40
    if fault == "pause":
        (tmp_path / "STOP").touch()
    data = dict(schema="org.ozagia.sdk-storage-history/1", rows=rows)
    manifest.write_text(json.dumps(data))

    def git(root, command, *args):
        if command == "show":
            return (
                rows[int(args[-1][0]) - 1]["baseRefOid"]
                + " "
                + ("c" if fault == "tree" else "d") * 40
            ).encode()
        if command == "diff":
            return history.TARGET.encode() + b"\0" + (b"other\0" if fault == "extra" else b"")
        assert command == "ls-tree"
        return b"100644 blob abc"

    def inspect(capture, **kwargs):
        if fault == "drift":
            manifest.write_text("{}")
        return dict(verified=True, runs=[1] if fault == "repeat" else capture, jobs=7, steps=69)

    monkeypatch.setattr(history, "git", git)
    monkeypatch.setattr(history.ci, "inspect", inspect)

    def compare():
        return history.compare(
            tmp_path, manifest, "wrong" if fault == "pin" else history.digest(data)
        )

    if fault == "ok":
        result = compare()
        assert result["steps"] == 138 and result["approval"] is None and not result["live_handover"]
    else:
        with pytest.raises(PermissionError):
            compare()
