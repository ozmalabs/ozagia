"""Read-only inventory of local development and release process evidence.

``discover`` returns a JSON-compatible dict with an absolute ``root``, Git
``source`` (``head``, ``branch``, local ``tags``, and ``shallow``),
``observations``, ``workflows`` and ``unknowns``. Observations use a repository-relative
``path``, stable ``kind`` and human-readable ``detail``. Each also has a
``scope`` (``head`` or ``working_tree``), a SHA-256 ``digest`` of the inspected
bytes, and optionally a 1-based ``line``. A ``file_removed`` observation has
no digest. Unchanged working-tree evidence is represented by its HEAD record;
working-tree observations describe additions or changes, including staged edits.
``release_tool``, literal ``version``, and CI matrix details are mappings with
a ``summary`` and a ``tool``, ``version``, or ``matrix`` key respectively.
Other details are strings.
Workflow records separate literal GitHub triggers and job dependencies from
general observations. Optional ``source.release_line`` reports an exact local
ref and its locally reachable tags, without assessing maintenance support.

Git refs and live files are sampled, not locked together in an atomic snapshot.
YAML evidence is a conservative scan for literal declarations; it does not
validate YAML, expand templates, resolve includes remotely, or infer effects.
"""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import selectors
import shlex
import subprocess
import time
import tomllib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .bounded_read import read_bytes

_MAX_FILE_BYTES = 128 * 1024
_MAX_FILES = 96  # Per source
_MAX_GIT_BYTES = 4 * 1024 * 1024
_MAX_TAGS = 256
_MAX_WALK_ENTRIES = 4096
_MAX_DEPTH = 8
_MAX_LOCATORS = 32  # Per file
_GIT_SECONDS = 2
_TOTAL_GIT_SECONDS = 10

_MANIFESTS = {"pyproject.toml", "setup.cfg", "package.json"}
_LOCKFILES = {
    "uv.lock", "poetry.lock", "pdm.lock", "pipfile.lock", "package-lock.json",
    "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
}
_BUILD_FILES = {
    "makefile", "gnumakefile", "justfile", "taskfile.yml", "taskfile.yaml", "cmakelists.txt",
    "dockerfile", "containerfile", "setup.py", "tox.ini", "noxfile.py", "go.mod", "cargo.toml",
    "requirements.txt", "pipfile", "pnpm-workspace.yaml", "lerna.json",
}
_CI = {
    "Jenkinsfile": "Jenkins", ".circleci/config.yml": "CircleCI",
    ".travis.yml": "Travis CI", "azure-pipelines.yml": "Azure Pipelines",
    "bitbucket-pipelines.yml": "Bitbucket Pipelines", ".drone.yml": "Drone CI",
    ".woodpecker.yml": "Woodpecker CI", "buildspec.yml": "AWS CodeBuild",
}
_RELEASE_DEPS = {"@changesets/cli": "Changesets", "semantic-release": "semantic-release"}
_RELEASE_ACTIONS = {
    "changesets/action": "Changesets",
    "googleapis/release-please-action": "Release Please",
    "goreleaser/goreleaser-action": "GoReleaser",
    "cycjimmy/semantic-release-action": "semantic-release",
}
_TOOL_IDS = {"Changesets": "changesets", "Release Please": "release-please",
             "semantic-release": "semantic-release", "GoReleaser": "goreleaser"}
_DOC = re.compile(r"(?:readme|contributing|releasing|agents|release|build|development)(?:\.(?:md|rst|txt|adoc))?$", re.I)
_CHANGELOG = re.compile(r"(?:changelog|changes|history|news)(?:\.(?:md|rst|txt|adoc))?$", re.I)
_YAML = {".yaml", ".yml"}
_SKIP = {".git", ".ozagia", "node_modules", ".venv", "venv", "__pycache__"}


def _git(root: Path, deadline: float, *args: str, limit: int = _MAX_GIT_BYTES) -> bytes | None:
    """Run only fixed local Git queries with bounded wall time and stdout."""
    deadline = min(deadline, time.monotonic() + _GIT_SECONDS)
    if deadline <= time.monotonic():
        return None
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C",
    )
    command = [
        "git", "--no-pager", "--no-replace-objects", "-C", str(root),
        "-c", "core.fsmonitor=false", *args,
    ]
    try:
        with subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc, selectors.DefaultSelector() as ready:
            assert proc.stdout is not None
            ready.register(proc.stdout, selectors.EVENT_READ)
            data = bytearray()
            try:
                while (remaining := deadline - time.monotonic()) > 0 and ready.select(remaining):
                    chunk = os.read(proc.stdout.fileno(), min(65536, limit + 1 - len(data)))
                    if not chunk:
                        return bytes(data) if proc.wait(timeout=max(0, remaining)) == 0 else None
                    data.extend(chunk)
                    if len(data) > limit:
                        break
            finally:
                if proc.returncode is None:
                    proc.kill()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _git_source(root: Path, deadline: float, unknowns: list[str]) -> tuple[dict, bool]:
    source: dict[str, Any] = {"head": None, "branch": None, "tags": [], "shallow": None}
    if _git(root, deadline, "rev-parse", "--show-prefix", limit=4096) != b"\n":
        unknowns.append("No Git metadata available at the supplied repository root.")
        return source, False
    for key, args in (
        ("head", ("rev-parse", "--verify", "HEAD")),
        ("branch", ("symbolic-ref", "--quiet", "--short", "HEAD")),
        ("shallow", ("rev-parse", "--is-shallow-repository")),
    ):
        value = _git(root, deadline, *args, limit=4096)
        if value:
            source[key] = value.decode("utf-8", "replace").rstrip("\n")
    if source["head"] is None:
        unknowns.append("No HEAD commit available; there is no committed baseline to compare.")
    source["shallow"] = {"true": True, "false": False}.get(source["shallow"])
    if source["shallow"]:
        unknowns.append("Shallow checkout: local history and tags may be incomplete.")
    refs = _git(root, deadline, "for-each-ref", "--sort=refname", f"--count={_MAX_TAGS + 1}",
                "--format=%(refname:strip=2)", "refs/tags", limit=256 * 1024)
    if refs is None:
        unknowns.append("Local tags unavailable or exceed the Git output limit.")
    else:
        tags = refs.decode("utf-8", "replace").splitlines()
        source["tags"] = tags[:_MAX_TAGS]
        if len(tags) > _MAX_TAGS:
            unknowns.append(f"Local tag inventory is limited to {_MAX_TAGS} tags.")
    return source, True


