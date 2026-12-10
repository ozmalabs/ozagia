import json

import pytest

from ozagia.core.process_planner import catalog, plan


def observation(kind, path, detail, scope="head"):
    return {"kind": kind, "path": path, "detail": detail, "scope": scope}


def inventory(*observations, tags=(), branch="main"):
    return {"root": "/example", "source": {"head": "abc", "branch": branch, "tags": list(tags)},
            "observations": list(observations), "unknowns": []}


def stages(result):
    seen = {}
    for stage in result["stages"]:
        assert stage["id"] not in seen and set(stage["depends_on"]) <= seen.keys()
        seen[stage["id"]] = stage
    return seen


def test_catalog_is_versioned_and_fresh():
    library = catalog()
    assert len(library["digest"]) == 64
    cards = {card["id"]: card for card in library["cards"]}
    assert "development/update" in cards
    for card in cards.values():
        assert card["version"] >= 1 and card["schema_version"] == library["schema_version"]
        assert set(card["requires"]) <= cards.keys()
    library["cards"].clear()
    assert catalog()["cards"]


def test_personal_update_is_minimal_and_json_compatible():
    result = plan()
    assert result == plan({}) == json.loads(json.dumps(result))
    assert list(stages(result)) == ["change", "check", "review"]
    assert stages(result)["check"]["disposition"] == "suggest"


def test_release_retains_native_tools_and_version_conventions():
    discovery = inventory(
        observation("version", "pyproject.toml", {"version": "1.2.0rc1"}),
        observation("release_tool", "release-please-config.json", {"tool": "release-please", "component": "."}),
        observation("build", "pyproject.toml", "Python build backend: hatchling"),
        observation("ci", ".github/workflows/check.yml", "GitHub Actions"),
        observation("release", ".github/workflows/release.yml",
                    "GitHub release or publishing action: pypa/gh-action-pypi-publish@sha"),
    )
    result = plan(discovery, intent="release")
    assert plan(discovery, intent="release") == json.loads(json.dumps(result))
    by_stage = stages(result)
    assert by_stage["version"]["authority_candidates"] == ["release-please"]
    assert "PEP 440" in by_stage["version"]["summary"]
    assert "wheel and sdist" in by_stage["smoke"]["summary"]
    assert by_stage["version"]["disposition"] == by_stage["build"]["disposition"] == "keep"
    assert by_stage["publish"]["disposition"] == "unknown"
    assert by_stage["publish"]["authority_candidates"] == []
    assert result["confidence"]["level"] == "conditional"


def test_release_draft_does_not_establish_publication():
    discovery = inventory(observation("release", ".github/workflows/release.yml",
                                      "GitHub draft release command marker (gh release create --draft)"))
    result = plan(discovery, intent="release")
    by_stage = stages(result)
    assert "distribution/github-draft" in {card["id"] for card in result["cards"]}
    assert by_stage["draft"]["disposition"] == "keep"
    assert by_stage["publish"]["disposition"] == "unknown"
    assert by_stage["publish"]["depends_on"] == ["review"]


def test_observed_workflow_keeps_native_triggers_and_job_dependencies():
    observed = [{"path": ".github/workflows/release.yml", "scope": "head",
                 "triggers": {"push": {"tags": ["v*"]}},
                 "jobs": [{"id": "build", "needs": []}, {"id": "draft", "needs": ["build"]}]}]
    result = plan({**inventory(tags=("v1.0.0",)), "workflows": observed}, intent="release")
    assert result["observed_workflows"] == observed
    assert result["observed_workflows"] is not observed
    assert result["stage_dependencies"] == "advisory"
    assert "review" not in stages(result)["tag"]["depends_on"]


def test_draft_prose_is_not_a_structured_release_signal():
    discovery = inventory(observation("release", ".github/workflows/release.yml",
                                      'Release notes mention "draft: true".'))
    assert "draft" not in stages(plan(discovery, intent="release"))


def test_notes_configuration_does_not_imply_publishing():
    result = plan(inventory(observation("release", ".github/release.yml", "GitHub release notes configuration")),
                  intent="release")
    assert stages(result)["notes"]["disposition"] == "keep"
    assert "publish" not in stages(result)


