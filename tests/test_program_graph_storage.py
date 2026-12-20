import json

import pytest

from ozagia.program_graph import model, storage


def _root(tmp_path, source=b"fn main() {}\n"):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/lib.rs").write_bytes(source)
    doc = model.ingest("src/lib.rs", source, authority="graph")
    (tmp_path / "program.json").write_text(json.dumps(doc), encoding="utf-8")
    return doc


def test_load_status_and_preview_do_not_write(tmp_path):
    doc = _root(tmp_path)
    assert storage.load(tmp_path) == doc
    state = storage.status(tmp_path)
    assert state["head"] == doc["head"]
    assert state["drift"] is False
    assert state["source_sha256"]
    result = storage.commit(tmp_path, doc["head"], doc)
    assert result["diff"] == ""
    assert not result["backups"]


def test_reject_authority_path_and_stale_revision(tmp_path):
    doc = _root(tmp_path)
    bad = {**doc, "authority": "source"}
    with pytest.raises(ValueError):
        storage.commit(tmp_path, doc["head"], bad)
    with pytest.raises(ValueError):
        storage.commit(tmp_path, "stale", doc)
    bad = json.loads(json.dumps(doc))
    bad["history"][bad["head"]]["tree"]["path"] = "other.rs"
    with pytest.raises(ValueError):
        storage.commit(tmp_path, doc["head"], bad)


def test_reconcile_preview_and_apply(tmp_path):
    doc = _root(tmp_path)
    (tmp_path / "src/lib.rs").write_bytes(b"fn changed() {}\n")
    state = storage.status(tmp_path)
    assert state["drift"] is True
    preview = storage.reconcile(tmp_path, doc["head"], state["source_sha256"])
    assert preview["diff"]
    assert storage.status(tmp_path)["drift"] is True
    applied = storage.reconcile(tmp_path, doc["head"], state["source_sha256"], apply=True)
    assert applied["drift"] is False
    assert (tmp_path / "src/lib.rs").read_bytes() == b"fn main() {}\n"
    assert len(applied["backups"]) == 1


def test_reject_symlink_targets(tmp_path):
    _root(tmp_path)
    (tmp_path / "src/lib.rs").unlink()
    (tmp_path / "src/lib.rs").symlink_to(tmp_path / "outside.rs")
    with pytest.raises(ValueError, match="symlink"):
        storage.load(tmp_path)