def _release_line(root: Path, deadline: float, requested: str, is_repo: bool, shallow: bool | None) -> dict:
    result: dict[str, Any] = {
        "requested": requested, "status": "unavailable", "ref": None, "kind": None,
        "commit": None, "reachable_tags": [], "ancestry_status": "unavailable",
    }
    if not is_repo:
        return result
    prefixes = {"refs/heads/": "branch", "refs/tags/": "tag"}
    if requested.startswith("refs/"):
        candidates = [requested] if requested.startswith(tuple(prefixes)) else []
    else:
        candidates = [prefix + requested for prefix in prefixes]
    if (not candidates or len(requested) > 1024 or "\x00" in requested
            or _git(root, deadline, "check-ref-format", candidates[0], limit=0) is None):
        result["status"] = "invalid"
        return result
    refs = _git(root, deadline, "for-each-ref", "--format=%(refname)%09%(objectname)", *candidates)
    if refs is None:
        return result
    matches = []
    for row in refs.splitlines():
        name, oid = row.split(b"\t", 1)
        if os.fsdecode(name) in candidates:
            matches.append((os.fsdecode(name), oid.decode("ascii")))
    if not matches:
        result["status"] = "not_found"
        return result
    if len(matches) > 1:
        result.update(status="ambiguous", matches=[name for name, _ in matches])
        return result
    ref, oid = matches[0]
    commit = _git(root, deadline, "rev-parse", "--verify", "--end-of-options", f"{oid}^{{commit}}", limit=128)
    kind = "branch" if ref.startswith("refs/heads/") else "tag"
    result.update(ref=ref, kind=kind)
    if commit is None:
        result["status"] = "unavailable"
        return result
    commit_id = commit.decode("ascii").strip()
    result.update(status="resolved", commit=commit_id)
    tags = _git(root, deadline, "for-each-ref", "--merged", commit_id, "--sort=refname",
                f"--count={_MAX_TAGS + 1}", "--format=%(refname:strip=2)", "refs/tags", limit=256 * 1024)
    if tags is not None:
        reachable = os.fsdecode(tags).splitlines()
        result["reachable_tags"] = reachable[:_MAX_TAGS]
        result["ancestry_status"] = "partial" if shallow is not False or len(reachable) > _MAX_TAGS else "observed"
    return result


