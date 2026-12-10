import hashlib
import json
import sys
from datetime import datetime, timezone

import pytest

from ozagia.core import process_organisation
from ozagia.core.process_interop import (
    MAX_INPUT_BYTES,
    InteropError,
    compare_enforcement,
    compare_profiles,
    read_backstage,
)


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _entity(kind, name, spec, **metadata):
    return {"apiVersion": "backstage.io/v1alpha1", "kind": kind,
            "metadata": {"name": name, **metadata}, "spec": spec}


def test_backstage_keeps_typed_catalog_references_and_inert_targets(tmp_path):
    entities = [
        _entity("Component", "Ledger", {
            "type": "library", "lifecycle": "production", "owner": "DevTools",
            "system": "default/Platform", "dependsOn": ["resource:db"],
        }, namespace="Finance", links=[{"url": "https://unused.invalid/docs"}],
           annotations={"backstage.io/techdocs-ref": "dir:."}),
        _entity("Group", "DevTools", {"type": "team", "children": []}, namespace="Finance"),
        _entity("Location", "More", {"type": "file", "targets": ["./other.yaml"]}),
        _entity("Component", "Notes", {"type": "library", "lifecycle": "experimental", "owner": "user:Alex"}),
    ]
    path = _write_json(tmp_path / "catalog.data", entities)
    report = read_backstage(path)
    assert report["source"] == {"path": str(path), "digest": hashlib.sha256(path.read_bytes()).hexdigest()}
    assert report["status"] == "observed"
    assert [item["ref"] for item in report["entities"]] == [
        "component:default/notes", "component:finance/ledger", "group:finance/devtools", "location:default/more",
    ]
    assert {(item["field"], item.get("to", item.get("target")), item["status"]) for item in report["links"]} == {
        ("spec.owner", "group:finance/devtools", "observed"),
        ("spec.owner", "user:default/alex", "unresolved"),
        ("spec.system", "system:default/platform", "unresolved"),
        ("spec.dependsOn", "resource:finance/db", "unresolved"),
        ("spec.targets", "./other.yaml", "unresolved"),
        ("metadata.links", "https://unused.invalid/docs", "unresolved"),
        ("metadata.annotations.backstage.io/techdocs-ref", "dir:.", "unresolved"),
    }


@pytest.mark.parametrize("content, expected", [
    ('{"kind":"Component","kind":"Location"}', "unique string mapping keys"),
    ('{"unsupported":1e999}', "non-finite"),
    ("[" * 40 + "]" * 40, "nesting"),
    (" " * (MAX_INPUT_BYTES + 1), "read limit"),
])
def test_backstage_refuses_unsafe_json(tmp_path, content, expected):
    path = tmp_path / "catalog.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(InteropError, match=expected):
        read_backstage(path)


def test_backstage_refuses_unknown_execution_input_and_symlink(tmp_path):
    path = _write_json(tmp_path / "catalog.json", _entity("Component", "Ledger", {
        "type": "library", "lifecycle": "production", "owner": "DevTools", "command": "echo unsupported",
    }))
    with pytest.raises(InteropError, match="unsupported fields"):
        read_backstage(path)
    symlink = tmp_path / "descriptor.json"
    symlink.symlink_to(path)
    with pytest.raises(InteropError, match="descriptor.json"):
        read_backstage(symlink)


def test_optional_yaml_stream_and_safe_parser(tmp_path):
    pytest.importorskip("yaml")
    path = tmp_path / "catalog.yaml"
    path.write_text("""\
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: ledger
spec:
  type: library
  lifecycle: production
  owner: tooling
---
apiVersion: backstage.io/v1alpha1
kind: Group
metadata:
  name: tooling
spec:
  type: team
  children: []
""", encoding="utf-8")
    assert read_backstage(path)["links"][0]["status"] == "observed"
    for content in ("a: &a [*a]", "text: !include ./local", "text: !!python/object:foo {}"):
        path.write_text(content, encoding="utf-8")
        with pytest.raises(InteropError, match="anchors, aliases, and explicit tags"):
            read_backstage(path)
    path.write_text("key: duplicated\nkey: other\n", encoding="utf-8")
    with pytest.raises(InteropError, match="unique string mapping keys"):
        read_backstage(path)


def test_safe_json_is_available_without_optional_yaml(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "yaml", None)
    path = _write_json(tmp_path / "catalog.yaml", _entity("User", "Alex", {"memberOf": []}))
    assert read_backstage(path)["entities"][0]["ref"] == "user:default/alex"
    path.write_text("kind: User\n", encoding="utf-8")
    with pytest.raises(InteropError, match="optional PyYAML"):
        read_backstage(path)


