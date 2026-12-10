"""Exercise release planning through the normal Ozagia CLI entry point."""
import hashlib
import json
import subprocess

import pytest

from ozagia.cli import main


def test_repeated_unresolved_trials_recommend_research(tmp_path, capsys):
    history = tmp_path / "history.json"
    trials = [{"objective": "stable food supply", "intervention": intervention,
               "outcome": "unresolved", "evidence": f"report#{intervention}"}
              for intervention in ("walking", "recovery", "staffing")]
    flags = ["process", "plan", "--new", "--research-history", str(history), "--json"]
    history.write_text(json.dumps({"schema_version": 1, "trials": trials}), encoding="utf-8")
    assert main(flags) == 0
    plan = json.loads(capsys.readouterr().out)
    assert list(plan["research_recommendation"]["objectives"]["stable food supply"]) == ["recovery", "staffing", "walking"]
    assert [stage["id"] for stage in plan["stages"]] == ["question", "protocol", "baseline", "experiment", "review"]
    assert len(plan["research_history_source"]["digest"]) == 64
    history.write_text(json.dumps({"schema_version": 1, "trials": [*trials, {**trials[-1], "outcome": "resolved"}]}),
                       encoding="utf-8")
    assert main(flags) == 0
    assert "research_recommendation" not in json.loads(capsys.readouterr().out)
    assert main(["process", "plan", "--new", "--intent", "research", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cards"][0]["id"] == "development/research"


@pytest.mark.parametrize("provider", ["github-actions", "gitlab-ci"])
def test_platform_handoff_round_trip(tmp_path, capsys, provider):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "baseline"], check=True)
    assert main(["process", "export-handoff", "--root", str(tmp_path), "--provider", provider,
                 "--intent", "release"]) == 0
    exchange = json.loads(capsys.readouterr().out)
    assert exchange["advisory"] is True
    artifact = tmp_path / "handoff.json"
    artifact.write_text(json.dumps(exchange), encoding="utf-8")
    junit = tmp_path / "report.xml"
    junit.write_text('<testsuite><testcase name="example"><failure/></testcase></testsuite>', encoding="utf-8")
    receipt = tmp_path / "receipt.json"
    evidence = {key: exchange[key] for key in ("provider", "commit", "handoff_digest")}
    evidence.update(schema_version=1, kind="test", stage="check", run_id="123", conclusion="failed",
                    artifact_digest=hashlib.sha256(junit.read_bytes()).hexdigest())
    receipt.write_text(json.dumps(evidence), encoding="utf-8")
    release = tmp_path / "release.json"
    release.write_text(json.dumps({**evidence, "kind": "release", "stage": "build", "conclusion": "passed",
                                   "artifact_digest": "a" * 64}), encoding="utf-8")
    run = tmp_path / "run.json"
    native_run = ({"id": 123, "head_sha": exchange["commit"], "status": "completed", "conclusion": "failure"}
                  if provider == "github-actions" else {"id": 123, "sha": exchange["commit"], "status": "failed"})
    run.write_text(json.dumps(native_run), encoding="utf-8")
    flags = ["process", "import-results", "--handoff", str(artifact), "--receipt", str(receipt),
             "--receipt", str(release), "--junit", str(junit), "--native-run", str(run)]
    assert main(flags) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["native_runs"][0]["correlation"] == "commit-only"
    assert result["native_runs"][0]["reported_conclusion"] == "failed"
    assert result["receipts"][0]["reported_conclusion"] == "failed"
    assert result["receipts"][1]["artifact_digest"] == "a" * 64
    assert result["junit"][0]["receipt_match"] is True
    assert result["junit"][0]["counts"]["failed"] == 1
    assert result["independently_verified"] is False
    evidence["commit"] = "f" * 40
    receipt.write_text(json.dumps(evidence), encoding="utf-8")
    assert main(flags) == 2
    assert "does not match" in capsys.readouterr().err