def _git_paths(
    root: Path, head: str | None, deadline: float, unknowns: list[str],
) -> tuple[dict[str, str | None], set[str] | None]:
    committed: dict[str, str | None] = {}
    if head:
        tree = _git(root, deadline, "ls-tree", "-r", "-z", head)
        if tree is None:
            unknowns.append("HEAD file inventory unavailable or exceeds the Git output limit.")
        else:
            for record in tree.split(b"\0")[:-1]:
                metadata, name = record.split(b"\t", 1)
                mode, _, oid = metadata.split()
                committed[os.fsdecode(name)] = oid.decode() if mode.startswith(b"100") else None
    visible = _git(root, deadline, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if visible is None:
        unknowns.append("Working-tree file inventory unavailable or exceeds the Git output limit.")
        return committed, None
    # HEAD paths still matter if a tracked file has been staged for removal.
    return committed, set(os.fsdecode(visible).split("\0")[:-1]) | committed.keys()


def _walk(root: Path, unknowns: list[str]) -> set[str]:
    paths: set[str] = set()
    pending = deque([(root, 0)])
    entries = 0
    while pending:
        directory, depth = pending.popleft()
        try:
            with os.scandir(directory) as scan:
                children = []
                for child in scan:
                    entries += 1
                    if entries > _MAX_WALK_ENTRIES:
                        unknowns.append(f"Filesystem inventory is limited to {_MAX_WALK_ENTRIES} entries.")
                        return paths
                    children.append(child)
            for child in sorted(children, key=lambda item: item.name):
                if child.name in _SKIP:
                    continue
                if child.is_dir(follow_symlinks=False):
                    if depth < _MAX_DEPTH:
                        pending.append((Path(child.path), depth + 1))
                    else:
                        unknowns.append(f"Filesystem inventory is limited to depth {_MAX_DEPTH}.")
                else:
                    paths.add(Path(child.path).relative_to(root).as_posix())
        except OSError:
            unknowns.append(f"Could not list directory {directory.relative_to(root)}.")
    return paths


def _classify(path: str) -> tuple[str, str] | None:
    file = PurePosixPath(path)
    name = file.name.lower()
    if file.is_absolute() or set(file.parts) & (_SKIP | {".."}):
        return None
    if len(file.parts) > 2 and file.parts[0] in {"test", "tests"} and set(file.parts[1:-1]) & {
        "fixtures", "testdata", "golden", "snapshots",
    }:
        return None
    if path in _CI:
        return "ci", _CI[path]
    if file.suffix in _YAML:
        if file.parent.as_posix() == ".github/workflows":
            return "ci", "GitHub Actions"
        if path == ".gitlab-ci.yml" or path == ".gitlab-ci.yaml":
            return "ci", "GitLab CI"
    if file.parent.name == ".changeset" and name in {"config.json", "config.js"}:
        return "release_tool", "Changesets configuration"
    if file.parent.name == ".changeset" and file.suffix == ".md" and name != "readme.md":
        return "changelog", "Changesets fragment"
    if name in {"release-please-config.json", ".release-please-manifest.json"}:
        return "release_tool", "Release Please configuration"
    if name == ".releaserc" or name.startswith((".releaserc.", "release.config.")):
        return "release_tool", "semantic-release configuration"
    if name.removeprefix(".") in {"goreleaser.yml", "goreleaser.yaml"}:
        return "release_tool", "GoReleaser configuration"
    if path in {".github/release.yml", ".github/release.yaml", ".github/release-drafter.yml",
                ".github/release-drafter.yaml"}:
        return "release", "GitHub release notes configuration"
    if name in _MANIFESTS:
        return "manifest", "Node manifest" if name == "package.json" else "Python manifest"
    if name in _LOCKFILES:
        return "lockfile", "Dependency lockfile"
    if name in {"version", "version.txt"}:
        return "version", "Version file"
    if name in _BUILD_FILES or name.startswith("dockerfile."):
        return "build", "Build or toolchain declaration"
    if _CHANGELOG.fullmatch(name):
        return "changelog", "Changelog file"
    if _DOC.fullmatch(name):
        return "docs", "Process documentation"
    if path.startswith(("release/", "scripts/release/", "scripts/installer/")):
        return "release", "Release support file"
    return None


_YAML_KEY = re.compile(r"^ *(?:- +)?(?P<quote>['\"]?)(?P<key>[\w.-]+)(?P=quote)\s*:(?:\s+(?P<value>.*?)\s*|$)$")
_ACTION_REF = re.compile(r"[\w./-]+@[^\s'\"{}$]+$")
_WORKFLOW_REF = re.compile(r"[\w.-]+/[\w.-]+/\.github/workflows/[\w.-]+\.ya?ml@[^\s'\"{}$]+$")
_YAML_TEXT = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|(?<!\S)#.*|[^"'#]+|.''')
_BLOCK_SCALAR = re.compile(r"[|>](?:[+-][1-9]?|[1-9][+-]?)?$")
_SHELL_WORD = re.compile(r'''(?:[^\s'"\\;&|<>()`]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+''')
_SPACE = re.compile(r"\s*")
_GH_VALUE_FLAGS = {
    "-F", "-n", "-R", "-t", "--discussion-category", "--notes", "--notes-file",
    "--repo", "--target", "--title",
}
_GITHUB_FILTERS = {"branches", "branches-ignore", "paths", "paths-ignore", "tags", "tags-ignore", "types", "workflows"}
_GITHUB_ACTIONS = {
    "pypa/gh-action-pypi-publish": "release",
    "softprops/action-gh-release": "release",
    "release-drafter/release-drafter": "release",
    "docker/build-push-action": "build",
    "actions/upload-artifact": "build",
    "actions/download-artifact": "build",
}
_GITHUB_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,127}$")
_GITHUB_PATTERN = re.compile(r"[!A-Za-z0-9_./*?+\[\]@{}()\\-]{1,256}$")
_PACKAGE_PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)*$")
_PYPI_DESTINATIONS = {"https://upload.pypi.org/legacy": "pypi", "https://test.pypi.org/legacy": "testpypi"}
_NPM_DESTINATIONS = {"https://registry.npmjs.org", "https://npm.pkg.github.com", "https://registry.yarnpkg.com"}
_YAMLRow = tuple[int, int, bool, str, str, int | None]


def _literal_path(value: str) -> str | None:
    value = value.removeprefix("/").removeprefix("./")
    parts = PurePosixPath(value).parts
    if (not parts or set(parts) & (_SKIP | {"..", "/"}) or len(parts) > _MAX_DEPTH + 1
            or not re.fullmatch(r"[\w./-]+\.ya?ml", value)):
        return None
    return PurePosixPath(*parts).as_posix()


