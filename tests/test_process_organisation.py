import hashlib
import json
import os

import pytest

from ozagia.core.process_organisation import MAX_MANIFEST_BYTES, ManifestError, load, resolve


def _manifest(tmp_path, text):
    path = tmp_path / "organisation.toml"
    path.write_text(f"schema_version = 1\n{text}", encoding="utf-8")
    return load(path)


def test_planned_project_inherits_nearest_type_layer_and_organisation_requirements(tmp_path):
    manifest = _manifest(tmp_path, """
[organisations.acme]
profiles = ["baseline", "org-cli", "service"]
policies = ["promotion"]

[units.engineering]
organisation = "acme"
profiles = ["engineering"]

[units.tools]
organisation = "acme"
parent = "engineering"
profiles = ["tools-cli"]

[project_types.cli]
profiles = ["generic-cli"]
[project_types.web-service]

[profiles.baseline.settings]
formatter = "ruff"
check = "org-check"

[profiles.engineering.settings]
check = "pr-check"

[profiles.generic-cli.settings]
packaging = "generic"
generic_only = true

[profiles.org-cli]
project_type = "cli"
[profiles.org-cli.settings]
packaging = "wheel"

[profiles.tools-cli]
version = "2"
project_type = "cli"
[profiles.tools-cli.settings]
packaging = "bundle"

[profiles.service]
project_type = "web-service"
[profiles.service.settings]
promotion = "staged"

[policies.promotion]
organisation = "acme"
project_type = "web-service"
gate = "promotion"
requirement = "Promote the tested artifact digest"
""")
    report = resolve(manifest, project="acme/ledger", organisation="acme", unit="tools", project_type="cli")
    assert report["selection"] == {"project": "project:acme/ledger", "organisation": "acme",
                                   "unit": "tools", "project_type": "cli", "owner": None,
                                   "owner_principal": None, "suggested_owner": None}
    assert report["effective"] == {"check": "pr-check", "formatter": "ruff", "packaging": "bundle",
                                   "release": "none"}
    assert report["diagnostics"] == report["conflicts"] == []
    assert report["requirements"][0]["status"] == "not_applicable"
    assert report["provenance"]["packaging"]["source"]["locator"] == "profiles.tools-cli"
    assert [item["value"] for item in report["provenance"]["packaging"]["history"] if item.get("shadowed")] == [
        "generic", "wheel",
    ]
    assert report["provenance"]["generic_only"]["status"] == "shadowed"
    assert len(report["provenance"]["packaging"]["source"]["record_digest"]) == 64
    assert report["manifest"] == {"schema_version": 1, "path": str(manifest.path),
                                  "digest": hashlib.sha256(manifest.path.read_bytes()).hexdigest()}
    assert {(edge["kind"], edge["from"], edge["to"]) for edge in report["graph"]["edges"]} >= {
        ("contains_unit", "organisation:acme", "unit:engineering"),
        ("contains_unit", "unit:engineering", "unit:tools"),
        ("member_of", "project:acme/ledger", "unit:tools"),
        ("classified_as", "project:acme/ledger", "project_type:cli"),
    }
    assert all(node["kind"] != "repository" for node in report["graph"]["nodes"])
    assert all(source.get("digest") == manifest.digest for edge in report["graph"]["edges"]
               for source in edge["sources"] if source["kind"] == "manifest")
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert resolve(manifest, project="acme/ledger", organisation="acme", unit="tools", project_type="cli") == report

    service = resolve(manifest, project="api", organisation="acme", project_type="web-service")
    assert service["effective"]["promotion"] == "staged"
    assert service["requirements"][0]["status"] == "requirement"
    assert service["requirements"][0]["authority"] == "organisation:acme"
    assert "requirement" not in service["effective"]


def test_personal_projects_have_no_implied_release_or_owner(tmp_path):
    for manifest in (None, _manifest(tmp_path, "[organisations.unrelated]\n")):
        report = resolve(manifest, project="my-tools")
        assert report["effective"] == {"check": "smoke", "release": "none"}
        assert report["selection"]["organisation"] is report["selection"]["owner"] is None
        assert report["requirements"] == report["diagnostics"] == report["graph"]["edges"] == []
        assert [node["id"] for node in report["graph"]["nodes"]] == ["project:my-tools"]


