import json
import os
import subprocess

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import add_project
from ozagia.decision_view import main, render_html, snapshot
from ozagia.intent_views import project_intent_views


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    add_project(tmp_path, "example", "Example", root)
    store = OutcomeStore(root)
    store.submit_intent("private prompt", intent_id="work")
    store.link_project("work", "example")
    revision = store.materialize().intent("work").revision_hash
    store.record_gate("work", "approval", required=False, revision_hash=revision,
                      target="private-target", policy_version="v1", detail="private detail")
    return store


def test_cli_exports_only_safe_current_snapshot(tmp_path, project, capsys):
    before = project.journal.read_bytes()
    args = ["--root", str(tmp_path), "--project", "example", "--intent", "work", "--gate", "approval"]
    main(args)
    raw = capsys.readouterr().out
    assert "private" not in raw and str(tmp_path) not in raw
    document = json.loads(raw)
    assert document["target"] == "approval" and document["revision"] == "1"
    main([*args, "--html"])
    html = capsys.readouterr().out
    assert "<main>" in html and "Read-only snapshot" in html and "<form" not in html
    assert "private" not in html and str(tmp_path) not in html
    document["target"] = "<script>alert(1)</script>"
    assert "<script>" not in render_html(document)
    assert project.journal.read_bytes() == before


def test_registry_and_revision_fences(tmp_path, project):
    with pytest.raises(ValueError, match="not active"):
        snapshot(tmp_path, "unknown", "work", "approval")
    with pytest.raises(ValueError, match="not linked"):
        snapshot(tmp_path, "example", "unknown", "approval")
    project.revise_intent("work", "Changed", reason="updated", expected_revision=1)
    with pytest.raises(ValueError, match="stale"):
        snapshot(tmp_path, "example", "work", "approval")


@pytest.mark.skipif(not os.getenv("OZAGIA_INTENT_HOST"), reason="requires Rust intent host binary")
def test_real_gate_snapshot_renders_read_only_in_rust(tmp_path, project):
    document = snapshot(tmp_path, "example", "work", "approval")
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(document))
    rust = json.loads(subprocess.check_output([os.environ["OZAGIA_INTENT_HOST"], str(path)], timeout=10))
    python = project_intent_views(document, "ratatui")
    for key in ("revision", "target", "outcomes", "admitted_for_presentation", "writable"):
        assert rust[key] == python[key]
    assert not rust["writable"] and not rust["admitted_for_presentation"]