@dataclass
class _Evidence:
    path: str
    scope: str
    digest: str | None = None
    observations: list[dict[str, Any]] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    includes: list[tuple[str, str]] = field(default_factory=list)
    workflow: dict[str, Any] | None = None

    def add(self, kind: str, detail: str | dict[str, str | bool | None], line: int | None = None) -> None:
        if len(self.observations) >= _MAX_LOCATORS:
            self.unknown(f"Evidence is limited to {_MAX_LOCATORS} entries per file.")
            return
        record = {"kind": kind, "path": self.path, "detail": detail, "scope": self.scope}
        if self.digest is not None:
            record["digest"] = self.digest
        if line is not None:
            record["line"] = line
        self.observations.append(record)

    def tool(self, tool: str, summary: str, line: int | None = None, *, component: str | None = None) -> None:
        detail = {"tool": _TOOL_IDS[tool], "summary": summary}
        if component is not None:
            detail["component"] = component
        self.add("release_tool", detail, line)

    def unknown(self, detail: str, line: int | None = None) -> None:
        locator = f"{self.path}:{line}" if line else self.path
        message = f"{locator} ({self.scope}): {detail}"
        if len(self.unknowns) < _MAX_LOCATORS and message not in self.unknowns:
            self.unknowns.append(message)

    def reference(self, provider: str, path: str) -> None:
        item = (path, provider)
        if len(self.includes) < _MAX_LOCATORS and item not in self.includes:
            self.includes.append(item)


def _yaml_scalar(value: str) -> str | None:
    if value.startswith("'") and re.fullmatch(r"'(?:[^']|'')*'", value):
        return value[1:-1].replace("''", "'")
    if value.startswith('"'):
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, str) else None
    return value if not value.startswith("'") else None


def _draft_command(command: str) -> bool:
    prefix = re.match(r"\s*gh[ \t]+release[ \t]+create[ \t]+", command)
    if not prefix:
        return False
    offset = prefix.end()
    expect_value = False
    draft = False
    while offset < len(command):
        if command[offset] in ";&|<>" or command[offset] == "#":
            break
        word = _SHELL_WORD.match(command, offset)
        if not word or "${{" in word[0] or (
            word.end() < len(command) and command[word.end()] not in " \t\r\n;&|<>"
        ):
            # The rest may contain substitutions or unsupported shell syntax.
            # Never let it hide a second, potentially overriding draft option.
            return draft and "--draft" not in command[offset:]
        token = shlex.split(word[0])[0]
        if expect_value:
            expect_value = False
        elif token == "--":
            break
        elif token == "--draft" or token.startswith("--draft="):
            if word[0] not in {"--draft", "--draft=true"}:
                return False
            draft = True
        else:
            expect_value = token in _GH_VALUE_FLAGS
        offset = _SPACE.match(command, word.end()).end()
    return draft


def _draft_script(lines: list[tuple[int, str]]) -> int | None:
    # Keep continuation lines together and stop treating subsequent lines as
    # commands when shell quoting or heredocs make their boundaries unclear.
    command: list[str] = []
    start = None
    for line, raw in lines:
        if not command:
            start = line
        if re.search(r"(?<!\\)(?:\\\\)*\\$", raw) and not raw.lstrip().startswith("#"):
            command.append(raw[:-1])
            continue
        command.append(raw)
        joined = "".join(command)
        if _draft_command(joined):
            return start
        if not joined.lstrip().startswith("#") and (
            "<<" in joined or any(token[0] in {"'", '"'} for token in _YAML_TEXT.finditer(joined))
        ):
            break
        command.clear()
    return None


def _yaml_lines(text: str, *, draft_signals: bool = False):
    """Yield apparent mapping keys outside comments and block scalar bodies."""
    block: _YAMLRow | None = None
    body: list[tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), 1):
        indent = len(raw) - len(raw.lstrip(" "))
        if block is not None:
            if not raw.strip() or indent > block[1] + (2 if block[2] else 0):
                if draft_signals and block[3] == "run" and block[4].startswith("|"):
                    body.append((number, raw))
                continue
            yield (*block[:5], _draft_script(body))
            body.clear()
            block = None
        if not raw.strip():
            continue
        for token in _YAML_TEXT.finditer(raw):
            if token[0].startswith("#"):
                raw = raw[:token.start()].rstrip()
                break
        if not raw.strip():
            continue
        match = _YAML_KEY.match(raw)
        key, value = (match["key"], match["value"] or "") if match else ("", raw.strip())
        sequence = raw.lstrip().startswith("- ")
        draft_line = None
        if _BLOCK_SCALAR.fullmatch(value.removeprefix("- ")):
            block = (number, indent, sequence, key, value, None)
            continue
        if draft_signals and key == "run" and (command := _yaml_scalar(value)) and _draft_command(command):
            draft_line = number
        yield number, indent, sequence, key, value, draft_line
    if block is not None:
        yield (*block[:5], _draft_script(body))


def _yaml_entries(rows: list[_YAMLRow]):
    if not rows:
        return
    start = 0
    indent, sequence = rows[0][1:3]
    for i, row in enumerate(rows[1:], 1):
        if row[1] == indent and (sequence or not row[2]):
            yield rows[start], rows[start + 1:i]
            start = i
    yield rows[start], rows[start + 1:]


def _github_literals(value: str, children: list[_YAMLRow], pattern: re.Pattern, evidence: _Evidence,
                     key: str, line: int) -> list[str]:
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        parts = inner.split(",") if inner else []
    elif value:
        parts = [value]
    else:
        parts = [row[4].removeprefix("- ") for row, nested in _yaml_entries(children)
                 if row[2] and not row[3] and not nested]
        if len(parts) != len(children):
            evidence.unknown(f"GitHub {key} has unsupported entries.", line)
    if len(parts) > _MAX_LOCATORS:
        evidence.unknown(f"GitHub {key} is limited to {_MAX_LOCATORS} entries.", line)
    result = []
    for part in parts[:_MAX_LOCATORS]:
        scalar = _yaml_scalar(part.strip())
        if scalar and pattern.fullmatch(scalar):
            if scalar not in result:
                result.append(scalar)
        else:
            evidence.unknown(f"GitHub {key} has unsupported entries.", line)
    return result