def test_projects_share_repositories_without_inheriting_other_owners(tmp_path):
    manifest = _manifest(tmp_path, """
[teams.tools]
[teams.release]
[repositories.mono]
locator = "forge.example/mono"
[repositories.docs]
[projects.cli]
owner = "tools"
roles = [{team = "release", role = "release-steward", scope = "release", exclusive = true}]
repositories = [{repository = "mono", role = "primary", scope = "packages/cli"}, {repository = "docs", role = "documentation"}]
[projects.api]
repositories = [{repository = "mono", role = "primary", scope = "services/api"}]
""")
    cli = resolve(manifest, project="cli")
    api = resolve(manifest, project="api")
    assert cli["selection"]["owner"] == "tools"
    assert api["selection"]["owner"] is None
    assert {node["id"] for result in (cli, api) for node in result["graph"]["nodes"]
            if node["key"] == "mono"} == {"repository:mono"}
    edges = cli["graph"]["edges"]
    assert {edge["kind"] for edge in edges} == {"responsible_for", "uses_repository"}
    assert {(edge["role"], edge["scope"]) for edge in edges} == {
        ("release-steward", "release"), ("owner", "project"), ("primary", "packages/cli"),
        ("documentation", "repository"),
    }
    assert all(node["kind"] != "team" for node in api["graph"]["nodes"])


def test_inherited_owner_is_only_a_suggestion_and_principal_is_explicit(tmp_path):
    manifest = _manifest(tmp_path, """
[organisations.acme]
profiles = ["baseline"]
[profiles.baseline.settings]
owner = "devtools"
[teams.devtools]
organisation = "acme"
[principals.alex]
[principals.sam]
[projects.cli]
organisation = "acme"
owner_principal = "alex"
roles = [{principal = "sam", role = "release-steward", scope = "release"}]
[projects.conflicting]
organisation = "acme"
owner = "devtools"
owner_principal = "alex"
""")
    planned = resolve(manifest, project="new-cli", organisation="acme")
    assert planned["selection"]["owner"] is planned["selection"]["owner_principal"] is None
    assert planned["selection"]["suggested_owner"] == planned["effective"]["owner"] == "devtools"
    assert planned["provenance"]["owner"]["source"]["locator"] == "profiles.baseline"
    assert not any(edge["kind"] == "responsible_for" for edge in planned["graph"]["edges"])
    assert any(edge["kind"] == "recommends_owner" and edge["to"] == "team:devtools"
               for edge in planned["graph"]["edges"])

    declared = resolve(manifest, project="cli")
    assert declared["selection"]["owner_principal"] == "alex"
    assert declared["selection"]["suggested_owner"] == "devtools"
    assert {(edge["from"], edge["role"]) for edge in declared["graph"]["edges"]
            if edge["kind"] == "responsible_for"} == {("principal:alex", "owner"), ("principal:sam", "release-steward")}

    conflicts = resolve(manifest, project="conflicting")
    assert conflicts["selection"]["owner"] is conflicts["selection"]["owner_principal"] is None
    assert conflicts["conflicts"][0]["assignees"] == ["principal:alex", "team:devtools"]


def test_suggested_team_must_exist(tmp_path):
    report = resolve(_manifest(tmp_path, """
[organisations.acme]
profiles = ["baseline"]
[profiles.baseline.settings]
owner = "undeclared"
"""), organisation="acme")
    assert report["selection"]["suggested_owner"] is None
    assert "owner" not in report["effective"]
    assert report["diagnostics"][0]["reference"] == "team:undeclared"
    assert report["provenance"]["owner"]["status"] == "unknown"


def test_peer_conflicts_and_stage_removals_preserve_provenance(tmp_path):
    manifest = _manifest(tmp_path, """
[organisations.acme]
profiles = ["beta", "alpha"]
[profiles.alpha.settings]
formatter = "ruff"
check = "lint"
[profiles.alpha.settings.stages]
test = { evidence = "test output" }
notes = { evidence = "notes diff" }
[profiles.beta.settings]
formatter = "black"
check = "smoke"
[projects.cli]
organisation = "acme"
remove_stages = ["notes"]
[projects.cli.settings]
check = "manual"
[projects.cli.settings.stages]
test = { evidence = "unit tests" }
""")
    report = resolve(manifest, project="cli")
    assert report["effective"] == {"check": "manual", "release": "none",
                                   "stages": {"test": {"evidence": "unit tests"}}}
    assert report["provenance"]["stages"]["notes"]["status"] == "removed"
    assert [(entry["setting"], entry["resolved"]) for entry in report["conflicts"]] == [
        (["check"], True), (["formatter"], False),
    ]
    report["effective"]["stages"]["test"]["evidence"] = "modified by caller"
    assert resolve(manifest, project="cli")["effective"]["stages"]["test"]["evidence"] == "unit tests"


