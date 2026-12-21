import json
import subprocess
import pytest
from ozagia.integrations.ozma.pack import Package, create, replace, main


def test_widget_pack(tmp_path, capsys):
    root = tmp_path / "src"
    root.mkdir()
    path = tmp_path / "widget.ozma"
    (root / "one.json").write_text('{"id":"temperature","kind":"number"}')
    assert main(["widget", str(path), "--source", "one.json", "--root", str(root)]) == 0
    head = json.loads(capsys.readouterr().out)["head"]
    assert main(["widget-inspect", str(path), "--at", head]) == 0
    assert json.loads(capsys.readouterr().out)["widgets"] == ["temperature"]


def test_readonly_projection(tmp_path, capsys):
    path = tmp_path / "p"
    image = tmp_path / "image"
    with Package.create(path) as p:
        with p.workspace(expected=p.head) as w:
            w.put("name", b"abc")
        head = p.head
    assert main(["readonly", str(path), "--at", head, "--output", str(image)]) == 0
    pin = json.loads(capsys.readouterr().out)["pin"]
    path.unlink()
    assert main(["ro-read", str(image), "--pin", pin, "--key", "name"]) == 0
    assert json.loads(capsys.readouterr().out)["base64"] == "YWJj"
    assert main(["ro-verify", str(image), "--pin", pin]) == 0
    assert main(["ro-verify", str(image), "--pin", "0" * 64]) == 1


def test_pack_workspace(tmp_path, capsys):
    from ozagia.cli import main as cli

    repo = tmp_path / "repo"
    repo.mkdir()
    work = tmp_path / "work"
    image = tmp_path / "source.ozma"

    def git(*args):
        subprocess.run(["git", "-C", repo, *args], check=True)

    git("init", "-q")
    (repo / "input").write_text("base")
    git("add", "input")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    assert main(["import", "git", "--root", str(repo), "--output", str(image)]) == 0
    base = json.loads(capsys.readouterr().out)["head"]
    assert cli(["work", str(image), "--output", str(work)]) == 0
    assert json.loads(capsys.readouterr().out)["base"] == base
    assert (work / "input").read_text() == "base"
    (work / "new").write_text("first")
    args = [
        "capture",
        str(image),
        "--root",
        str(work),
        "--at",
        base,
        "--file",
        "new",
        "--remove",
        "input",
    ]
    assert main(args) == 0
    review = json.loads(capsys.readouterr().out)["review"]
    (work / "new").write_text("second")
    assert main([*args, "--review", review]) == 1
    (work / "new").write_text("first")
    assert main([*args, "--review", review]) == 0
    assert main([*args, "--review", review]) == 1
    with Package.open(image) as p:
        assert p.resolve("file:new").read(0, 5) == b"first"
        with pytest.raises(KeyError):
            p.resolve("file:input")
        assert p.resolve("file:input", at=base).read(0, 4) == b"base"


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
