"""Offline local filesystem project backend CAS adapter tests."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ozagia.core.outcomes.errors import (
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.effects import EffectUncertainError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.edit import txn
from ozagia.integrations.outcomes.backend_adapter import LocalJsonBackendAdapter


def _fixture(tmp_path: Path) -> tuple[OutcomeStore, str, str, str, str, Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, state_dir=root / ".ozagia")
    intent = store.submit_intent(
        "Change local backend document", criteria=["verified write"],
        context_refs=["workspace:test"], project_ref="project-backend",
        intent_id="intent-backend")["intent_id"]
    link_id = "link-backend"
    project_id = "project-backend"
    store.link_project(intent, project_id, link_id=link_id)
    store.grant_project_scope(intent, link_id, ["write"])

    backend_root = tmp_path / "backend"
    backend_root.mkdir()
    target = backend_root / "issue.json"
    initial = b'{"status":"open","title":"before"}\n'
    target.write_bytes(initial)
    revision = hashlib.sha256(initial).hexdigest()
    mapping = store.bind_project_backend(
        intent, project_id, "local-json", "issue.json", revision,
        capabilities={"write": True})
    work = store.add_work(intent, "Update local issue")
    attempt = store.start_attempt(intent, work["work_id"])
    return (store, intent, attempt["attempt_id"], mapping["mapping_id"],
            link_id, target, revision)


def test_local_json_backend_applies_cas_and_replays_mapping_receipt(
        tmp_path: Path) -> None:
    (store, intent, attempt, mapping, link, target,
     before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    result = adapter.apply(
        store, intent, attempt, mapping, 1, link, "effect-local-1",
        {"status": "closed", "title": "after"})
    expected_bytes = b'{\n  "status": "closed",\n  "title": "after"\n}\n'
    expected_revision = hashlib.sha256(expected_bytes).hexdigest()
    assert result["state"] == "applied"
    assert result["backend_revision"] == expected_revision
    assert target.read_bytes() == expected_bytes
    state = store.inspect(intent)
    assert state["backend_mappings"][0]["backend_revision"] == expected_revision
    assert state["backend_mappings"][0]["mapping_revision"] == 2
    effect = state["effects"][-1]
    assert effect["state"] == "applied"
    assert effect["observed_receipt"]["observed_backend_revision"] == before_revision
    assert effect["observed_receipt"]["new_backend_revision"] == expected_revision
    backups = list((tmp_path / "backend" / ".ozagia" / "edits" /
                    "backups").glob("*_issue.json"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b'{"status":"open","title":"before"}\n'

    replayed = OutcomeStore(store.root, state_dir=store.directory).inspect(intent)
    assert replayed["backend_mappings"][0]["mapping_revision"] == 2
    assert replayed["effects"][-1]["state"] == "applied"
    duplicate = adapter.apply(
        OutcomeStore(store.root, state_dir=store.directory), intent,
        attempt, mapping, 1, link, "effect-local-1",
        {"status": "closed", "title": "after"})
    assert duplicate["duplicate"] is True
    assert target.read_bytes() == expected_bytes


def test_local_json_backend_preserves_concurrent_edit_seen_before_replace(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (store, intent, attempt, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    concurrent = b'{"status":"in_progress","title":"external"}\n'
    original_read = txn._current_bytes
    first = True

    def edit_before_replace(path: Path) -> bytes:
        nonlocal first
        if first:
            first = False
            path.write_bytes(concurrent)
        return original_read(path)

    monkeypatch.setattr(txn, "_current_bytes", edit_before_replace)
    with pytest.raises(OutcomeStaleError, match="stale base"):
        adapter.apply(
            store, intent, attempt, mapping, 1, link, "effect-local-conflict",
            {"status": "closed", "title": "agent"})
    assert target.read_bytes() == concurrent
    assert store.inspect(intent)["backend_mappings"][0]["mapping_revision"] == 1
    assert store.inspect(intent)["backend_conflicts"][-1][
        "observed_backend_revision"] == hashlib.sha256(concurrent).hexdigest()
    assert store.inspect(intent)["effects"][-1]["state"] == "failed"


def test_local_json_backend_refuses_symlink_and_path_escape(
        tmp_path: Path) -> None:
    backend_root = tmp_path / "backend"
    backend_root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}\n", encoding="utf-8")
    (backend_root / "escape.json").symlink_to(outside)
    adapter = LocalJsonBackendAdapter(backend_root)
    with pytest.raises(OutcomeValidationError, match="escapes the backend root|symlink"):
        adapter._target("escape.json")
    with pytest.raises(OutcomeValidationError, match="safe relative"):
        adapter._target("../outside.json")


def test_local_json_backend_has_no_text_patch_request(tmp_path: Path) -> None:
    (store, intent, attempt, mapping, link, _target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    with pytest.raises(OutcomeValidationError, match="document must be a JSON object"):
        adapter.apply(store, intent, attempt, mapping, 1, link,
                      "effect-local-patch", "replace title")


def test_overlapping_project_link_does_not_broaden_write_scope(
        tmp_path: Path) -> None:
    (store, intent, attempt, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    store.link_project(intent, "project-other", link_id="link-other")
    store.grant_project_scope(intent, "link-other", ["read"])
    other_target = target.parent / "other.json"
    other_before = b'{"status":"open"}\n'
    other_target.write_bytes(other_before)
    other_mapping = store.bind_project_backend(
        intent, "project-other", "local-json-other", "other.json",
        hashlib.sha256(other_before).hexdigest(),
        capabilities={"write": True})
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    before = target.read_bytes()

    with pytest.raises(OutcomeStaleError, match="project link"):
        adapter.apply(
            store, intent, attempt, other_mapping["mapping_id"], 1, link,
            "effect-wrong-project-link", {"status": "closed"})
    with pytest.raises(OutcomeStaleError, match="project link"):
        adapter.apply(
            store, intent, attempt, other_mapping["mapping_id"], 1,
            "link-other",
            "effect-wrong-overlap", {"status": "closed"})

    assert target.read_bytes() == before
    assert other_target.read_bytes() == other_before
    assert store.inspect(intent)["effects"] == []


def test_reconcile_after_write_before_terminal_receipt_does_not_rewrite(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (store, intent, attempt, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    desired = {"status": "closed", "title": "after crash"}

    def lose_terminal(*_args, **_kwargs):
        raise RuntimeError("simulated crash before terminal receipt")

    monkeypatch.setattr(store, "complete_backend_effect", lose_terminal)
    with pytest.raises(EffectUncertainError, match="journal receipt is unresolved"):
        adapter.apply(store, intent, attempt, mapping, 1, link,
                      "effect-reconcile-written", desired)
    written = target.read_bytes()
    assert store.inspect(intent)["effects"][-1]["state"] == "intended"

    reopened = OutcomeStore(store.root, state_dir=store.directory)
    result = adapter.reconcile(
        reopened, intent, attempt, mapping, 1, link,
        "effect-reconcile-written", desired)
    assert result["resolution"] == "observed_applied"
    assert result["state"] == "applied"
    assert target.read_bytes() == written
    assert reopened.inspect(intent)["backend_mappings"][0]["mapping_revision"] == 2
    assert reopened.inspect(intent)["effects"][-1]["state"] == "applied"
    duplicate = adapter.reconcile(
        reopened, intent, attempt, mapping, 1, link,
        "effect-reconcile-written", desired)
    assert duplicate["duplicate"] is True
    assert target.read_bytes() == written


def test_reconcile_confirms_no_write_and_does_not_create_conflict(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (store, intent, attempt, mapping, link, target,
     before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")

    def fail_before_write(*_args, **_kwargs):
        raise OSError("simulated failure before replacement")

    monkeypatch.setattr(txn, "write_source", fail_before_write)
    with pytest.raises(EffectUncertainError, match="outcome is ambiguous"):
        adapter.apply(store, intent, attempt, mapping, 1, link,
                      "effect-reconcile-no-write", {"status": "closed"})
    before = target.read_bytes()
    assert hashlib.sha256(before).hexdigest() == before_revision

    reopened = OutcomeStore(store.root, state_dir=store.directory)
    result = adapter.reconcile(
        reopened, intent, attempt, mapping, 1, link,
        "effect-reconcile-no-write", {"status": "closed"})
    assert result["resolution"] == "no_write"
    assert result["state"] == "failed"
    assert target.read_bytes() == before
    page = reopened.inspect(intent)
    assert page["backend_conflicts"] == []
    assert page["backend_mappings"][0]["mapping_revision"] == 1
    assert page["effects"][-1]["state"] == "failed"


@pytest.mark.parametrize("transition", ["unlink", "revoke", "mapping"])
def test_backend_binding_transitions_wait_for_effect_reconciliation(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        transition: str) -> None:
    (store, intent, attempt, mapping, link, _target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")

    def fail_before_write(*_args, **_kwargs):
        raise OSError("simulated transport failure before write")

    monkeypatch.setattr(txn, "write_source", fail_before_write)
    effect = f"effect-block-{transition}"
    document = {"status": "closed"}
    with pytest.raises(EffectUncertainError):
        adapter.apply(store, intent, attempt, mapping, 1, link, effect,
                      document)

    if transition == "unlink":
        def change() -> None:
            store.unlink_project(intent, link)
    elif transition == "revoke":
        def change() -> None:
            store.revoke_project_scope(intent, link)
    else:
        def change() -> None:
            store.update_project_backend(
                intent, mapping, "issue-v2.json",
                hashlib.sha256(b"{}\n").hexdigest(),
                expected_mapping_revision=1)

    with pytest.raises(OutcomeTransitionError,
                       match="unresolved backend effect"):
        change()

    reopened = OutcomeStore(store.root, state_dir=store.directory)
    resolved = adapter.reconcile(
        reopened, intent, attempt, mapping, 1, link, effect, document)
    assert resolved["state"] == "failed"

    # Once the no-write receipt is durable, the same transition can proceed.
    change()


def test_reconcile_records_third_revision_without_replacing_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (store, intent, attempt, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")

    def fail_before_write(*_args, **_kwargs):
        raise OSError("simulated failure before replacement")

    monkeypatch.setattr(txn, "write_source", fail_before_write)
    with pytest.raises(EffectUncertainError):
        adapter.apply(store, intent, attempt, mapping, 1, link,
                      "effect-reconcile-third", {"status": "closed"})
    external = b'{"status":"in_progress","title":"external"}\n'
    target.write_bytes(external)

    reopened = OutcomeStore(store.root, state_dir=store.directory)
    result = adapter.reconcile(
        reopened, intent, attempt, mapping, 1, link,
        "effect-reconcile-third", {"status": "closed"})
    assert result["resolution"] == "cas_conflict"
    assert target.read_bytes() == external
    page = reopened.inspect(intent)
    assert page["backend_mappings"][0]["mapping_revision"] == 1
    assert page["backend_conflicts"][-1]["verification"] == "local_cas_conflict"
    assert page["effects"][-1]["state"] == "failed"


def test_revoked_scope_after_prepare_refuses_backend_write(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ozagia.integrations.outcomes.backend_adapter as backend_module

    (store, intent, attempt, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")
    original_prepare = backend_module.prepare_backend_effect

    def prepare_then_revoke(*args, **kwargs):
        prepared = original_prepare(*args, **kwargs)
        with pytest.raises(OutcomeTransitionError,
                           match="unresolved backend effect"):
            store.revoke_project_scope(intent, link)
        return prepared

    monkeypatch.setattr(backend_module, "prepare_backend_effect", prepare_then_revoke)
    before = target.read_bytes()
    result = adapter.apply(store, intent, attempt, mapping, 1, link,
                           "effect-scope-revoked", {"status": "closed"})
    assert result["state"] == "applied"
    assert target.read_bytes() != before
    assert store.inspect(intent)["effects"][-1]["state"] == "applied"


def test_same_mapping_competing_writes_serialize_before_intent(
        tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    (store, intent, attempt_one, mapping, link, target,
     _before_revision) = _fixture(tmp_path)
    work = store.add_work(intent, "Competing local update")
    attempt_two = store.start_attempt(intent, work["work_id"])["attempt_id"]
    adapter = LocalJsonBackendAdapter(tmp_path / "backend")

    def apply(args: tuple[str, str, dict[str, str]]) -> str:
        attempt, key, document = args
        try:
            result = adapter.apply(store, intent, attempt, mapping, 1, link,
                                  key, document)
        except OutcomeStaleError:
            return "stale"
        return str(result["state"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(apply, [
            (attempt_one, "effect-compete-one", {"status": "one"}),
            (attempt_two, "effect-compete-two", {"status": "two"}),
        ]))
    assert results.count("applied") == 1
    assert results.count("stale") == 1
    page = store.inspect(intent)
    assert page["backend_mappings"][0]["mapping_revision"] == 2
    assert len(page["effects"]) == 2
    assert [item["state"] for item in page["effects"]] == ["intended", "applied"]
    winning_key = ("effect-compete-one" if results[0] == "applied"
                   else "effect-compete-two")
    assert {item["effect_key"] for item in page["effects"]} == {winning_key}
    assert target.exists()
