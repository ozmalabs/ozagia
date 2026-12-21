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