def test_release_drafter_action_and_generic_job_name_only_support_notes():
    action = observation("release", ".github/workflows/release-drafter.yml",
                         "GitHub release or publishing action: release-drafter/release-drafter@v6")
    job = observation("release", action["path"], "GitHub Actions job ID suggests release activity: release-drafter")
    config = observation("release", ".github/release-drafter.yml", "Release Drafter configuration")
    result = stages(plan(inventory(action, job, config), intent="release"))
    assert result["notes"]["evidence"] == [action, config]
    assert "draft" not in result and "publish" not in result


def test_conflicts_are_local_and_scoped_to_a_package():
    versions = [observation("version", f"{package}/package.json", {"version": version})
                for package, version in (("a", "1.2.0"), ("b", "2.0.0"))]
    assert stages(plan(inventory(*versions), intent="release"))["version"]["disposition"] == "keep"
    versions.append(observation("version", "a/VERSION", {"version": "3.0.0"}))
    assert stages(plan(inventory(*versions), intent="release"))["version"]["disposition"] == "unknown"
    tools = [observation("release_tool", path, {"tool": tool}) for path, tool in
             ((".changeset/config.json", "changesets"), (".releaserc", "semantic-release"))]
    result = stages(plan(inventory(*tools), intent="release"))
    assert result["version"]["disposition"] == "unknown"
    assert result["version"]["authority_candidates"] == ["changesets", "semantic-release"]
    assert result["publish"]["authority_candidates"] == ["semantic-release"]
    assert result["publish"]["disposition"] == "unknown"

    tools = [observation("release_tool", path, {"tool": tool}) for path, tool in
             (("packages/a/.changeset/config.json", "changesets"), ("packages/b/.releaserc", "semantic-release"))]
    result = stages(plan(inventory(*tools), intent="release"))
    assert result["version"]["disposition"] == "keep"
    assert {scope["component"] for scope in result["version"]["authority_scopes"]} == {"packages/a", "packages/b"}


def test_publication_authority_respects_component_destination_and_channel():
    def candidate(tool, component, destination, channel):
        return observation("release_tool", ".github/workflows/release.yml", {
            "tool": tool, "component": component, "destination": destination, "channel": channel,
            "stage": "publish",
        })

    npm = candidate("semantic-release", "packages/js", "npm", "latest")
    go = candidate("goreleaser", "packages/go", "npm", "latest")
    preview = candidate("goreleaser", "packages/js", "npm", "preview")
    alternate = candidate("goreleaser", "packages/js", "internal-npm", "latest")
    generic = observation("release", ".github/workflows/release.yml", {
        "stage": "publish", "tool": "other-publisher",
    })
    discovery = inventory(npm, go, preview, alternate, generic)
    result = plan(discovery, intent="release")
    publish = stages(result)["publish"]
    assert publish["disposition"] == "keep"
    assert publish["authority_scopes"][-1]["scope_status"] == "unknown"
    assert "Some publish authority candidates have unresolved scope." in result["unknowns"]
    selected = plan(discovery, intent="release", component="packages/go")
    assert selected["observations"] == discovery["observations"]
    assert stages(selected)["publish"]["evidence"] == [go, generic]

    competing = candidate("goreleaser", "packages/js", "npm", "latest")
    publish = stages(plan(inventory(npm, competing), intent="release"))["publish"]
    assert publish["disposition"] == "unknown"
    assert "same scope" in publish["summary"]


def test_release_authority_is_committed_and_update_honors_removal():
    discovery = inventory(
        observation("ci", "pipeline.yml", "Existing checks"),
        observation("file_removed", "pipeline.yml", "Removed", "working_tree"),
        observation("version", "pyproject.toml", {"version": "1.0.0"}),
        observation("version", "pyproject.toml", {"version": "2.0.0"}, "working_tree"),
        observation("release_tool", ".releaserc", {"tool": "semantic-release"}, "working_tree"),
    )
    release = plan(discovery, intent="release")
    by_stage = stages(release)
    assert by_stage["check"]["disposition"] == by_stage["version"]["disposition"] == "keep"
    assert [item["detail"]["version"] for item in by_stage["version"]["evidence"]] == ["1.0.0"]
    assert "publish" not in by_stage and release["unknowns"]
    update = stages(plan(discovery))
    assert update["check"]["disposition"] == "suggest"
    assert "build-only" in update["check"]["summary"]