def test_process_cli_is_advisory_and_preserves_runtime_commands(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert main(["process", "catalog", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)
    assert main(["process", "discover", "--root", str(tmp_path), "--json"]) == 0
    discovery = json.loads(capsys.readouterr().out)
    assert discovery["root"] == str(tmp_path)
    assert main(["process", "plan", "--root", str(tmp_path), "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["intent"] == "update"
    assert main(["process", "plan", "--new", "--", "touch", str(tmp_path / "unexpected")]) == 2
    assert "do not accept a command" in capsys.readouterr().err
    assert not (tmp_path / "unexpected").exists()
    assert main(["process", "list", "--root", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) is not None


def test_process_cli_rejects_ambiguous_selectors(tmp_path, capsys):
    assert main(["process", "plan", "--new", "--root", str(tmp_path)]) == 2
    assert "either --new or --root" in capsys.readouterr().err
    assert main(["process", "plan", "--new", "--organisation", "example"]) == 2
    assert "explicit --manifest" in capsys.readouterr().err


def test_discovery_does_not_evaluate_workflow(tmp_path, capsys):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    marker = tmp_path / "executed"
    (workflows / "release.yml").write_text(
        "name: Release\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
        f"    steps:\n      - run: touch '{marker}'\n", encoding="utf-8")
    assert main(["process", "discover", "--root", str(tmp_path), "--json"]) == 0
    discovery = json.loads(capsys.readouterr().out)
    assert any(row["path"] == ".github/workflows/release.yml" for row in discovery["observations"])
    assert not marker.exists()


def test_onboarding_and_federation_share_organisation_profile(tmp_path, capsys):
    manifest = tmp_path / "organisation.toml"
    manifest.write_text('''
schema_version = 1
[organisations.example]
profiles = ["engineering"]
[profiles.engineering.settings]
formatter = "ruff format"
[project_types.cli]
profiles = ["cli-smoke"]
[profiles.cli-smoke.settings]
smoke = "Install and check --help"
[teams.tools]
organisation = "example"
[projects.ledger]
organisation = "example"
project_type = "cli"
owner = "tools"
lifecycle = "planned"
''', encoding="utf-8")
    flags = ["--manifest", str(manifest), "--project", "ledger", "--json"]
    assert main(["process", "profile", *flags]) == 0
    profile = json.loads(capsys.readouterr().out)
    assert profile["effective"]["formatter"] == "ruff format"
    assert profile["effective"]["smoke"] == "Install and check --help"
    assert main(["federation", "organisation", *flags]) == 0
    assert json.loads(capsys.readouterr().out) == profile
    assert main(["process", "plan", "--new", *flags]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["organisation"] == profile
    assert not any(stage["id"] in {"tag", "publish", "deploy"} for stage in plan["stages"])


def test_hotfix_keeps_tag_ancestry_unverified(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "baseline"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "tag", "v1.4.2"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "hotfix",
                 "--release-line", "v1.4.2", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["hotfix"]["observed_tag"] == "v1.4.2"
    assert plan["hotfix"]["support_and_ancestry_verified"] is False
    assert any(stage["id"] == "forward-port" for stage in plan["stages"])


def test_existing_release_please_remains_version_authority(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "release-please-config.json").write_text('{"packages":{".":{}}}', encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "release-please-config.json"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "existing release workflow"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "release", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    version = next(stage for stage in plan["stages"] if stage["id"] == "version")
    assert version["disposition"] == "keep"
    assert version["authority_candidates"] == ["release-please"]


def test_process_interop_commands_are_read_only(tmp_path, capsys):
    before = tmp_path / "before.toml"
    after = tmp_path / "after.toml"
    for file, formatter in ((before, "ruff"), (after, "black")):
        file.write_text(f'''schema_version = 1
[projects.demo.settings]
formatter = "{formatter}"
''', encoding="utf-8")
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"apiVersion": "backstage.io/v1alpha1", "kind": "Component",
                                   "metadata": {"name": "demo"},
                                   "spec": {"type": "library", "owner": "group:tools",
                                            "lifecycle": "production"}}), encoding="utf-8")
    originals = {f: f.read_bytes() for f in (before, after, catalog)}
    assert main(["process", "import-backstage", str(catalog), "--json"]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert "component:default/demo" in json.dumps(imported)
    assert main(["process", "profile-diff", "--manifest", str(after), "--previous", str(before),
                 "--project", "demo", "--json"]) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["before"]["digest"] != comparison["after"]["digest"]
    formatter = next(item for item in comparison["changes"]["settings"] if item["key"] == "formatter")
    assert formatter["before"]["value"] == "ruff"
    assert formatter["after"]["value"] == "black"
    assert main(["process", "plan", "--new", "--backstage", str(catalog), "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["backstage"] == imported
    assert plan["organisation"] is None
    assert {f: f.read_bytes() for f in originals} == originals


def test_host_observation_does_not_satisfy_declared_requirement(tmp_path, capsys):
    manifest = tmp_path / "profile.toml"
    manifest.write_text('''schema_version = 1
[organisations.example]
policies = ["checks"]
[policies.checks]
organisation = "example"
gate = "check"
requirement = "CI must pass"
[projects.demo]
organisation = "example"
''', encoding="utf-8")
    flags = ["--manifest", str(manifest), "--project", "demo", "--json"]
    assert main(["process", "profile", *flags]) == 0
    profile = json.loads(capsys.readouterr().out)
    requirement = profile["requirements"][0]
    assert profile["host_enforcement"]["observations"][0]["status"] == "unknown"
    evidence = tmp_path / "rules.json"
    evidence.write_text(json.dumps({
        "schema_version": 1,
        "project": profile["selection"]["project"],
        "manifest_digest": profile["manifest"]["digest"],
        "observations": [{
            "policy": requirement["id"], "policy_digest": requirement["source"]["record_digest"],
            "target": "example/demo:refs/heads/main", "enforced": True,
            "observed_at": "2020-01-01T00:00:00Z", "expires_at": "2099-01-01T00:00:00Z",
        }],
    }), encoding="utf-8")
    assert main(["process", "plan", "--new", *flags, "--host-evidence", str(evidence)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["organisation"]["requirements"] == [requirement]
    assert result["host_enforcement"]["observations"][0]["targets"][0]["reported_enforced"] is True
    assert any(stage["id"] == "policy" for stage in result["stages"])


def test_release_plan_keeps_workflow_and_recommendation_separate(tmp_path, capsys):
    subprocess.run(["git", "init", "-qb", "main", str(tmp_path)], check=True)
    workflow = tmp_path / ".github/workflows/release.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text('''
on:
  push:
    tags: ["v*"]
jobs:
  build:
    runs-on: ubuntu-latest
  publish:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: |
          gh release create "v1" --notes "how to use the --draft option"
      - uses: softprops/action-gh-release@v2
        with:
          repository: example/distribution
          draft: false
          prerelease: true
''', encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "release workflow"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "release", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    observed = next(item for item in plan["observed_workflows"] if item["path"] == ".github/workflows/release.yml")
    assert observed["scope"] == "head"
    assert observed["triggers"][0]["filters"]["tags"] == ["v*"]
    assert {job["id"]: job["needs"] for job in observed["jobs"]} == {"build": [], "publish": ["build"]}
    assert plan["stage_dependencies"] == "advisory"
    assert "draft" not in {stage["id"] for stage in plan["stages"]}
    publish = next(stage for stage in plan["stages"] if stage["id"] == "publish")
    assert publish["disposition"] == "unknown"
    assert any(scope["destination"] == "example/distribution" and scope["channel"] == "prerelease"
               and scope["component"] is None for scope in publish["authority_scopes"])


def test_hotfix_resolves_local_maintenance_branch_without_switching(tmp_path, capsys):
    subprocess.run(["git", "init", "-qb", "main", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "--allow-empty", "-qm", "baseline"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "branch", "release/1.4"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "tag", "v1.4.2"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "hotfix", "--release-line",
                 "refs/heads/release/1.4", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["source"]["branch"] == "main"
    evidence = plan["source"]["release_line"]
    assert evidence["status"] == "resolved"
    assert evidence["ref"] == "refs/heads/release/1.4"
    assert evidence["commit"] == plan["source"]["head"]
    assert evidence["ancestry_status"] == "observed"
    assert evidence["reachable_tags"] == ["v1.4.2"]
    assert plan["hotfix"]["support_and_ancestry_verified"] is False
    assert subprocess.check_output(["git", "-C", str(tmp_path), "branch", "--show-current"], text=True).strip() == "main"


def test_release_component_does_not_inherit_sibling_tool(tmp_path, capsys):
    subprocess.run(["git", "init", "-qb", "main", str(tmp_path)], check=True)
    for path, body in (("packages/ui/.releaserc.json", "{}"), ("packages/cli/goreleaser.yml", "version: 2\n")):
        config = tmp_path / path
        config.parent.mkdir(parents=True)
        config.write_text(body, encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "independent components"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "release", "--component",
                 "packages/cli", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["component"] == "packages/cli"
    publish = next(stage for stage in plan["stages"] if stage["id"] == "publish")
    assert publish["authority_candidates"] == ["goreleaser"]
    assert publish["disposition"] == "unknown"


def test_npm_publish_config_identifies_package_registry_and_channel(tmp_path, capsys):
    subprocess.run(["git", "init", "-qb", "main", str(tmp_path)], check=True)
    package = tmp_path / "packages/ui/package.json"
    package.parent.mkdir(parents=True)
    package.write_text(json.dumps({"publishConfig": {"registry": "https://registry.npmjs.org/", "tag": "next"}}),
                       encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "explicit package publish config"], check=True)
    assert main(["process", "plan", "--root", str(tmp_path), "--intent", "release", "--component",
                 "packages/ui", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    publish = next(stage for stage in plan["stages"] if stage["id"] == "publish")
    assert publish["disposition"] == "keep"
    scope, = publish["authority_scopes"]
    assert (scope["tool"], scope["component"], scope["destination"], scope["channel"]) == (
        "npm", "packages/ui", "https://registry.npmjs.org", "next",
    )
    assert "external-readiness" in plan["confidence"]["conditions"]
