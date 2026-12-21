import json
import pytest
from ozagia.integrations.ozma.pack import Package, create, replace, main


def test_export_and_review(tmp_path, capsys):
    root = tmp_path / "src"
    root.mkdir()
    path = tmp_path / "test.ozma"
    file = root / "demo.json"

    def write(name):
        file.write_text(json.dumps({"id": "demo", "nodes": [{"local_id": 1, "type": name}]}))

    write("Concept")
    create(path, root, [], [file.name], [], False, False)
    key = "file:demo.json"
    assert main(["page", str(path), "--key", key]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["item"]["type"] == "Concept"
    write("Claim")
    preview = replace(path, root, key, file.name)
    assert not preview["applied"]
    with Package.open(path) as package:
        assert package.verify()["head"] == preview["base"]
    write("Evidence")
    with pytest.raises(ValueError, match="stale"):
        replace(path, root, key, file.name, review=preview["review"])
    write("Claim")
    result = replace(path, root, key, file.name, review=preview["review"])
    with Package.open(path) as package:
        assert package.verify(expected=result["head"])["generations"] == 3
        assert package.resolve(key).page("nodes")["items"][0]["item"]["type"] == "Claim"
        assert package.files()["demo.json"].read(0, 1000) == file.read_bytes()
        assert list(package.history(key))[0]["evidence"]["review"] == preview["review"]


def test_export_refusals(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    path = tmp_path / "test.ozma"
    (root / "linked").symlink_to(tmp_path / "external")
    with pytest.raises(OSError):
        create(path, root, ["linked"], [], [], False, False)
    assert not path.exists()
    monkeypatch.setenv("OZAGIA_EDIT_TICKET", "untrusted")
    with pytest.raises(ValueError):
        create(path, root, ["linked"], [], [], False, False)


def test_diff_historical_and_pagination(tmp_path, capsys):
    root = tmp_path / "src"
    root.mkdir()
    path = tmp_path / "test.ozma"
    (root / "a").write_bytes(b"one")
    (root / "b").write_bytes(b"b")
    create(path, root, ["a", "b"], [], [], False, False)
    with Package.open(path) as package:
        start = package.head
    (root / "a").write_bytes(b"two")
    (root / "c").write_bytes(b"c")
    with Package.open(path, writable=True) as package:
        with package.workspace(expected=package.head) as batch:
            from ozagia.integrations.ozma.pack import _put

            _put(batch, root, "a", "bytes")
            _put(batch, root, "c", "bytes")
        end = package.head
    assert main(["diff", str(path), "--from", start]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["from"] == start and result["at"] == end
    assert [item["change"] for item in result["items"]] == ["modified", "added"]
    assert main(["diff", str(path), "--from", start, "--offset", "1", "--limit", "1"]) == 0
    assert len(json.loads(capsys.readouterr().out)["items"]) == 1
    assert main(["diff", str(path), "--from", "unknown"]) == 1
    assert "error" in json.loads(capsys.readouterr().err)
    with Package.open(path, writable=True) as package:
        with package.workspace(expected=end) as batch:
            batch.retire("file:b")
            batch.put("file:a", b"other", rep="text")
    assert main(["diff", str(path), "--from", end]) == 0
    changes = json.loads(capsys.readouterr().out)["items"]
    assert [(x["resource_id"], x["representation_id"], x["change"]) for x in changes] == [
        ("file:a", "text", "added"),
        ("file:b", "native", "removed"),
    ]
    assert changes[0]["before_revision_id"] is None and changes[1]["after_revision_id"] is None
    assert main(["diff", str(path), "--from", start, "--at", end]) == 0
    assert json.loads(capsys.readouterr().out) == result


def test_diff_stops_after_page():
    from types import SimpleNamespace
    from ozagia.integrations.ozma.pack import _diff

    def resources(*, at):
        for key in ("a", "b", "c"):
            yield SimpleNamespace(resource_id=key, representation_id="native", revision=at)
        raise AssertionError("read past page")

    assert next(_diff(SimpleNamespace(resources=resources), "old", "new"))["resource_id"] == "a"