def test_hotfix_keeps_source_selection_conditional_and_requires_forward_port_decision():
    discovery = inventory(tags=("v1.4.2", "v2.1.0"), branch="main")
    result = plan(discovery, intent="hotfix", release_line="v1.4.2")
    assert result["hotfix"]["observed_tag"] == "v1.4.2"
    assert result["hotfix"]["candidate_patch_version"] == "1.4.3"
    assert not result["hotfix"]["support_and_ancestry_verified"]
    assert stages(result)["source"]["disposition"] == "unknown"
    assert "forward-port" in stages(result)
    assert plan(discovery, intent="hotfix", release_line="1.4")["hotfix"]["candidate_tags"] == ["v1.4.2"]
    assert plan(discovery, intent="hotfix")["hotfix"]["requested"] is None


def test_hotfix_consumes_exact_local_ref_and_ancestry_observation():
    discovery = inventory(tags=("v1.4.2",), branch="main")
    local = {"requested": "maint/1.4", "status": "resolved", "ref": "refs/heads/maint/1.4",
             "kind": "branch", "commit": "def", "reachable_tags": ["v1.4.2"], "ancestry_status": "observed"}
    discovery["source"]["release_line"] = local
    result = plan(discovery, intent="hotfix")
    assert result["hotfix"]["requested"] == "maint/1.4"
    assert result["hotfix"]["observed_checkout_branch"] is None
    assert result["hotfix"]["local_evidence"] == local
    assert not result["hotfix"]["support_and_ancestry_verified"]
    source = stages(result)["source"]
    assert source["evidence"][0]["detail"] == local
    assert source["disposition"] == "unknown"
    assert "refs/heads/maint/1.4" in source["summary"]

    discovery["source"]["release_line"] = {"requested": "v1.4.2", "status": "ambiguous",
                                          "matches": ["refs/heads/v1.4.2", "refs/tags/v1.4.2"]}
    ambiguous = plan(discovery, intent="hotfix")["hotfix"]
    assert ambiguous["ambiguous_ref"]
    assert ambiguous["observed_tag"] is None
    assert ambiguous["candidate_patch_version"] is None


def test_organisation_recommendations_and_required_policy_remain_separate():
    org = {
        "selection": {"project_type": "cli"}, "effective": {"ci": "GitHub Actions", "publisher": "registry"},
        "provenance": {"ci": {"source": {"profile": "cli"}}},
        "requirements": [{"id": "check-gate", "gate": "check", "status": "requirement"},
                         {"id": "digest", "gate": "build", "scope": "release", "status": "requirement"},
                         {"id": "promotion", "gate": "deploy", "status": "not_applicable"}],
        "conflicts": [{"resolved": True}],
    }
    onboarding = plan(None, organisation=org)
    assert onboarding["organisation"] == org and onboarding["root"] is None
    assert [item["key"] for item in onboarding["recommendations"]] == ["ci"]
    assert onboarding["recommendations"][0]["provenance"] == org["provenance"]["ci"]
    assert [item["id"] for item in stages(onboarding)["policy"]["requirements"]] == ["check-gate"]
    existing = plan(inventory(observation("ci", ".gitlab-ci.yml", "GitLab CI")), organisation=org)
    assert existing["recommendations"][0]["disposition"] == "keep"
    assert stages(existing)["check"]["evidence"][0]["detail"] == "GitLab CI"


def test_optional_profile_removal_preserves_dependencies_and_observed_notes():
    org = {"provenance": {"stages": {"notes": {"status": "removed"}}}}
    assert "notes" not in stages(plan(None, organisation=org, intent="release"))
    discovery = inventory(observation("changelog", "CHANGELOG.md", "Changelog file"))
    assert stages(plan(discovery, organisation=org, intent="release"))["notes"]["disposition"] == "keep"


def test_profile_stages_apply_by_id_and_service_recovery_precedes_deployment():
    origin = {"source": {"locator": "profiles.service.settings.stages.check"}}
    org = {"selection": {"project_type": "web-service"},
           "effective": {"stages": {"check": "required tests", "publish": "unverified registry"}},
           "provenance": {"stages": {"check": origin}}}
    result = plan(None, organisation=org, intent="release")
    assert [item["key"] for item in result["recommendations"]] == ["stages.check"]
    assert result["recommendations"][0]["provenance"] == origin
    assert stages(result)["deploy"]["depends_on"] == ["recover"]
    assert "publish" not in stages(result)


@pytest.mark.parametrize("kwargs", [{"intent": "deploy"}, {"release_line": "v1.4.2"}])
def test_invalid_request(kwargs):
    with pytest.raises(ValueError):
        plan(**kwargs)