def _github_triggers(line: int, value: str, children: list[_YAMLRow], evidence: _Evidence) -> list[dict]:
    if value or children and children[0][2]:
        events = _github_literals(value, children, _GITHUB_ID, evidence, "trigger", line)
        return [{"event": event, "line": line, "filters": {}} for event in events]
    triggers = []
    for (event_line, _, sequence, event, event_value, _), fields in _yaml_entries(children):
        if len(triggers) >= _MAX_LOCATORS:
            evidence.unknown(f"GitHub triggers are limited to {_MAX_LOCATORS} entries.", line)
            break
        if sequence or not _GITHUB_ID.fullmatch(event):
            evidence.unknown("GitHub trigger has an unsupported declaration.", event_line)
            continue
        if event_value not in {"", "{}", "null", "~"}:
            evidence.unknown("GitHub trigger parameters are opaque.", event_line)
        filters = {
            key: _github_literals(raw, nested, _GITHUB_PATTERN, evidence, key, field_line)
            for (field_line, _, seq, key, raw, _), nested in _yaml_entries(fields)
            if not seq and key in _GITHUB_FILTERS
        }
        triggers.append({"event": event, "line": event_line, "filters": filters})
    return triggers


def _github_reuse(value: str, line: int, evidence: _Evidence) -> str | None:
    local = _literal_path(value) if value.startswith("./.github/workflows/") else None
    if local:
        evidence.add("ci", f"GitHub reusable workflow reference: {local}", line)
        evidence.reference("GitHub Actions", local)
        return local
    if _WORKFLOW_REF.fullmatch(value):
        evidence.add("ci", f"GitHub reusable workflow reference: {value}", line)
        evidence.unknown("External reusable workflow was not resolved.", line)
        return value
    evidence.unknown("GitHub job uses a nonliteral or unsupported workflow reference.", line)
    return None


def _workflow_record(evidence: _Evidence, provider: str) -> dict[str, Any]:
    return {"path": evidence.path, "scope": evidence.scope, "digest": evidence.digest,
            "provider": provider, "triggers": [], "jobs": []}


def _github_action(value: str, line: int, fields: dict[str, str], evidence: _Evidence) -> dict | None:
    if not _ACTION_REF.fullmatch(value):
        return None
    action = value.split("@", 1)[0].lower()
    if tool := _RELEASE_ACTIONS.get(action):
        evidence.tool(tool, f"{tool} action: {value}", line)
        return {"ref": value, "line": line, "kind": "release_tool", "tool": _TOOL_IDS[tool]}
    if kind := _GITHUB_ACTIONS.get(action):
        summary = "release or publishing" if kind == "release" else "build or artifact"
        detail = f"GitHub {summary} action: {value}"
        record = {"ref": value, "line": line, "kind": kind}
        if action == "pypa/gh-action-pypi-publish":
            endpoint = (_yaml_scalar(fields.get("repository-url", "")) or "").rstrip("/")
            record.update(stage="publish", destination=_PYPI_DESTINATIONS.get(endpoint), channel=None)
        elif action == "softprops/action-gh-release":
            repository = _yaml_scalar(fields.get("repository", "")) or ""
            destination = repository if re.fullmatch(r"[\w.-]+/[\w.-]+", repository) else None
            draft = (_yaml_scalar(fields.get("draft", "")) or "").lower()
            prerelease = (_yaml_scalar(fields.get("prerelease", "")) or "").lower()
            if draft in {"true", "false"}:
                record.update(stage="draft" if draft == "true" else "publish", destination=destination,
                              channel={"true": "prerelease", "false": "release"}.get(prerelease))
        if "stage" in record:
            evidence.add(kind, {"summary": detail, "stage": record["stage"], "destination": record["destination"],
                                "channel": record["channel"]}, line)
        else:
            evidence.add(kind, detail, line)
        return record
    return None


def _github_job(line: int, job_id: str, fields: list[_YAMLRow], evidence: _Evidence) -> dict[str, Any]:
    job: dict[str, Any] = {"id": job_id, "line": line, "needs": [], "actions": [], "draft": False}
    if re.search(r"(?:^|[-_])(?:publish|release|deploy)(?:$|[-_])", job_id, re.I):
        evidence.add("release", f"GitHub Actions job ID suggests release activity: {job_id}", line)
    for (field_line, _, sequence, key, value, _), children in _yaml_entries(fields):
        if sequence:
            continue
        if key == "needs":
            job["needs"] = _github_literals(value, children, _GITHUB_ID, evidence, "job needs", field_line)
        elif key == "uses":
            if ref := _github_reuse(_yaml_scalar(value) or "", field_line, evidence):
                job["uses"] = ref
        elif key == "if":
            job["conditional"] = True
            guard = value.removeprefix("${{").removesuffix("}}").strip()
            if match := re.fullmatch(r"github\.ref_type\s*==\s*(['\"])(tag|branch)\1", guard):
                job["ref_type"] = match[2]
        elif key == "strategy":
            for (matrix_line, _, seq, name, _, _), _ in _yaml_entries(children):
                if not seq and name == "matrix":
                    job["matrix"] = True
                    evidence.add("ci", {"matrix": True, "summary": "GitHub Actions matrix declaration"}, matrix_line)
        elif key == "steps":
            for step, rows in _yaml_entries(children):
                if not step[2]:
                    continue
                step_fields = [(step, [])] + list(_yaml_entries([row for row in rows if row[1] >= step[1] + 2]))
                step_fields = [(row, nested) for row, nested in step_fields if row[1] in {step[1], step[1] + 2}]
                inputs = {input_key: input_value for (_, _, seq, field, _, _), nested in step_fields
                          if not seq and field == "with"
                          for (_, _, input_seq, input_key, input_value, _), _ in _yaml_entries(nested)
                          if not input_seq}
                for (step_line, _, _, step_key, raw, draft), _ in step_fields:
                    if step_key == "run" and draft is not None:
                        job["draft"] = True
                        job.setdefault("draft_line", draft)
                        evidence.add("release", "GitHub draft release command marker (gh release create --draft)", draft)
                    if step_key == "uses" and (action := _github_action(_yaml_scalar(raw) or "", step_line, inputs, evidence)):
                        if action.get("stage") == "draft":
                            job["draft"] = True
                            job.setdefault("draft_line", step_line)
                        if len(job["actions"]) < _MAX_LOCATORS:
                            job["actions"].append(action)
                        else:
                            evidence.unknown(f"GitHub job actions are limited to {_MAX_LOCATORS} entries.", line)
    return job


