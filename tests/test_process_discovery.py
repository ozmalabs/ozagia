from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from ozagia.core.process_discovery import discover


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def _init(root: Path) -> None:
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "dev@example.org")
    _git(root, "config", "user.name", "Developer")


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(root: Path) -> str:
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "fixture")
    return _git(root, "rev-parse", "HEAD")


def _observations(report: dict, kind: str) -> list[dict]:
    return [item for item in report["observations"] if item["kind"] == kind]


def test_empty_and_unborn_repository(tmp_path):
    report = discover(tmp_path)
    assert report["root"] == str(tmp_path)
    assert report["source"] == {"head": None, "branch": None, "tags": [], "shallow": None}
    assert report["observations"] == []
    assert any("No Git metadata" in item for item in report["unknowns"])
    _init(tmp_path)
    report = discover(tmp_path)
    assert report["source"] == {"head": None, "branch": "main", "tags": [], "shallow": False}
    assert report["observations"] == []
    assert any("No HEAD commit" in item for item in report["unknowns"])


def test_python_release_head_and_worktree_are_separate(tmp_path):
    _init(tmp_path)
    manifest = '[project]\nversion = "1.2.0rc1"\n[build-system]\nbuild-backend = "hatchling.build"\n'
    _write(tmp_path, "pyproject.toml", manifest)
    _write(tmp_path, "CHANGELOG.md", "# Unreleased\n")
    _write(tmp_path, "docs/release.md", "# Release workflow\n")
    _write(tmp_path, "scripts/release/prepare.py", 'raise RuntimeError("should never be loaded")')
    _write(tmp_path, ".github/workflows/release.yml", "jobs:\n  release:\n    steps:\n      - run: prepare\n")
    _write(tmp_path, ".gitignore", "ignored/\n")
    head = _commit(tmp_path)
    _git(tmp_path, "tag", "v1.2.0rc1")
    _git(tmp_path, "tag", "other-line")
    _write(tmp_path, "pyproject.toml", manifest.replace("1.2.0rc1", "1.2.1.dev0"))
    _git(tmp_path, "add", "pyproject.toml")
    _git(tmp_path, "rm", "CHANGELOG.md")
    _write(tmp_path, "ignored/package.json", '{"version":"9.9.9"}')
    _write(tmp_path, "CONTRIBUTING.md", "# Local change\n")
    # Metadata queries must not invoke a repository-controlled fsmonitor.
    _git(tmp_path, "config", "core.fsmonitor", "touch FS_MONITOR_RAN")

    report = discover(tmp_path)
    assert json.loads(json.dumps(report)) == report == discover(tmp_path)
    assert report["source"] == {
        "head": head, "branch": "main", "tags": ["other-line", "v1.2.0rc1"], "shallow": False,
    }
    assert {(item["scope"], item["detail"]["version"]) for item in _observations(report, "version")} == {
        ("head", "1.2.0rc1"), ("working_tree", "1.2.1.dev0"),
    }
    assert _observations(report, "version")[0]["digest"] == hashlib.sha256(manifest.encode()).hexdigest()
    assert [item["path"] for item in _observations(report, "file_removed")] == ["CHANGELOG.md"]
    assert {(item["path"], item["scope"]) for item in _observations(report, "docs")} == {
        ("docs/release.md", "head"), ("CONTRIBUTING.md", "working_tree"),
    }
    assert any("hatchling.build" in item["detail"] for item in _observations(report, "build"))
    assert any(item["path"] == ".github/workflows/release.yml" for item in _observations(report, "release"))
    assert not (tmp_path / "FS_MONITOR_RAN").exists()


