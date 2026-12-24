import io
import json

import pytest

from ozagia.integrations.ozma.pack import Package
from ozagia.native_changes import Browser, demo_view
from ozagia.native_changes_lab import disposable


def test_pinned_pages_and_diffs(tmp_path):
    with Package.create(tmp_path / "browser") as pack:
        with pack.workspace(expected=pack.head, evidence={"author": "bea"}) as batch:
            batch.put("a", b"unchanged")
            batch.put("b", b"old\n")
            batch.put("c", b"remove")
        old = Browser.pin(pack)
        with pack.workspace(expected=old.head) as batch:
            batch.put("a", b"unchanged", metadata={"path": "moved"})
            batch.put("b", b"new\n")
            batch.retire("c")
            batch.put("b", b"\x00", rep="raw")
            batch.put("d", b"{}")
            batch.put("e", b"x" * 9000)
            batch.link("f", pack, "b", at=old.head)
        now = Browser.pin(pack)
        assert old.generations() == now.generations(offset=1)
        assert old.history("b")[0]["author"] == "bea"
        assert old.tree(2, 1)[0]["key"] == "c"
        assert old.view("b")["text"] == "old\n"
        rows = list(now.compare(old.head))
        assert rows[0]["metadata_changed"] and not rows[0]["payload_changed"]
        assert rows[1]["payload_changed"] and not rows[1]["metadata_changed"]
        assert "+new\n" in rows[1]["unified"]
        assert rows[2]["after"]["state"] == "binary" and "unified" not in rows[2]
        assert rows[3]["change"] == "removed"
        assert rows[4]["after"]["structured"] == "{}"
        assert rows[5]["after"]["truncated"] and "unified" not in rows[5]
        assert rows[6]["after"]["state"] == "unresolved dependency"
        assert list(now.compare(old.head, 2, 2)) == rows[2:4]
        with pytest.raises(ValueError):
            now.tree(limit=101)
        with pytest.raises(ValueError):
            Browser.pin(pack, "missing")


README = "file:README.md"
FRUIT = "file:fruit.json"


def propose(lab, replaces=None):
    return lab.propose(
        {README: b"Apple\n" if replaces else b"Apple?", FRUIT: b'["apple"]'},
        title="Add apple",
        issue="task:7",
        session="session:3",
        replaces=replaces,
    )


def test_two_reviewers():
    with disposable() as lab:
        first = propose(lab)
        source = lab.source.read_bytes()
        lab.comment("bea", first, README, 0, 5, "Looks good")
        lab.comment("cy", first, FRUIT, 2, 7, "Document this")
        assert lab.resolve("cy", first, FRUIT, 1, True)["resolved"]
        assert not lab.resolve("cy", first, FRUIT, 1, False)["resolved"]
        lab.check(first, passed=True)
        vote = lab.review("bea", first, approve=True)
        with pytest.raises(ValueError, match="stale"):
            lab.review("cy", first, approve=True)
        rejected = lab.review("cy", vote, approve=False)
        with pytest.raises(ValueError):
            propose(lab, vote)
        second = propose(lab, rejected)
        assert [t["outdated"] for t in lab.threads("cy")] == [True, True]
        assert lab.inbox("ada")[-1]["votes"] == []
        with pytest.raises(ValueError, match="current check"):
            lab.review("bea", second, approve=True)
        with pytest.raises(ValueError, match="stale"):
            lab.check(first, passed=True)
        lab.check(second, passed=True)
        with pytest.raises(PermissionError):
            lab.review("ada", second, approve=True)
        vote = lab.review("bea", second, approve=True)
        lab.reviewers.remove("bea")
        with pytest.raises(PermissionError):
            lab.review("cy", vote, approve=True)
        lab.reviewers.add("bea")
        lab.review("cy", vote, approve=True)
        assert [i["status"] for i in lab.inbox("ada")] == ["rejected", "accepted"]
        with Package.open(lab.candidate) as pack:
            target = lab._delta.read("ada", "target")["value"]
            assert target["generation"] == pack.head
            assert target["base"] == lab.base and len(target["revisions"]) == 2
        assert lab.source.read_bytes() == source
        for read in (lab.inbox, lab.threads):
            with pytest.raises(PermissionError):
                read("viewer")
    assert not lab.source.exists()


@pytest.mark.parametrize("changed", ["source", "candidate"])
def test_conflict_refuses_final_vote(changed):
    with disposable() as lab:
        point = propose(lab)
        lab.check(point, passed=True)
        vote = lab.review("bea", point, approve=True)
        with Package.open(getattr(lab, changed), writable=True) as pack:
            with pack.workspace(expected=pack.head) as batch:
                batch.put(README, b"competing edit")
        before = [p.read_bytes() for p in (lab.source, lab.candidate)]
        with pytest.raises(ValueError, match="divergence|unexpected head"):
            lab.review("cy", vote, approve=True)
        assert lab.inbox("cy")[0]["point"] == vote
        assert before == [p.read_bytes() for p in (lab.source, lab.candidate)]


def test_demo():
    result = demo_view()
    assert all(set(row) == {"id", "label", "detail"} for row in result["rows"])
    assert "1/2 approvals" in result["rows"][-1]["detail"]


def test_release_manifest_and_provenance(tmp_path):
    from ozagia.integrations.ozma._delta.ozmaos_pack import release, release_id

    target = "x86_64-linux"
    key = "bin:fruit:" + target
    header = b"\x7fELF\x02\x01" + bytes(12) + b">\0"
    provenance = json.dumps(dict(source="a" * 64, recipe_sha256="b" * 64)).encode()
    manifest = release(
        "application",
        "orchard",
        "1.0.0",
        target,
        {key: io.BytesIO(header), "build:source": io.BytesIO(provenance)},
    )
    with Package.create(tmp_path / "artifact") as pack:
        with pack.workspace(expected=pack.head) as batch:
            batch.put(
                key,
                header,
                kind="org.ozma.executable/1",
                metadata=dict(name="fruit", target=target),
            )
            batch.put("build:source", provenance, kind="org.ozma.build/1")
            batch.put("release.json", manifest, kind="org.ozma.os.release/1")
        pinned = Browser.pin(pack)
        with pack.workspace(expected=pack.head) as batch:
            batch.put(
                key,
                header + b"changed",
                kind="org.ozma.executable/1",
                metadata=dict(name="fruit", target=target),
            )
        assert pinned.release(target)["release"] == release_id(manifest)
        with pytest.raises(ValueError, match="release mismatch"):
            Browser.pin(pack).release(target)