def _github(text: str, evidence: _Evidence) -> None:
    workflow = evidence.workflow = _workflow_record(evidence, "GitHub Actions")
    rows = list(_yaml_lines(text, draft_signals=True))
    for _, _, _, key, value, _ in rows:
        if key == "run":
            evidence.unknown("Effects of GitHub workflow scripts are opaque.")
        if key in {"matrix", "if"} or "${{" in value:
            evidence.unknown("GitHub workflow conditions, matrices and expressions were not evaluated.")
    for (line, indent, sequence, key, value, _), children in _yaml_entries(rows):
        if indent or sequence:
            continue
        if key == "on":
            workflow["triggers"] = _github_triggers(line, value, children, evidence)
            for trigger in workflow["triggers"]:
                if trigger["event"] == "workflow_call":
                    evidence.add("ci", "GitHub Actions reusable workflow (workflow_call)", trigger["line"])
        elif key == "jobs":
            if value not in {"", "{}"}:
                evidence.unknown("GitHub jobs declared outside a literal block mapping are opaque.", line)
            for (job_line, _, seq, job_id, raw, _), fields in _yaml_entries(children):
                if len(workflow["jobs"]) >= _MAX_LOCATORS:
                    evidence.unknown(f"GitHub jobs are limited to {_MAX_LOCATORS} entries.", line)
                    break
                if seq or not _GITHUB_ID.fullmatch(job_id) or raw:
                    evidence.unknown("GitHub job has an unsupported declaration.", job_line)
                    continue
                workflow["jobs"].append(_github_job(job_line, job_id, fields, evidence))


def _gitlab(text: str, evidence: _Evidence) -> None:
    evidence.workflow = _workflow_record(evidence, "GitLab CI")
    in_include = False
    item_kind = ""
    for line, indent, sequence, key, value, _ in _yaml_lines(text):
        if indent == 0 and not sequence:
            in_include = key == "include"
            item_kind = ""
            if in_include:
                evidence.add("ci", "GitLab CI include declaration", line)
        if key in {"script", "before_script", "after_script"}:
            evidence.unknown("Effects of GitLab CI scripts are opaque.")
        if key in {"rules", "extends"}:
            evidence.unknown("GitLab CI rules and inheritance were not evaluated.")
        if key == "matrix" and indent > 0 and not in_include:
            evidence.add("ci", {"matrix": True, "summary": "GitLab CI matrix declaration"}, line)
        if not in_include:
            continue
        if sequence:
            item_kind = key
            if not key:
                value = value.removeprefix("- ")
        if key in {"component", "project", "remote", "template"}:
            evidence.add("ci", f"GitLab CI {key} include" + _gitlab_ref(key, value), line)
            evidence.unknown("External GitLab CI include was not resolved.", line)
        elif key in {"file", "ref", "integrity"} and item_kind in {"project", "remote"}:
            literal = value.strip("'\"")
            if re.fullmatch(r"[\w./:+@=-]+", literal):
                evidence.add("ci", f"GitLab CI include {key}: {literal}", line)
        elif key in {"", "local", "include"} and value:
            # GitLab also accepts a scalar or a list of scalar local includes.
            parts = value[1:-1].split(",") if value.startswith("[") and value.endswith("]") else [value]
            for part in parts[:_MAX_LOCATORS]:
                local = _literal_path(part.strip().strip("'\""))
                if local:
                    evidence.add("ci", f"GitLab CI local include: {local}", line)
                    evidence.reference("GitLab CI", local)
                else:
                    evidence.unknown("GitLab CI include is external, dynamic or unsupported.", line)


def _gitlab_ref(key: str, value: str) -> str:
    value = value.strip("'\"")
    if key != "remote" and re.fullmatch(r"[\w./@-]+", value):
        return f": {value}"
    # Remote URLs may embed credentials; the locator is enough to review them.
    return ""


def _version(value: Any, field: str, evidence: _Evidence) -> None:
    if isinstance(value, str) and re.fullmatch(r"[\w][\w.!+_-]{0,127}", value):
        evidence.add("version", {"version": value, "summary": f"{field}: {value}"})
    elif value is not None:
        evidence.unknown(f"{field} is dynamic or not a recognized literal version.")


