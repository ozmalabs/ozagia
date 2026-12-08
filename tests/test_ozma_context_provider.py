from __future__ import annotations

import json
import os
import subprocess

import pytest

from ozagia.core import memory as memory_module
from ozagia.core.memory import DevMemory, build_index
from ozagia.integrations.ozma.context import task_context


def test_provider_fresh_stale_and_bounded(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    source = tmp_path / "example.py"
    source.write_text("def special_function():\n    return 123\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "example.py"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "initial"], check=True)
    dump = tmp_path / ".ozagia" / "graph.json"
    build_index(tmp_path, dump)
    memory = DevMemory(dump=dump, journal=tmp_path / ".ozagia" / "journal.jsonl", root=tmp_path)
    result = task_context(memory, "special_function", budget_tokens=5)
    assert result["ok"] and result["freshness"] == "current"
    assert sum(len(item["snippet"]["text"]) for item in result["items"]) <= 20
    json.dumps(result)
    source.write_text("def special_function():\n    return 456\n")
    assert task_context(memory, "special_function")["freshness"] == "stale"
    assert not task_context(memory, "special_function")["ok"]
    assert task_context(memory, "special_function", allow_stale=True)["ok"]


def test_provider_validates_before_reading_memory():
    for kwargs in ({"budget_tokens": 0}, {"budget_tokens": True}, {"max_items": 0},
                   {"allow_stale": "yes"}):
        with pytest.raises(ValueError):
            task_context(None, "task", **kwargs)
    with pytest.raises(ValueError):
        task_context(None, " ")
    with pytest.raises(ValueError, match="valid UTF-8 text"):
        task_context(None, "\ud800")


def test_scoped_config_ignores_external_override_and_uses_local(tmp_path, monkeypatch):
    from ozagia.config import load_project_config

    root = tmp_path / "repo"
    root.mkdir()
    (root / ".ozagia.toml").write_text('[index]\nkey_docs = ["local.md"]\n')
    external = tmp_path / "external.toml"
    external.write_text('[index]\nkey_docs = ["external.md"]\n')
    monkeypatch.setenv("OZAGIA_CONFIG", str(external))
    assert load_project_config(root, scoped_reads=True).source == root / ".ozagia.toml"


def test_provider_omits_out_of_scope_snippet_locators(tmp_path):
    class Memory:
        raw_repo_root = tmp_path

        def staleness(self, **kwargs):
            return {"freshness": "fresh", "snapshot_root": str(tmp_path),
                    "current_tree_digest": "digest"}

        def context(self, *args, **kwargs):
            return {"items": [{"snippet": {"path": path, "text": "text"}}
                              for path in ("/foreign/file", "C:foreign", "../foreign",
                                           r"src\..\..\outside.py", r"src\local.py", "src/local.py")]}

    result = task_context(Memory(), "task")
    assert [item["snippet"]["path"] for item in result["items"]] == ["", "", "", "", "", "src/local.py"]


def test_scoped_freshness_keeps_recorded_watch_paths(tmp_path, monkeypatch):
    root = tmp_path
    dump = root / ".ozagia" / "graph.json"
    build_index(root, dump)
    memory = DevMemory(dump, dump.parent / "journal.jsonl", root=root)
    memory._adapter_info["watch_stamps"] = {"watched.txt": {}}
    observed = []

    def digest(root, **kwargs):
        observed.append(kwargs["adapter_paths"])
        return "digest", None

    monkeypatch.setattr(memory_module, "_tree_digest", digest)
    memory.staleness(force=True, allow_project_adapters=False, scoped_root=root)
    assert observed == [{"watched.txt"}]


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="requires no-follow directory opens")
def test_provider_scopes_doc_seed_rule_and_config_reads(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    doc = root / "README.md"
    doc.write_text("# Local\n\nRepository documentation.\n")
    dump = root / ".ozagia" / "graph.json"
    build_index(root, dump, include_docs="all")
    memory = DevMemory(dump, dump.parent / "journal.jsonl", root=root)
    doc_id = next(nid for nid, node in memory.nodes.items() if node["type"] == "Doc")

    outside = tmp_path / "outside"
    outside.mkdir()
    manifest = outside / "seed.json"
    manifest.write_text(json.dumps({"description": "outside seed", "rules": [
        {"name": "rule_name", "body": "outside rule"},
    ]}))
    (root / "linked").symlink_to(outside, target_is_directory=True)
    memory.nodes[20_000] = {"type": "Seed", "attrs": {"path": "linked/seed.json"}}
    monkeypatch.setattr(memory, "_seed_node", lambda _: 20_000)
    assert memory._seed_snippet({"path": "linked/seed.json"}, scoped_root=root)["text"] == ""
    assert memory._rule_snippet({"seed": "seed", "name": "rule_name"},
                                scoped_root=root)["text"] == ""
    assert memory._seed_snippet({"path": str(manifest)}, scoped_root=root)["text"] == ""
    assert memory._read("../outside/seed.json", scoped_root=root) == ""
    fifo = root / "fifo"
    os.mkfifo(fifo)
    assert memory._read("fifo", scoped_root=root) == ""

    doc.unlink()
    doc.symlink_to(manifest)
    assert memory.outline(doc_id, scoped_root=root)["text"] == ""

    config = outside / "config.toml"
    config.write_text('[invariants.canary]\nstatement = "outside invariant"\nsources = ["README.md"]\n')
    (root / ".ozagia.toml").symlink_to(config)
    pack = memory.context("invariant readme", allow_project_adapters=False, scoped_root=root)
    assert pack["invariants"]["invariants"] == []
    assert "outside invariant" not in json.dumps(pack)


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="requires no-follow directory opens")
def test_scoped_worktree_digest_matches_regular_digest_and_rejects_symlink(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    candidate = root / "candidate.py"
    candidate.write_text("candidate = 123\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=T",
                    "commit", "--allow-empty", "-qm", "initial"], check=True)
    monkeypatch.setattr(memory_module, "_build_untracked_paths", lambda *a, **kw: [candidate.name])

    legacy = memory_module._tree_digest(root, watch_globs=())
    assert legacy[0] is not None and legacy[1] is None
    assert memory_module._tree_digest(root, watch_globs=(), scoped_reads=True) == legacy

    outside = tmp_path / "outside.py"
    candidate.rename(outside)
    candidate.symlink_to(outside)
    assert memory_module._tree_digest(root, watch_globs=(), scoped_reads=True) == (
        None, "working-tree file cannot be read safely")


@pytest.mark.parametrize("snapshot_root", ["different", None])
def test_provider_refuses_stale_opt_in_without_snapshot_ownership(tmp_path, snapshot_root):
    source = tmp_path / "example.py"
    source.write_text("def special_function():\n    return 123\n")
    dump = tmp_path / ".ozagia" / "graph.json"
    build_index(tmp_path, dump)
    memory = DevMemory(dump=dump, journal=tmp_path / ".ozagia" / "journal.jsonl", root=tmp_path)
    repo = next(node for node in memory.nodes.values() if node["type"] == "Repo")
    repo["attrs"]["root"] = str(tmp_path / snapshot_root) if snapshot_root else None

    def unexpected_context(*args, **kwargs):
        pytest.fail("task context must verify snapshot ownership before assembling snippets")

    memory.context = unexpected_context
    result = task_context(memory, "special_function", allow_stale=True)
    assert result["ok"] is False and result["items"] == []
    assert result["freshness"] == "unknown"
    assert result["error"] == "snapshot does not belong to the selected repository"
    assert result["snapshot"] == {
        "freshness": "unknown",
        "root_mismatch": snapshot_root is not None,
        "verification_errors": [result["error"]],
    }


def test_provider_redacts_foreign_snapshot_discovered_after_assembly(tmp_path):
    class Memory:
        raw_repo_root = tmp_path

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            if self.raw_repo_root == tmp_path:
                return {"freshness": "fresh", "root": str(tmp_path),
                        "snapshot_root": str(tmp_path), "current_tree_digest": "local"}
            return {"freshness": "stale", "root": str(tmp_path),
                    "snapshot_root": "/foreign/root", "root_mismatch": True,
                    "snapshot_head": "foreign-head", "current_tree_digest": "foreign-digest",
                    "verification_errors": ["could not read /foreign/watch"]}

        def context(self, *args, **kwargs):
            self.raw_repo_root = tmp_path.parent
            return {"items": [{"snippet": {"text": "unverified context"}}]}

    result = task_context(Memory(), "task", allow_stale=True)
    assert result["ok"] is False and result["items"] == []
    assert result["freshness"] == "unknown"
    assert result["snapshot"] == {
        "freshness": "unknown",
        "root_mismatch": True,
        "verification_errors": ["snapshot does not belong to the selected repository"],
    }


def test_provider_refuses_unknown_freshness():
    class Memory:
        _staleness_memo = None
        raw_repo_root = "."

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            assert force and not allow_project_adapters
            return {"freshness": "unknown", "stale": False, "snapshot_root": ".",
                    "verification_errors": ["cannot compute working-tree digest"]}

        def context(self, *args, **kwargs):
            return {"items": []}

    memory = Memory()
    assert not task_context(memory, "task")["ok"]
    result = task_context(memory, "task", allow_stale=True)
    assert result["ok"] and result["freshness"] == "unknown"


def test_provider_cannot_verify_different_loaded_index_scope(tmp_path, monkeypatch):
    monkeypatch.delenv("OZAGIA_CONFIG", raising=False)
    monkeypatch.setattr(memory_module, "SOURCE_DIRS", ("configured-elsewhere",))

    class Memory:
        _staleness_memo = None
        raw_repo_root = tmp_path

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            assert force and not allow_project_adapters
            return {"freshness": "fresh", "stale": False, "verification_errors": [],
                    "snapshot_root": str(tmp_path)}

    result = task_context(Memory(), "task")
    assert not result["ok"]
    assert result["freshness"] == "unknown"
    assert "configuration differs" in result["snapshot"]["verification_errors"][0]


def test_provider_rechecks_freshness_after_context_assembly(tmp_path):
    class Memory:
        _staleness_memo = None
        raw_repo_root = tmp_path

        def __init__(self):
            self.checks = 0

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            assert force and not allow_project_adapters
            self.checks += 1
            return {"freshness": "fresh" if self.checks == 1 else "stale",
                    "stale": self.checks > 1, "verification_errors": [],
                    "root": str(tmp_path), "snapshot_root": str(tmp_path),
                    "head": "abc", "snapshot_head": "abc",
                    "tree_changed": self.checks > 1}

        def context(self, *args, **kwargs):
            return {"items": [{"snippet": {"text": "possibly changed"}}]}

    result = task_context(Memory(), "task", allow_stale=True)
    assert not result["ok"]
    assert result["freshness"] == "unknown"
    assert result["error"] == "repository changed during context assembly"


def test_provider_detects_edits_while_snapshot_is_already_stale(tmp_path):
    class Memory:
        _staleness_memo = None
        raw_repo_root = tmp_path

        def __init__(self):
            self.checks = 0

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            assert force and not allow_project_adapters
            self.checks += 1
            return {"freshness": "stale", "stale": True,
                    "verification_errors": [], "root": str(tmp_path),
                    "snapshot_root": str(tmp_path), "head": "abc",
                    "snapshot_head": "abc", "tree_changed": True,
                    "current_tree_digest": f"digest-{self.checks}"}

        def context(self, *args, **kwargs):
            return {"items": [{"snippet": {"text": "changed during query"}}]}

    result = task_context(Memory(), "task", allow_stale=True)
    assert not result["ok"]
    assert result["freshness"] == "unknown"
    assert result["error"] == "repository changed during context assembly"


def test_provider_does_not_certify_current_without_observed_digest(tmp_path):
    class Memory:
        _staleness_memo = None
        raw_repo_root = tmp_path

        def staleness(self, *, force, allow_project_adapters, scoped_root):
            assert force and not allow_project_adapters
            return {"freshness": "fresh", "stale": False,
                    "verification_errors": [], "current_tree_digest": None,
                    "snapshot_root": str(tmp_path)}

        def context(self, *args, **kwargs):
            return {"items": [{"snippet": {"text": "uncertified"}}]}

    result = task_context(Memory(), "task")
    assert not result["ok"]
    assert result["freshness"] == "unknown"