def _profile(path, *, version="1", setting="suite", remove_stage=False):
    removal = 'remove_stages = ["build"]\n' if remove_stage else ""
    stage = "" if remove_stage else '[profiles.defaults.settings.stages]\nbuild = "package"\n'
    path.write_text(f"""\
schema_version = 1
[organisations.acme]
profiles = ["defaults"]
policies = ["review"]
[projects.ledger]
organisation = "acme"
[profiles.defaults]
version = "{version}"
{removal}[profiles.defaults.settings]
check = "{setting}"
{stage}[policies.review]
organisation = "acme"
gate = "review"
requirement = "Two reviewers"
""", encoding="utf-8")
    return process_organisation.resolve(process_organisation.load(path), project="ledger")


def test_profile_compare_pins_independent_snapshots_and_diffs_stable_ids(tmp_path):
    before = _profile(tmp_path / "previous.toml")
    after = _profile(tmp_path / "current.toml", version="2", setting="lint", remove_stage=True)
    delta = compare_profiles(before, after)
    for side, profile in (("before", before), ("after", after)):
        assert delta[side]["schema_version"] == 1
        assert delta[side]["manifest"] == profile["manifest"]
    assert delta["before"]["digest"] != delta["after"]["digest"]
    assert delta["changes"]["requirements"] == []
    assert delta["changes"]["settings"][0]["after"]["value"] == "lint"
    assert delta["changes"]["stages"][0]["key"] == "build"
    assert delta["changes"]["stages"][0]["after"]["status"] == "removed"
    assert delta["changes"]["profiles"][0]["after"]["version"] == "2"
    same = compare_profiles(before, _profile(tmp_path / "copied.toml"))
    assert same["before"]["digest"] == same["after"]["digest"]
    assert not any(same["changes"].values())

    manifest = process_organisation.load(tmp_path / "previous.toml")
    other = compare_profiles(before, process_organisation.resolve(manifest, project="other"))
    assert other["before"]["manifest"] == other["after"]["manifest"]
    assert other["before"]["digest"] != other["after"]["digest"]


def _evidence(profile):
    return {
        "schema_version": 1, "project": profile["selection"]["project"],
        "manifest_digest": profile["manifest"]["digest"],
        "observations": [{
            "policy": "policy:review", "policy_digest": profile["requirements"][0]["source"]["record_digest"],
            "target": "github.com/acme/ledger:refs/heads/main", "enforced": True,
            "observed_at": "2026-12-09T00:00:00Z", "expires_at": "2026-12-11T00:00:00Z",
        }],
    }


_NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


@pytest.mark.parametrize("enforced", [True, False])
def test_enforcement_separates_pinned_host_assertion_from_declaration(tmp_path, enforced):
    profile = _profile(tmp_path / "profile.toml")
    evidence = _evidence(profile)
    evidence["observations"][0]["enforced"] = enforced
    path = _write_json(tmp_path / "host.json", evidence)
    report = compare_enforcement(profile, path, now=_NOW)
    assert report["source"]["digest"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["declared"] == profile["requirements"]
    assert report["evidence_scope"] == "matched"
    assert report["observations"] == [{
        "id": "policy:review", "status": "observed", "targets": [{
            "target": evidence["observations"][0]["target"], "status": "observed", "reported_enforced": enforced,
            "observations": evidence["observations"],
        }],
    }]


@pytest.mark.parametrize("override, reason", [
    (None, "no_matching_evidence"),
    ({"project": "project:other"}, "no_matching_evidence"),
    ({"manifest_digest": "0" * 64}, "no_matching_evidence"),
    ({"policy_digest": "0" * 64}, "no_matching_evidence"),
    ({"expires_at": "2026-12-10T00:00:00Z"}, "expired"),
    ({"observed_at": "2026-12-10T13:05:00Z"}, "not_yet_observed"),
])
def test_missing_expired_and_mismatched_host_evidence_remains_unknown(tmp_path, override, reason):
    profile = _profile(tmp_path / "profile.toml")
    path = None
    if override:
        evidence = _evidence(profile)
        destination = evidence if override.keys() <= evidence.keys() else evidence["observations"][0]
        destination.update(override)
        path = _write_json(tmp_path / "host.json", evidence)
    report = compare_enforcement(profile, path, now=_NOW)
    assert report["observations"] == [{"id": "policy:review", "status": "unknown", "reason": reason,
                                       "targets": []}]


def test_conflicting_observations_stay_unknown_for_their_target(tmp_path):
    profile = _profile(tmp_path / "profile.toml")
    evidence = _evidence(profile)
    evidence["observations"].append({**evidence["observations"][0], "enforced": False})
    evidence["observations"].append({**evidence["observations"][0], "target": "other target"})
    path = _write_json(tmp_path / "host.json", evidence)
    policy = compare_enforcement(profile, path, now=_NOW)["observations"][0]
    assert policy["status"] == "unknown"
    assert [item["status"] for item in policy["targets"]] == ["unknown", "observed"]


def test_host_evidence_rejects_authorization_fields(tmp_path):
    profile = _profile(tmp_path / "profile.toml")
    evidence = _evidence(profile)
    evidence["observations"][0]["authorization"] = "approved"
    path = _write_json(tmp_path / "host.json", evidence)
    with pytest.raises(InteropError, match="observation: unsupported fields"):
        compare_enforcement(profile, path, now=_NOW)