def _manifest(text: str, evidence: _Evidence) -> None:
    name = PurePosixPath(evidence.path).name.lower()
    if name == "setup.cfg":
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(text)
        _version(config.get("metadata", "version", fallback=None), "Python metadata.version", evidence)
        return
    data = tomllib.loads(text) if name == "pyproject.toml" else json.loads(text)
    if not isinstance(data, dict):
        evidence.unknown("Manifest is not a mapping.")
        return
    if name == "pyproject.toml":
        project = data.get("project", {})
        if isinstance(project, dict):
            _version(project.get("version"), "Python project.version", evidence)
            dynamic = project.get("dynamic")
            if isinstance(dynamic, list) and "version" in dynamic:
                evidence.unknown("Python project.version is dynamic.")
        build = data.get("build-system")
        if isinstance(build, dict):
            backend = build.get("build-backend")
            if isinstance(backend, str) and re.fullmatch(r"[\w.:]+", backend):
                evidence.add("build", f"Python build backend: {backend}")
            if "backend-path" in build:
                evidence.unknown("Python build backend can load checkout code.")
        tool = data.get("tool")
        if isinstance(tool, dict) and isinstance(poetry := tool.get("poetry"), dict):
            _version(poetry.get("version"), "Python tool.poetry.version", evidence)
        return
    _version(data.get("version"), "Node package.version", evidence)
    if "workspaces" in data:
        evidence.add("manifest", "Node workspace declaration")
    publish = data.get("publishConfig")
    if data.get("private") is not True and isinstance(publish, dict) and {"registry", "tag"} & publish.keys():
        registry = publish.get("registry")
        destination = registry.rstrip("/") if isinstance(registry, str) else None
        tag = publish.get("tag")
        channel = tag if isinstance(tag, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,63}", tag) else None
        evidence.add("release", {
            "summary": "npm package publishConfig declaration", "stage": "publish", "tool": "npm",
            "component": PurePosixPath(evidence.path).parent.as_posix(),
            "destination": destination if destination in _NPM_DESTINATIONS else None, "channel": channel,
        })
    for group in ("dependencies", "devDependencies", "optionalDependencies"):
        deps = data.get(group)
        if isinstance(deps, dict):
            for package, tool in _RELEASE_DEPS.items():
                if package in deps:
                    evidence.tool(tool, f"{tool} dependency ({group}.{package})")
    scripts = data.get("scripts")
    if isinstance(scripts, dict):
        for script, kind in (("build", "build"), ("prepublishOnly", "release"),
                             ("publish", "release"), ("release", "release")):
            if script in scripts:
                evidence.add(kind, f"Node package script: {script}")
                evidence.unknown("Effects of Node package scripts are opaque.")
    if "release" in data:
        evidence.tool("semantic-release", "semantic-release configuration (package.json release field)")
        _semantic_release(data["release"], evidence)


def _semantic_release(data: Any, evidence: _Evidence) -> None:
    if not isinstance(data, dict):
        evidence.unknown("semantic-release configuration is not a literal mapping.")
        return
    for key in ("branches", "plugins"):
        items = data.get(key)
        if items is None:
            continue
        if not isinstance(items, list):
            items = [items]
        for item in items[:_MAX_LOCATORS]:
            value = item[0] if key == "plugins" and isinstance(item, list) and item else item
            if isinstance(value, str) and re.fullmatch(r"[@!/*+{}()\w.-]{1,128}", value):
                evidence.tool("semantic-release", f"semantic-release {key}: {value}")
            else:
                evidence.unknown(f"Complex semantic-release {key} entries are opaque.")
    if "plugins" in data or "extends" in data:
        evidence.unknown("semantic-release plugin, preset and hook effects were not evaluated.")


def _release_config(tool: str, text: str, evidence: _Evidence) -> None:
    name = PurePosixPath(evidence.path).name.lower()
    if tool == "GoReleaser":
        for line, _, _, key, _, _ in _yaml_lines(text):
            if key in {"hooks", "before", "after", "publishers", "release", "dockers", "blobs"}:
                evidence.unknown(f"GoReleaser {key} effects were not evaluated.", line)
    elif name == ".release-please-manifest.json":
        packages = json.loads(text)
        if not isinstance(packages, dict):
            evidence.unknown("Release Please manifest is not a mapping.")
            return
        for package, value in sorted(packages.items())[:_MAX_LOCATORS]:
            if re.fullmatch(r"[\w./-]{1,128}", package):
                _version(value, f"Release Please component {package}", evidence)
    elif tool == "Release Please":
        data = json.loads(text)
        packages = data.get("packages") if isinstance(data, dict) else None
        if not isinstance(packages, dict):
            evidence.unknown("Release Please packages are not a literal mapping.")
            return
        for package in sorted(packages)[:_MAX_LOCATORS]:
            if package == "." or (len(package) <= 128 and _PACKAGE_PATH.fullmatch(package)
                                  and not {".", ".."}.intersection(package.split("/"))):
                path = (PurePosixPath(evidence.path).parent / package).as_posix()
                evidence.tool(tool, f"Release Please component {path}", component=path)
    elif tool == "semantic-release":
        if name.endswith(".json") or name == ".releaserc" and text.lstrip().startswith("{"):
            _semantic_release(json.loads(text), evidence)
        else:
            evidence.unknown("Non-JSON semantic-release config, including plugins or hooks, is opaque.")
    elif tool == "Changesets" and name == "config.js":
        evidence.unknown("Executable Changesets config is opaque.")


