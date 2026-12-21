import pytest

from ozagia.edit import governed, txn
from ozagia.edit.dispatch import apply_edit_script, CodeEditError
from ozagia.edit.representations import inspect
from review_helpers import reviewed


def sample(root):
    path = root / "status.md"
    path.write_text("# Status\nDraft\n")
    return path, {
        "file": path.name,
        "ops": [{"op": "replace_section_body", "section": "Status", "text": "Approved"}],
    }


def test_pins_and_missing_fields(tmp_path):
    path, script = sample(tmp_path)
    request = reviewed(tmp_path, script)
    assert not governed.database(tmp_path).exists()
    with pytest.raises(CodeEditError, match="review"):
        apply_edit_script(tmp_path, script, write=True)
    with pytest.raises(CodeEditError, match="review"):
        apply_edit_script(
            tmp_path, {**request, "ops": [{**script["ops"][0], "text": "Altered"}]}, write=True
        )
    with pytest.raises(CodeEditError, match="missing"):
        apply_edit_script(
            tmp_path,
            {"file": path.name, "ops": [{"op": "replace_section_body", "section": "Status"}]},
        )
    path.write_text("# Status\nOther author\n")
    with pytest.raises(CodeEditError, match="stale"):
        apply_edit_script(tmp_path, request, write=True)
    assert "Other author" in path.read_text()


def test_deleted_history_and_move(tmp_path):
    path, script = sample(tmp_path)
    applied = apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)
    identity = applied["resource_id"]
    path.rename(tmp_path / "final.md")
    governed.relocate(tmp_path, path.name, identity, "final.md")
    assert inspect(tmp_path, "final.md")["resource"]["id"] == identity
    (tmp_path / "final.md").unlink()
    governed.relocate(tmp_path, "final.md", identity, None)
    assert inspect(tmp_path, "final.md", "history")["history"][0]["point"] == applied["delta_point"]
    path, script = sample(tmp_path)
    second = apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)
    assert second["resource_id"] != identity
    assert len(inspect(tmp_path, path.name, "history")["history"]) == 1


def test_interruption_after_effect(tmp_path, monkeypatch):
    path, script = sample(tmp_path)
    original = txn.write_bytes

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(txn, "write_bytes", interrupt)
    with pytest.raises(KeyboardInterrupt):
        apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)
    [point] = inspect(tmp_path, path.name, "history")["pending"]
    with pytest.raises(CodeEditError, match="pending"):
        apply_edit_script(tmp_path, reviewed(tmp_path, script), write=True)
    assert governed.reconcile(tmp_path, path.name, point)["verified"]
    assert not inspect(tmp_path, path.name, "history")["pending"]
    assert "Approved" in path.read_text()


def test_change_set_and_offline_graph(tmp_path):
    from ozagia.edit.change_set import change_set
    from ozagia.integrations.ozma._delta.delta_edits import graph_view
    import json

    path, script = sample(tmp_path)
    another = tmp_path / "other.md"
    another.write_bytes(path.read_bytes())
    items = {
        "draft": {"requires": [], "script": script},
        "other": {"requires": ["draft"], "script": {**script, "file": another.name}},
    }
    plan = change_set(tmp_path, items)
    result = change_set(tmp_path, plan["items"], review=plan["review"], write=True)
    assert (
        result["ok"]
        and result["results"]["draft"]["resource_id"] != result["results"]["other"]["resource_id"]
    )
    assert change_set(tmp_path, plan["items"], review=plan["review"], write=True)["results"] == {}
    path.unlink()
    point = result["results"]["draft"]["delta_point"]
    assert governed.analytics(tmp_path, point)["kind"]["ozagia-edit/1"] == 1
    view = graph_view(governed.database(tmp_path), path.name, point)["before.json"]
    assert json.loads(view.read(0, view.size))["graph"]["sections"][0]["title"] == "Status"


def test_tracked_review(tmp_path):
    from ozagia.edit.collaboration import Review, read_docx

    path, _ = sample(tmp_path)
    review = Review(
        tmp_path,
        path.name,
        authorize=lambda actor, op, rid: (
            op == "read" or (actor, op) in [("a", "suggest"), ("b", "decide")]
        ),
    )
    a, b = review.join("a"), review.join("b")
    doc = review.document
    doc.edit(a, 0, 9, 14, "Approved")
    with pytest.raises(PermissionError):
        doc.review(a, 0, 1, "accepted")
    assert read_docx(review.export(b))["revisions"]
    (tmp_path / "copy.md").write_bytes(path.read_bytes())
    copy = Review(tmp_path, "copy.md", authorize=lambda *_: True)
    imported = copy.suggest_word(copy.join("importer"), review.export(b))
    assert imported["changes"][0]["after"] == "Approved"
    doc.review(b, 0, 1, "accepted")
    assert "Approved" in doc.state(a)["text"]
    assert review.project() and "Draft" in path.read_text()


def test_change_set_refusal_blocks_dependents(tmp_path):
    from ozagia.edit.change_set import change_set

    path, script = sample(tmp_path)
    items = {"first": {"requires": [[]], "script": script}}
    with pytest.raises(ValueError, match="dependency"):
        change_set(tmp_path, items)
    items["first"]["requires"] = []
    other = tmp_path / "other.md"
    other.write_bytes(path.read_bytes())
    items["second"] = {"requires": ["first"], "script": {**script, "file": other.name}}
    plan = change_set(tmp_path, items)
    path.write_text("# Status\nOther author\n")
    result = change_set(tmp_path, plan["items"], write=True, review=plan["review"])
    assert result["status"] == {"first": "failed", "second": "pending"}
    assert "Draft" in other.read_text()