def test_ci_reuse_nested_includes_and_opaque_yaml(tmp_path):
    _init(tmp_path)
    _write(tmp_path, ".github/workflows/ci.yml", """jobs:
  local:
    uses: ./.github/workflows/shared.yml
  external:
    uses: org/project/.github/workflows/release.yml@72fce7b
  script:
    strategy:
      matrix: ${{ fromJSON(inputs.config) }}
    steps:
      - run: |
          uses: changesets/action@fake
      - uses: googleapis/release-please-action@v4
""")
    _write(tmp_path, ".github/workflows/shared.yml", '"on": [workflow_call]\njobs: {}\n')
    _write(tmp_path, ".gitlab-ci.yml", """include:
- local: /ci/common.yml
- project: org/ci
  ref: c2ca1a3
  file: /other.yml
- component: gitlab.example.org/team/pipelines/build@1.2.3
- remote: https://example.org/include.yml?token=private-value
- local: ../outside.yml
""")
    _write(tmp_path, "ci/common.yml", "include: ./ci/nested.yml\n")
    _write(tmp_path, "ci/nested.yml", "include:\n  - !unexpected /etc/passwd\njob:\n  script: *explode\n")
    _commit(tmp_path)

    report = discover(tmp_path)
    ci = _observations(report, "ci")
    assert {(item["path"], item.get("line")) for item in ci} >= {
        (".github/workflows/ci.yml", 3), (".github/workflows/ci.yml", 5),
        (".github/workflows/shared.yml", 1), ("ci/common.yml", 1), ("ci/nested.yml", 1),
    }
    assert {item["detail"]["tool"] for item in _observations(report, "release_tool")} == {"release-please"}
    assert any("c2ca1a3" in str(item["detail"]) for item in ci)
    assert any(item.get("line") == 8 and item["detail"] == {
        "matrix": True, "summary": "GitHub Actions matrix declaration",
    } for item in ci)
    assert "private-value" not in json.dumps(report)
    assert any("External reusable workflow" in item for item in report["unknowns"])
    assert any("External GitLab CI include" in item for item in report["unknowns"])
    assert any("opaque" in item and "ci/nested.yml" in item for item in report["unknowns"])


def test_draft_command_marker_can_span_literal_continuations(tmp_path):
    _write(tmp_path, ".github/workflows/release.yml", '''jobs:
  release:
    steps:
      - run: |
          gh release create "$TAG" out/* \\
            --draft --title "$TAG"
      - run: |
          gh release create "$TAG"
          echo --draft
      - name: |
          gh release create "$TAG" --draft
''')
    _write(tmp_path, "tests/fixtures/sample/Dockerfile", "FROM python:3.13")
    report = discover(tmp_path)
    drafts = [item for item in _observations(report, "release") if "GitHub draft release" in item["detail"]]
    assert [(item["path"], item["line"]) for item in drafts] == [(".github/workflows/release.yml", 5)]
    assert not _observations(report, "build")


def test_workflow_triggers_and_job_dependencies_have_source_scopes(tmp_path):
    _init(tmp_path)
    path = ".github/workflows/release.yml"
    text = '''"on":
  push:
    tags: ["v*"]
    branches:
    - 'release/**'
  workflow_dispatch:
    inputs:
      workflow_call: {}
jobs:
  test:
    runs-on: ubuntu-latest
  build:
    needs: test
    steps:
    - uses: actions/upload-artifact@v4
  release:
    if: ${{ github.ref_type == 'tag' }}
    needs:
      - test
      - 'build'
    steps:
      - name: Draft release
        run: gh release create "$TAG" --draft
'''
    _write(tmp_path, path, text)
    _commit(tmp_path)
    _write(tmp_path, path, text.replace('"v*"', '"preview-*"'))
    baseline, overlay = discover(tmp_path)["workflows"]
    assert (baseline["path"], baseline["provider"], baseline["scope"], overlay["scope"]) == (
        path, "GitHub Actions", "head", "working_tree",
    )
    assert baseline["digest"] == hashlib.sha256(text.encode()).hexdigest()
    assert baseline["triggers"] == [
        {"event": "push", "line": 2, "filters": {"tags": ["v*"], "branches": ["release/**"]}},
        {"event": "workflow_dispatch", "line": 6, "filters": {}},
    ]
    assert overlay["triggers"][0]["filters"]["tags"] == ["preview-*"]
    jobs = {job["id"]: job for job in baseline["jobs"]}
    assert jobs["build"]["needs"] == ["test"]
    assert jobs["build"]["actions"][0]["ref"] == "actions/upload-artifact@v4"
    assert jobs["release"]["needs"] == ["test", "build"]
    assert jobs["release"]["ref_type"] == "tag"
    assert jobs["release"]["draft"] is True