def _inspect(data: bytes, classification: tuple[str, str], evidence: _Evidence) -> None:
    kind, detail = classification
    if kind == "release_tool":
        tool = detail.removesuffix(" configuration")
        evidence.tool(tool, detail)
    else:
        evidence.add(kind, detail)
    if kind == "release" and evidence.path.startswith("scripts/"):
        evidence.unknown("Effects of release support scripts are opaque.")
    if kind == "build":
        evidence.unknown("Effects of build declarations or scripts were not evaluated.")
    if kind not in {"manifest", "release_tool", "ci", "version"}:
        return
    try:
        text = data.decode("utf-8-sig")
        if kind == "manifest":
            _manifest(text, evidence)
        elif kind == "release_tool":
            _release_config(tool, text, evidence)
        elif kind == "version":
            _version(text.strip(), "Version file", evidence)
        elif detail == "GitHub Actions":
            _github(text, evidence)
        elif detail == "GitLab CI":
            _gitlab(text, evidence)
        else:
            evidence.unknown(f"{detail} configuration semantics are opaque to this inventory.")
    except (ValueError, configparser.Error, RecursionError):
        evidence.unknown("Could not interpret the file as a supported static configuration.")


def _scan(
    root: Path, scope: str, paths: set[str], committed: dict[str, str | None], deadline: float,
    unknowns: list[str],
) -> dict[tuple[str, str], _Evidence]:
    candidates = []
    for path in paths:
        if classification := _classify(path):
            candidates.append((path, classification))
    # Prefer root/process signals to package-level signals when nearing the limit.
    candidates.sort(key=lambda item: (item[1][0] not in {"ci", "release_tool"}, item[0].count("/"), item[0]))
    pending = deque(candidates)
    scanned: dict[tuple[str, str], _Evidence] = {}
    while pending:
        path, classification = pending.popleft()
        key = (path, classification[1] if classification[0] == "ci" else "")
        if key in scanned:
            continue
        if len(scanned) == _MAX_FILES:
            unknowns.append(f"{scope} file inspection is limited to {_MAX_FILES} candidates.")
            break
        evidence = scanned[key] = _Evidence(path, scope)
        try:
            if scope == "head":
                oid = committed[path]
                if oid is None:
                    evidence.unknown("HEAD entry is not a regular blob.")
                    continue
                data = _git(root, deadline, "cat-file", "blob", oid, limit=_MAX_FILE_BYTES)
                if data is None:
                    evidence.unknown(f"HEAD blob unavailable or exceeds {_MAX_FILE_BYTES} bytes.")
                    continue
            else:
                data = read_bytes(root, root / path, _MAX_FILE_BYTES)
        except FileNotFoundError:
            if committed.get(path):
                evidence.add("file_removed", "HEAD file absent from the working tree (possibly sparse checkout).")
            else:
                evidence.unknown("File is absent from the working tree.")
            continue
        except OSError:
            evidence.unknown("Could not read a regular local file without following symlinks.")
            continue
        except ValueError:
            evidence.unknown(f"File exceeds {_MAX_FILE_BYTES} bytes.")
            continue
        evidence.digest = hashlib.sha256(data).hexdigest()
        _inspect(data, classification, evidence)
        for target, provider in evidence.includes:
            if target not in paths:
                evidence.unknown(f"{provider} reference is unavailable in this source: {target}")
            else:
                pending.appendleft((target, ("ci", provider)))
    return scanned


def discover(root: Path, *, release_line: str | None = None) -> dict[str, Any]:
    """Inventory checked-in and proposed local process evidence at ``root``."""
    root = root.resolve()
    unknowns: list[str] = []
    deadline = time.monotonic() + _TOTAL_GIT_SECONDS
    source, is_repo = _git_source(root, deadline, unknowns)
    if release_line is not None:
        source["release_line"] = _release_line(root, deadline, release_line, is_repo, source["shallow"])
    committed, visible = _git_paths(root, source["head"], deadline, unknowns) if is_repo else ({}, None)
    baseline = _scan(root, "head", set(committed), committed, deadline, unknowns)
    if visible is None and not is_repo:
        visible = _walk(root, unknowns)
    overlay = _scan(root, "working_tree", visible or set(), committed, deadline, unknowns)
    observations: list[dict[str, Any]] = []
    workflows: list[dict[str, Any]] = []
    for key, evidence in [*baseline.items(), *overlay.items()]:
        if evidence.scope == "working_tree" and evidence.digest is not None and key in baseline:
            original = baseline[key]
            if original.digest == evidence.digest:
                # An unchanged caller can still have different include availability.
                old_messages = {msg.replace(" (head): ", " (working_tree): ", 1) for msg in original.unknowns}
                unknowns.extend(msg for msg in evidence.unknowns if msg not in old_messages)
                continue
        observations.extend(evidence.observations)
        unknowns.extend(evidence.unknowns)
        if evidence.workflow is not None:
            workflows.append(evidence.workflow)
    if not observations:
        unknowns.append("No recognized local process files were found in the inspected sources.")
    if any(item["kind"] in {"ci", "release", "release_tool"} for item in observations):
        unknowns.append("Host-managed checks, approval rules, secrets and publication status were not inspected.")
    return {"root": str(root), "source": source, "observations": observations, "workflows": workflows,
            "unknowns": list(dict.fromkeys(unknowns))}