def test_missing_references_and_conflicting_authority_are_explicit(tmp_path):
    manifest = _manifest(tmp_path, """
[organisations.acme]
profiles = ["missing"]
policies = ["one", "two", "missing", "foreign"]
[organisations.other]
[units.child]
organisation = "acme"
parent = "parent"
[units.parent]
organisation = "acme"
parent = "child"
[policies.one]
organisation = "acme"
gate = "approval"
requirement = "One approver"
[policies.two]
organisation = "acme"
gate = "approval"
requirement = "Two approvers"
[policies.foreign]
organisation = "other"
gate = "approval"
requirement = "External approval"
[teams.one]
[teams.two]
[projects.cli]
organisation = "acme"
unit = "child"
project_type = "unknown"
owner = "one"
roles = [{team = "two", role = "owner"}, {team = "unknown", role = "maintainer"}]
repositories = [{repository = "missing", role = "primary"}]
""")
    report = resolve(manifest, project="cli", organisation="other")
    assert report["selection"]["organisation"] == "acme"
    assert report["selection"]["owner"] is None
    assert {item["code"] for item in report["conflicts"]} == {
        "selection_conflict", "unit_cycle", "responsibility_conflict", "policy_authority_mismatch", "policy_conflict",
    }
    assert {item["reference"] for item in report["diagnostics"]} == {
        "profile:missing", "policy:missing", "team:unknown", "repository:missing", "project_type:unknown",
    }
    assert {item["id"]: item["status"] for item in report["requirements"]} == {
        "policy:one": "conflict", "policy:two": "conflict", "policy:missing": "unknown", "policy:foreign": "unknown",
        "unit:child": "unknown",
    }
    assert report["effective"] == {"check": "smoke", "release": "none"}


def test_archived_membership_is_historical(tmp_path):
    manifest = _manifest(tmp_path, """
[organisations.acme]
profiles = ["normal"]
policies = ["approval"]
[profiles.normal.settings]
check = "strict"
[policies.approval]
organisation = "acme"
gate = "approval"
requirement = "Collect a review"
[teams.tools]
[projects.legacy]
organisation = "acme"
owner = "tools"
lifecycle = "archived"
""")
    report = resolve(manifest, project="legacy")
    assert report["requirements"] == []
    assert report["selection"]["owner"] is None
    assert report["effective"]["check"] == "smoke"
    assert {edge["status"] for edge in report["graph"]["edges"]} == {"historical"}


@pytest.mark.parametrize(("text", "error"), [
    ("[organisations.acme]\nprofiles = 'bad'", "invalid ids"),
    ("[organisations.acme]\nprofiles = ['a', 'a']", "duplicate IDs"),
    ("[units.tools]\nname = 'Tools'", "missing fields: organisation"),
    ("[projects.cli.settings]\nvalue = nan", "finite JSON"),
    ("[projects.cli.settings]\nvalue = 2026-12-10", "finite JSON"),
    ("[projects.cli.settings]\nstages = ['test']", "keyed by stage ID"),
    ("[profiles.cli.settings]\nowner = true", "invalid id"),
    ("[projects.cli]\nroles = [{role = 'owner', team = 'cli', principal = 'alex'}]", "exactly one"),
    ("[projects.cli]\nrepositores = []", "unknown fields"),
    ("[projects.cli]\norganisation = 'a'\norganisation = 'b'", "overwrite"),
])
def test_invalid_manifests_are_rejected(tmp_path, text, error):
    with pytest.raises(ManifestError, match=error):
        _manifest(tmp_path, text)


def test_loader_rejects_oversize_and_nonregular_paths(tmp_path):
    oversized = tmp_path / "oversized.toml"
    oversized.write_bytes(b" " * (MAX_MANIFEST_BYTES + 1))
    with pytest.raises(ManifestError, match="read limit"):
        load(oversized)

    manifest = _manifest(tmp_path, "")
    symlink = tmp_path / "symlink.toml"
    symlink.symlink_to(manifest.path)
    symlink_dir = tmp_path / "linked-dir"
    symlink_dir.symlink_to(tmp_path, target_is_directory=True)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    for path in (symlink, symlink_dir / manifest.path.name, fifo, tmp_path):
        with pytest.raises(ManifestError):
            load(path)