def test_quoted_release_notes_and_opaque_values_are_not_draft_markers(tmp_path):
    _write(tmp_path, ".github/workflows/release.yml", '''jobs:
  notes:
    steps:
      - run: gh release create "$TAG" --notes "prepare # keep --draft off"
      - run: 'gh release create "$TAG" --notes "has --draft"'
      - run: gh release create "$TAG" --notes --draft
      - run: gh release create "$TAG" # --draft
      - run: gh release create "$TAG" -- --draft
      - run: gh release create "$TAG" --draft --draft=false
      - run: gh release create "$TAG" --draft --draft="$INPUT"
      - run: gh release create "$TAG" --draft '--draft=false'
      - run: |
          gh release create "$TAG" --notes 'text with --draft' \\
            --title "--draft"
      - run: |
          cat <<'NOTES'
          gh release create "$TAG" --draft
          NOTES
  action:
    steps:
      - uses: softprops/action-gh-release@v2
        with:
          body: 'Notes containing draft: true'
          draft: ${{ inputs.draft }}
      - uses: softprops/action-gh-release@v2
        with:
          draft: true
          repository: org/project
          prerelease: true
''')
    report = discover(tmp_path)
    notes, action = report["workflows"][0]["jobs"]
    assert notes["draft"] is False
    assert action["draft"] is True
    assert action["draft_line"] == 25
    assert [item["detail"] for item in _observations(report, "release") if isinstance(item["detail"], dict)] == [{
        "summary": "GitHub release or publishing action: softprops/action-gh-release@v2",
        "stage": "draft", "destination": "org/project", "channel": "prerelease",
    }]


def test_resolve_exact_local_ref_and_only_reachable_tags(tmp_path):
    _init(tmp_path)
    _write(tmp_path, "VERSION", "1.2.0")
    first = _commit(tmp_path)
    _git(tmp_path, "tag", "-a", "v1.2.0", "-m", "annotated")
    _git(tmp_path, "branch", "release/1.2")
    _write(tmp_path, "VERSION", "1.3.0")
    head = _commit(tmp_path)
    _git(tmp_path, "tag", "v1.3.0")
    _git(tmp_path, "update-ref", "refs/remotes/origin/release/1.2", head)

    report = discover(tmp_path, release_line="release/1.2")
    assert report["source"]["release_line"] == {
        "requested": "release/1.2", "status": "resolved", "ref": "refs/heads/release/1.2",
        "kind": "branch", "commit": first, "reachable_tags": ["v1.2.0"], "ancestry_status": "observed",
    }
    assert report["source"]["head"] == head
    assert _git(tmp_path, "branch", "--show-current") == "main"
    assert (tmp_path / "VERSION").read_text() == "1.3.0"
    assert discover(tmp_path, release_line="release")["source"]["release_line"]["status"] == "not_found"
    assert discover(tmp_path, release_line="refs/remotes/origin/release/1.2")["source"]["release_line"]["status"] == "invalid"
    assert discover(tmp_path, release_line="main~1")["source"]["release_line"]["status"] == "invalid"
    _git(tmp_path, "tag", "release/1.2")
    ambiguous = discover(tmp_path, release_line="release/1.2")["source"]["release_line"]
    assert ambiguous["status"] == "ambiguous"
    assert ambiguous["matches"] == ["refs/heads/release/1.2", "refs/tags/release/1.2"]
    tag = discover(tmp_path, release_line="refs/tags/release/1.2")["source"]["release_line"]
    assert (tag["status"], tag["kind"], tag["commit"]) == ("resolved", "tag", head)


def test_release_please_packages_and_explicit_publish_endpoint(tmp_path):
    _write(tmp_path, "release-please-config.json", '{"packages": {".": {}, "packages/lib": {}, "../out": {}}}')
    _write(tmp_path, ".github/workflows/release.yml", '''jobs:
  publish:
    steps:
      - uses: pypa/gh-action-pypi-publish@v1
        with:
          repository-url: https://test.pypi.org/legacy/
      - uses: pypa/gh-action-pypi-publish@v1
''')
    report = discover(tmp_path)
    assert {item["detail"].get("component") for item in _observations(report, "release_tool")} == {
        None, ".", "packages/lib",
    }
    publication = [item["detail"] for item in _observations(report, "release") if isinstance(item["detail"], dict)]
    assert [(item["stage"], item["destination"], item["channel"]) for item in publication] == [
        ("publish", "testpypi", None), ("publish", None, None),
    ]


def test_node_workspaces_and_release_tools(tmp_path):
    _write(tmp_path, "package.json", json.dumps({
        "private": True, "workspaces": ["packages/*"],
        "devDependencies": {"@changesets/cli": "2.29.0", "semantic-release": "24.0.0"},
        "scripts": {"release": "touch COMMAND_RAN"},
    }))
    _write(tmp_path, "packages/lib/package.json", '{"version": "2.0.0-beta.1"}')
    _write(tmp_path, ".changeset/config.json", '{}')
    _write(tmp_path, ".changeset/bright-fox.md", '---\n"lib": patch\n---\n')
    _write(tmp_path, "pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
    _write(tmp_path, ".release-please-manifest.json", '{"packages/lib": "1.0.1"}')
    _write(tmp_path, ".releaserc.json", '{"branches": ["main", "1.x"], "plugins": [["custom-plugin", {}]]}')
    _write(tmp_path, "release.config.cjs", 'require("child_process").execSync("touch CONFIG_RAN");')
    _write(tmp_path, ".goreleaser.yml", "before:\n  hooks:\n    - touch HOOK_RAN\n")

    report = discover(tmp_path)
    assert {item["detail"]["tool"] for item in _observations(report, "release_tool")} == {
        "changesets", "release-please", "semantic-release", "goreleaser",
    }
    assert {item["detail"]["version"] for item in _observations(report, "version")} == {"2.0.0-beta.1", "1.0.1"}
    assert _observations(report, "lockfile")[0]["path"] == "pnpm-lock.yaml"
    assert _observations(report, "changelog")[0]["path"] == ".changeset/bright-fox.md"
    assert any("custom-plugin" in item["detail"]["summary"] for item in _observations(report, "release_tool"))
    assert any("Non-JSON semantic-release" in item for item in report["unknowns"])
    assert any("GoReleaser hooks" in item for item in report["unknowns"])
    assert not list(tmp_path.glob("*_RAN"))


def test_npm_publish_config_is_scoped_and_does_not_disclose_unvetted_registries(tmp_path):
    _write(tmp_path, "package.json", '{"publishConfig": {"registry":"https://registry.npmjs.org/", "tag":"next"}}')
    _write(tmp_path, "packages/lib/package.json", json.dumps({
        "publishConfig": {"registry": "https://user:secret@registry.npmjs.org", "tag": "${DIST_TAG}"},
    }))
    _write(tmp_path, "packages/private/package.json", '{"private":true,"publishConfig":{"tag":"latest"}}')
    report = discover(tmp_path)
    details = [item["detail"] for item in _observations(report, "release")]
    assert [(item["tool"], item["stage"], item["component"], item["destination"], item["channel"])
            for item in details] == [
        ("npm", "publish", ".", "https://registry.npmjs.org", "next"),
        ("npm", "publish", "packages/lib", None, None),
    ]
    assert "user:secret" not in json.dumps(report)


def test_symlinks_special_files_and_byte_limits(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init(repo)
    _write(tmp_path, "outside/package.json", '{"version": "9.9.9"}')
    (repo / "package.json").symlink_to(tmp_path / "outside/package.json")
    _write(repo, "nested/package.json", '{"version": "1.0.0"}')
    _write(repo, "README.md", "x" * 300_000)
    _commit(repo)
    (repo / "nested/package.json").unlink()
    (repo / "nested").rmdir()
    (repo / "nested").symlink_to(tmp_path / "outside", target_is_directory=True)
    # A FIFO cannot be read even if its path appeared in the Git index.
    _write(repo, "VERSION", "1.0.0")
    _git(repo, "add", "VERSION")
    (repo / "VERSION").unlink()
    os.mkfifo(repo / "VERSION")

    report = discover(repo)
    assert {item["detail"]["version"] for item in _observations(report, "version")} == {"1.0.0"}
    assert not _observations(report, "docs")
    assert any("README.md (head)" in item and "exceeds" in item for item in report["unknowns"])
    assert any("VERSION (working_tree)" in item for item in report["unknowns"])
    assert any("nested/package.json (working_tree)" in item for item in report["unknowns"])


def test_shallow_detached_checkout(tmp_path):
    _init(tmp_path)
    _write(tmp_path, "VERSION", "1.2.0")
    _commit(tmp_path)
    _git(tmp_path, "tag", "v1.2.0")
    _write(tmp_path, "VERSION", "1.3.0.dev0")
    head = _commit(tmp_path)
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "--quiet", "--depth=1", tmp_path.as_uri(), str(clone))
    _git(clone, "checkout", "-q", "--detach")
    report = discover(clone)
    assert report["source"] == {"head": head, "branch": None, "tags": [], "shallow": True}
    assert any("Shallow checkout" in item for item in report["unknowns"])
