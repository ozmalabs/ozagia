"""Typed settings registry and the versioned repository configuration.

Locations
---------
Every setting resolves from one of five layers, lowest precedence first:

1. the built-in default in this module;
2. the user config, ``$OZAGIA_USER_CONFIG`` or
   ``~/.config/ozagia/config.toml``;
3. the repository config, ``<root>/ozagia/config.toml``;
4. an environment value (the small explicit map below);
5. an explicit override passed to :func:`values` or :func:`get`.

``ozagia/`` (no leading dot) is versioned project configuration. It holds data
files only: it must not contain ``__init__.py`` and it is never imported as a
Python package. ``.ozagia/`` is ignored local state (the graph snapshot,
journal, jobs, resource history, edit backups and file ledger).
``$OZAGIA_STATE_DIR`` moves the state directory; it is a location selector,
not a setting value.

Environment
-----------
Location selectors (they change *where* ozagia reads, not a registered value):

``OZAGIA_ROOT``
    The target repository root (``ozagia.config``).
``OZAGIA_STATE_DIR``
    The state directory, absolute or relative to the root.
``OZAGIA_USER_CONFIG``
    The user config file instead of ``~/.config/ozagia/config.toml``.

Value overrides (parsed with the setting's type; an invalid value is an error
that names the variable):

.. code-block:: text

    OZAGIA_RESOURCES_ENABLED        resources.enabled
    OZAGIA_WORKTREES_ROOT           worktrees.root
    OZAGIA_WORKTREES_AVOID_TMPFS    worktrees.avoid_tmpfs
    OZAGIA_MARKDOWN_HISTORY         markdown.history
    OZAGIA_MODELS_DEFAULT           models.default
    OZAGIA_MODELS_LOCAL_ONLY        models.local_only
    OZAGIA_TASKS_MAX_WALL_S         tasks.max_wall_s
    OZAGIA_TESTING_MODE             testing.mode
    OZAGIA_TESTING_FALLBACK         testing.fallback
    OZAGIA_TESTING_MAX_TESTS        testing.max_tests
    OZAGIA_TESTING_TIMEOUT_S        testing.timeout_s
    OZAGIA_TESTING_CAPTURED         testing.captured
    OZAGIA_HINTS_LIBRARY            hints.library
    OZAGIA_HINTS_MAX_PER_EDIT       hints.max_per_edit
    OZAGIA_HINTS_RECORD             hints.record
    OZAGIA_HINTS_ECOSYSTEMS         hints.ecosystems
    OZAGIA_UI_THEME                 ui.theme

TOML layout
-----------
The canonical layout follows the setting keys. The ``resources`` and
``worktrees`` groups use the nested tables the resource policy already reads:

.. code-block:: toml

    [index]
    source_dirs = ["."]
    test_dirs = ["tests"]
    docs = ["README.md", "docs/**/*.md"]
    skip_dirs = []

    [resources]
    enabled = true
    reserve_memory_pct = 10

    [resources.limits]
    job_memory_mb = 2048
    job_pids = 256

    [resources.admission]
    min_free_memory_pct = 15

    [resources.worktrees]
    root = "../ozagia-wt"
    avoid_tmpfs = true

    [models]
    default = ""
    fallback = ""
    local_only = false

    [models.tasks]
    diff_review = "openai/gpt-5-mini"

    [models.local]
    providers = ["ollama"]
    models = ["vllm/private"]

    [markdown]
    history = "history"

    [hints]
    library = "gentle"
    max_per_edit = 2
    record = true
    ecosystems = ["python", "javascript", "rust"]

The flat forms ``[resources] job_memory_mb = 2048`` and ``[worktrees]
root = "../ozagia-wt"`` are accepted as aliases when reading. Writes update an
existing alias in place and otherwise use the canonical nested table.

Unknown keys are rejected with the file path, the dotted key and a close
suggestion. Writes are preview-first: :func:`set_value` defaults to
``dry_run=True`` and returns the unified diff; applying writes a temporary
file in the same directory and replaces the target atomically. Unrelated
TOML, including comments, is left untouched.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import posixpath
import re
import stat
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ozagia.config import (
    REPO_CONFIG_DIRNAME,
    REPO_CONFIG_FILENAME,
    _OWNED_SECTIONS,
    _PROJECT_MODEL_SECTIONS,
    repo_root,
    state_dir,
    state_path,
)

SCHEMA = 1
ENV_USER_CONFIG = "OZAGIA_USER_CONFIG"
ENV_STATE_DIR = "OZAGIA_STATE_DIR"

#: Test-selection modes, least to most inclusive. `ozagia.core.testing` uses
#: the same order when resolving path overrides.
TESTING_MODES = ("none", "smoke", "affected", "package", "all")
TESTING_FALLBACKS = ("all", "refuse", "affected_with_warning")
READ_REPEAT_POLICIES = ("stub", "note", "off")
SECURITY_FAIL_ON = ("blocking", "high", "medium", "low", "never")
SECURITY_TOOLS = (
    "bandit", "cargo", "gitleaks", "govulncheck", "npm", "osv-scanner",
    "pip-audit", "semgrep", "trivy",
)
LINT_TOOLS = {
    "python": ("auto", "ruff", "off"),
    "rust": ("auto", "rustfmt", "off"),
}
# Open-ended override tables: values are modes. They are not scalar settings,
# so they are validated here and collected by :func:`testing_overrides`.
TESTING_TASKS_TABLE = "testing.tasks"
TESTING_PATHS_TABLE = "testing.paths"
# Per-task model pins and explicit locality declarations. They are open-ended
# tables, validated by the same parser as the scalar ``models`` settings.
MODELS_TASKS_TABLE = "models.tasks"
MODELS_TASKS_ALIAS = "models.by_task_class"
MODELS_LOCAL_TABLE = "models.local"
MODEL_LOCAL_KEYS = ("providers", "models")

#: Location selectors: they change where ozagia reads, not a registered value.
ENV_LOCATIONS: dict[str, str] = {
    "OZAGIA_ROOT": "root",
    ENV_STATE_DIR: "state_dir",
    ENV_USER_CONFIG: "user_config",
}

#: Setting value overrides: variable -> registry key.
ENV_SETTINGS: dict[str, str] = {
    "OZAGIA_RESOURCES_ENABLED": "resources.enabled",
    "OZAGIA_WORKTREES_ROOT": "worktrees.root",
    "OZAGIA_WORKTREES_AVOID_TMPFS": "worktrees.avoid_tmpfs",
    "OZAGIA_MARKDOWN_HISTORY": "markdown.history",
    "OZAGIA_MODELS_DEFAULT": "models.default",
    "OZAGIA_MODELS_LOCAL_ONLY": "models.local_only",
    "OZAGIA_TASKS_MAX_WALL_S": "tasks.max_wall_s",
    "OZAGIA_TESTING_MODE": "testing.mode",
    "OZAGIA_TESTING_FALLBACK": "testing.fallback",
    "OZAGIA_TESTING_MAX_TESTS": "testing.max_tests",
    "OZAGIA_TESTING_TIMEOUT_S": "testing.timeout_s",
    "OZAGIA_TESTING_CAPTURED": "testing.captured",
    "OZAGIA_HINTS_LIBRARY": "hints.library",
    "OZAGIA_HINTS_MAX_PER_EDIT": "hints.max_per_edit",
    "OZAGIA_HINTS_RECORD": "hints.record",
    "OZAGIA_HINTS_ECOSYSTEMS": "hints.ecosystems",
    "OZAGIA_UI_THEME": "ui.theme",
}

_TYPES = frozenset({"string", "integer", "number", "boolean", "string_list"})
_SCOPES = frozenset({"user", "repo", "both"})


class SettingsError(ValueError):
    """A setting, config file or write is invalid."""


# --------------------------------------------------------------------------- #
# value checks
# --------------------------------------------------------------------------- #
def _text(value: Any, *, max_len: int = 256, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a string")
    text = value.strip()
    if not text and not allow_empty:
        raise ValueError("must not be empty")
    if len(text) > max_len:
        raise ValueError(f"must be at most {max_len} characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise ValueError("must not contain control characters")
    if any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise ValueError("must be valid Unicode")
    return text


def _list(value: Any) -> list[Any]:
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(
            value, (list, tuple)):
        raise ValueError("must be a list")
    return list(value)


def _dedupe(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _relative_path(value: Any, *, max_len: int = 512,
                   allow_root: bool = False) -> str:
    text = _text(value, max_len=max_len)
    path = text.replace("\\", "/")
    if path.startswith("/") or re.match(r"^[A-Za-z]:/", path):
        raise ValueError("must be relative to the repository root")
    parts: list[str] = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("must stay inside the repository root")
        parts.append(part)
    if not parts:
        if allow_root:
            return "."
        raise ValueError("must name a path inside the repository root")
    return "/".join(parts)


def _check_source_dirs(value: Any) -> list[str]:
    items = _list(value)
    if not items:
        raise ValueError("must contain at least one directory")
    if len(items) > 100:
        raise ValueError("must contain at most 100 directories")
    result = []
    for item in items:
        path = _relative_path(item, allow_root=True)
        if any(char in path for char in "*?[]"):
            raise ValueError("entries must be directories, not glob patterns")
        result.append(path)
    return _dedupe(result)


def _check_test_dirs(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 100:
        raise ValueError("must contain at most 100 directories")
    result = []
    for item in items:
        path = _relative_path(item, allow_root=True)
        if any(char in path for char in "*?[]"):
            raise ValueError("entries must be directories, not glob patterns")
        result.append(path)
    return _dedupe(result)


def _check_docs(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 200:
        raise ValueError("must contain at most 200 patterns")
    result = []
    for item in items:
        pattern = _text(item, max_len=256).replace("\\", "/")
        if pattern.startswith("/") or re.match(r"^[A-Za-z]:/", pattern):
            raise ValueError("globs must be relative to the repository root")
        if any(part == ".." for part in pattern.split("/")):
            raise ValueError("globs must stay inside the repository root")
        result.append(pattern)
    return _dedupe(result)


def _check_skip_dirs(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 200:
        raise ValueError("must contain at most 200 names")
    result = []
    for item in items:
        name = _text(item, max_len=128)
        if "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError("entries must be single directory names")
        result.append(name)
    return _dedupe(result)


def _check_root_allow(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 100:
        raise ValueError("must contain at most 100 names")
    result = []
    for item in items:
        name = _text(item, max_len=128)
        if "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError("entries must be root-level file names")
        result.append(name)
    return _dedupe(result)


def _check_worktree_root(value: Any) -> str:
    text = _text(value, max_len=1024)
    path = text.replace("\\", "/")
    if path in ("", "."):
        raise ValueError("must name a worktree directory")
    return posixpath.normpath(path)


def _check_markdown_history(value: Any) -> str:
    path = _relative_path(value)
    if any(char in path for char in "*?[]"):
        raise ValueError("must be a directory, not a glob pattern")
    return path


def _check_trash(value: Any) -> str:
    return _relative_path(value)


def _check_migration_path(value: Any) -> str:
    """A repository-relative migration tree, or empty for unset."""
    if isinstance(value, str) and value.strip() == "":
        return ""
    path = _relative_path(value, allow_root=True)
    if any(char in path for char in "*?[]"):
        raise ValueError("must be a directory, not a glob pattern")
    return path


def _check_bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError("must be true or false")
    return value


_HINT_ECOSYSTEMS = ("python", "javascript", "rust")


def _check_ecosystems(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 3:
        raise ValueError("must contain at most 3 ecosystems")
    result = []
    for item in items:
        name = _text(item, max_len=32).lower()
        if name == "typescript":
            name = "javascript"
        if name not in _HINT_ECOSYSTEMS:
            raise ValueError("must be one of python, javascript or rust")
        result.append(name)
    return _dedupe(result)


def _check_text_list(value: Any, *, limit: int = 200,
                     max_len: int = 256) -> list[str]:
    """A bounded list of non-empty structural strings."""
    items = _list(value)
    if len(items) > limit:
        raise ValueError(f"must contain at most {limit} entries")
    result = []
    for item in items:
        text = _text(item, max_len=max_len)
        if any(char in "\r\n\t" for char in text):
            raise ValueError("entries must be single-line strings")
        result.append(text)
    return _dedupe(result)


def _check_index_path_prefixes(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > 100:
        raise ValueError("must contain at most 100 path prefixes")
    result = []
    for item in items:
        text = _text(item, max_len=128).replace("\\", "/")
        if text in (".", "..") or "/" in text:
            raise ValueError("entries must be single path components")
        if any(char in text for char in "*?[]"):
            raise ValueError("entries must be path components, not globs")
        result.append(text)
    return _dedupe(result)


def _check_adapter_modules(value: Any) -> list[str]:
    items = _check_text_list(value, limit=100, max_len=256)
    for item in items:
        module, separator, attr = item.partition(":")
        if (not separator or not module or not attr
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", module)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", attr)
                or ".." in module.split(".") or ".." in attr.split(".")):
            raise ValueError('entries must be "module:attr" adapter names')
    return items


def _check_security_tools(value: Any) -> list[str]:
    items = _check_text_list(value, limit=32, max_len=64)
    for item in items:
        if item not in SECURITY_TOOLS:
            raise ValueError(
                "must be one of " + ", ".join(SECURITY_TOOLS))
    return items


def _check_security_allowlist(value: Any) -> list[str]:
    """Secret-gate allowlist patterns; values are never secrets themselves."""
    items = _check_text_list(value, limit=500, max_len=256)
    for item in items:
        if item.startswith(("path:", "rule:", "sha256:")):
            if len(item.split(":", 1)[1]) < 1:
                raise ValueError("allowlist entries need a value after the prefix")
        else:
            raise ValueError("must start with path:, rule: or sha256:")
    return items


_SECURITY_FINDING_FINGERPRINT = re.compile(r"sha256:[0-9a-f]{16}\Z")


def _check_finding_allowlist(value: Any) -> list[str]:
    """Reviewed static-finding allowlist: exact fingerprints, never secrets.

    ``path:`` and ``rule:`` remain accepted for compatibility with the secret
    gate's convention, but broad entries are discouraged. An exact ``sha256:``
    entry must use the finding fingerprint (rule + path + matched line) and is
    matched without a prefix shortcut.
    """
    items = _check_text_list(value, limit=500, max_len=256)
    for item in items:
        if item.startswith("sha256:"):
            if not _SECURITY_FINDING_FINGERPRINT.fullmatch(item):
                raise ValueError(
                    "sha256 entries must be exact sha256:<16 lowercase hex> "
                    "finding fingerprints")
        elif item.startswith(("path:", "rule:")):
            if len(item.split(":", 1)[1]) < 1:
                raise ValueError("allowlist entries need a value after the prefix")
        else:
            raise ValueError("must start with sha256:, path: or rule:")
    return items


def _check_harness_name(value: Any) -> str:
    text = _text(value, max_len=64)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", text):
        raise ValueError("must be a bounded harness name")
    return text


def _check_security_fail_on(value: Any) -> str:
    text = _text(value, max_len=16)
    if text not in SECURITY_FAIL_ON:
        raise ValueError("must be one of " + ", ".join(SECURITY_FAIL_ON))
    return text


def _check_lint_timeout(value: Any) -> float:
    number = _number_between(0.001, 600.0)(value)
    return number


_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+~-]{0,199}\Z")
_MODEL_PROVIDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+~-]{0,63}\Z")
_MODEL_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+~#\[\]-]{0,199}\Z")
_APERTURE_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_MAX_MODEL_LIST = 500


def _check_model_id(value: Any) -> str:
    text = _text(value, max_len=200, allow_empty=True)
    if text and not _MODEL_ID.fullmatch(text):
        raise ValueError("must be a model id such as provider/model, or empty")
    return text


def _check_required_model_id(value: Any) -> str:
    """A non-empty OpenCode ``provider/model`` id.

    This mirrors ``ozagia.core.models.validate_model_id`` so a per-task pin or
    a local declaration accepted by the model registry is accepted by the
    settings registry, and vice versa.
    """
    text = _text(value, max_len=200)
    provider, separator, model = text.partition("/")
    if not separator or not provider:
        raise ValueError("must be a model id such as provider/model")
    if not _MODEL_PROVIDER.fullmatch(provider):
        raise ValueError("provider must be a bounded provider name")
    if (not model or not _MODEL_PART.fullmatch(model)
            or model.endswith("/") or "//" in model):
        raise ValueError("model must be a bounded model name")
    return text


def _check_model_provider(value: Any) -> str:
    text = _text(value, max_len=64)
    if not _MODEL_PROVIDER.fullmatch(text):
        raise ValueError("must be a bounded provider name")
    return text


def _check_model_provider_list(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > _MAX_MODEL_LIST:
        raise ValueError(f"must contain at most {_MAX_MODEL_LIST} providers")
    return _dedupe([_check_model_provider(item) for item in items])


def _check_model_id_list(value: Any) -> list[str]:
    items = _list(value)
    if len(items) > _MAX_MODEL_LIST:
        raise ValueError(f"must contain at most {_MAX_MODEL_LIST} model ids")
    return _dedupe([_check_required_model_id(item) for item in items])


def _check_aperture(value: Any) -> str:
    text = _text(value, max_len=64)
    if not _APERTURE_ID.fullmatch(text):
        raise ValueError("must be a lowercase aperture id")
    return text


def _choice(*choices: str) -> Callable[[Any], str]:
    def check(value: Any) -> str:
        text = _text(value, max_len=64)
        if text not in choices:
            raise ValueError("must be one of "
                             + ", ".join(repr(choice) for choice in choices))
        return text
    return check


def _integer_between(low: int, high: int) -> Callable[[Any], int]:
    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be an integer")
        if not low <= value <= high:
            raise ValueError(f"must be between {low} and {high}")
        return value
    return check


def _number_between(low: float, high: float) -> Callable[[Any], float]:
    def check(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("must be a finite number")
        if not low <= number <= high:
            raise ValueError(f"must be between {low:g} and {high:g}")
        return number
    return check


_TEST_MODE = _choice(*TESTING_MODES)
_TASK_CLASS = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}\Z")


def _check_captured(value: Any) -> str:
    """A captured-pytest mode; ``off`` is an alias for ``none``."""
    text = _text(value, max_len=64)
    if text == "off":
        return "none"
    return _TEST_MODE(text)


def _check_testing_task_name(value: Any) -> str:
    name = _text(value, max_len=64)
    if not _TASK_CLASS.fullmatch(name):
        raise ValueError("must be a task class id matching "
                         "[A-Za-z][A-Za-z0-9_.-]{0,63}")
    return name


def _check_testing_path_pattern(value: Any) -> str:
    pattern = _text(value, max_len=256).replace("\\", "/")
    if pattern.startswith("/") or re.match(r"^[A-Za-z]:/", pattern):
        raise ValueError("must be relative to the repository root")
    if any(part == ".." for part in pattern.split("/")):
        raise ValueError("must stay inside the repository root")
    if "\0" in pattern:
        raise ValueError("must not contain control characters")
    return pattern


@dataclass(frozen=True)
class _DynamicTable:
    """One open-ended TOML table whose leaves are settings.

    ``leaves``, when set, restricts the leaf names and gives each one its own
    validation, type, validation text and description. Otherwise any key that
    ``key_check`` accepts is a setting and ``value_check`` validates it.
    """

    key_check: Callable[[Any], str]
    value_check: Callable[[Any], Any]
    value_type: str
    description: str
    validation: str
    aliases: tuple[str, ...] = ()
    leaves: Mapping[str, tuple[
        Callable[[Any], Any], str, str, str]] = field(default_factory=dict)


#: Canonical dynamic table -> its specification.
_DYNAMIC_TABLES: dict[str, _DynamicTable] = {
    TESTING_TASKS_TABLE: _DynamicTable(
        _check_testing_task_name, _TEST_MODE, "string",
        "Test-selection mode per bounded task class.",
        "a test-selection mode",
    ),
    TESTING_PATHS_TABLE: _DynamicTable(
        _check_testing_path_pattern, _TEST_MODE, "string",
        "Test-selection mode per repository path glob.",
        "a test-selection mode",
    ),
    MODELS_TASKS_TABLE: _DynamicTable(
        _check_testing_task_name, _check_required_model_id, "string",
        "Model id pinned to a task class; the task class uses the default "
        "when it has no pin.",
        "a model id such as provider/model",
        aliases=(MODELS_TASKS_ALIAS,),
    ),
    MODELS_LOCAL_TABLE: _DynamicTable(
        _choice(*MODEL_LOCAL_KEYS), _check_required_model_id, "string",
        "Providers and models declared local for local_only routing.",
        "one of providers or models",
        leaves={
            "providers": (
                _check_model_provider_list, "string_list",
                "provider names (may be empty)",
                "Provider names declared local.",
            ),
            "models": (
                _check_model_id_list, "string_list",
                "provider/model ids (may be empty)",
                "Model ids declared local.",
            ),
        },
    ),
    "reads.repeat_by_harness": _DynamicTable(
        _check_harness_name, _choice(*READ_REPEAT_POLICIES), "string",
        "Per-harness read-repeat policy; wins over [reads] repeat.",
        "one of stub, note or off",
    ),
}
_DYNAMIC_ALIASES: dict[str, str] = {
    alias: table
    for table, spec in _DYNAMIC_TABLES.items()
    for alias in spec.aliases
}
_DYNAMIC_TABLE_LOOKUP: dict[str, str] = {
    **{table: table for table in _DYNAMIC_TABLES},
    **_DYNAMIC_ALIASES,
}


def _dynamic_leaf(table: str, name: str) -> tuple[
        Callable[[Any], Any], str, str, str]:
    """The value check, type, validation text and description of a leaf."""
    spec = _DYNAMIC_TABLES[table]
    if not spec.leaves:
        return spec.value_check, spec.value_type, spec.validation, \
            spec.description
    got = spec.leaves.get(name)
    if got is None:
        message = f"unknown key {name!r} in [{table}]"
        matches = difflib.get_close_matches(
            name, sorted(spec.leaves), n=1, cutoff=0.55)
        if matches:
            message += f"; did you mean {matches[0]!r}?"
        raise SettingsError(message)
    return got


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Setting:
    """One registered setting.

    ``key`` is the API name. ``section`` and ``name`` are the canonical TOML
    location; ``aliases`` are additional accepted TOML locations. ``scope``
    names the layer that may define the value: ``user``, ``repo`` or ``both``.
    ``restart_required`` is advisory: the daemon or a reindex must run again.
    """

    key: str
    type: str
    default: Any
    scope: str
    description: str
    section: str
    name: str
    validation: str
    check: Callable[[Any], Any] = field(repr=False, compare=False)
    restart_required: bool = False
    aliases: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.type not in _TYPES:
            raise ValueError(f"{self.key}: unknown type {self.type!r}")
        if self.scope not in _SCOPES:
            raise ValueError(f"{self.key}: unknown scope {self.scope!r}")


_SETTINGS: tuple[Setting, ...] = (
    Setting(
        "index.source_dirs", "string_list", (".",), "repo",
        "Directories indexed into the graph; repository-relative.",
        section="index", name="source_dirs",
        validation="one or more repository-relative directories",
        check=_check_source_dirs, restart_required=True,
    ),
    Setting(
        "index.test_dirs", "string_list", ("tests",), "repo",
        "Directories whose test files become Test nodes.",
        section="index", name="test_dirs",
        validation="repository-relative directories (may be empty)",
        check=_check_test_dirs, restart_required=True,
    ),
    Setting(
        "index.docs", "string_list", ("README.md", "docs/**/*.md"), "repo",
        "Documentation globs ingested as Doc nodes.",
        section="index", name="docs",
        validation="repository-relative glob patterns (may be empty)",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "index.skip_dirs", "string_list", (), "repo",
        "Extra directory names skipped by the indexers.",
        section="index", name="skip_dirs",
        validation="single directory names (may be empty)",
        check=_check_skip_dirs, restart_required=True,
    ),
    Setting(
        "index.map_dirs", "string_list", (), "repo",
        "Directories scanned by the repo map, search and symbol graph; "
        "empty derives source_dirs plus test_dirs.",
        section="index", name="map_dirs",
        validation="repository-relative directories (may be empty)",
        check=_check_test_dirs, restart_required=True,
    ),
    Setting(
        "index.docs_all", "string_list", ("**/*.md",), "repo",
        "Additional documentation globs used by include_docs=\"all\".",
        section="index", name="docs_all",
        validation="repository-relative glob patterns (may be empty)",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "index.key_docs", "string_list", ("README.md",), "repo",
        "Documentation listed first in the repository brief.",
        section="index", name="key_docs",
        validation="repository-relative glob patterns (may be empty)",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "index.command_docs", "string_list", (), "repo",
        "Documentation scanned for build and test commands; empty uses "
        "key_docs.",
        section="index", name="command_docs",
        validation="repository-relative glob patterns (may be empty)",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "index.import_roots", "string_list", (), "repo",
        "Additional Python import roots; empty derives src when it exists.",
        section="index", name="import_roots",
        validation="repository-relative directories (may be empty)",
        check=_check_test_dirs, restart_required=True,
    ),
    Setting(
        "index.path_prefixes", "string_list", (), "repo",
        "First path components recognised as file mentions; empty derives "
        "them from source_dirs, test_dirs and docs.",
        section="index", name="path_prefixes",
        validation="single path components (may be empty)",
        check=_check_index_path_prefixes, restart_required=True,
    ),
    Setting(
        "index.changed_exclude", "string_list",
        ("__pycache__/", ".pytest_cache/", ".ozagia/"), "repo",
        "Path prefixes hidden from the changed-file list.",
        section="index", name="changed_exclude",
        validation="repository-relative path prefixes or globs",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "index.entrypoint_prefixes", "string_list",
        ("scripts/", "tools/", "bin/"), "repo",
        "Path prefixes that are never reported as dead code.",
        section="index", name="entrypoint_prefixes",
        validation="repository-relative path prefixes or globs",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "memory.skip_dirs", "string_list", (), "repo",
        "Additional directory names skipped by the graph build only.",
        section="memory", name="skip_dirs",
        validation="single directory names (may be empty)",
        check=_check_skip_dirs, restart_required=True,
    ),
    Setting(
        "adapters.modules", "string_list", (), "repo",
        "Opt-in project adapter modules as \"module:attr\"; never imported "
        "by reading the setting.",
        section="adapters", name="modules",
        validation="module:attr adapter names (may be empty)",
        check=_check_adapter_modules, restart_required=True,
    ),
    Setting(
        "resources.enabled", "boolean", True, "both",
        "Observe host resources and apply admission checks.",
        section="resources", name="enabled",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "resources.sample_s", "number", 2.0, "both",
        "Sampling interval for host resource observations, in seconds.",
        section="resources", name="sample_s",
        validation="a number between 0.1 and 3600",
        check=_number_between(0.1, 3600.0),
    ),
    Setting(
        "resources.watchdog", "string", "auto", "both",
        "Resource enforcement mode.",
        section="resources", name="watchdog",
        validation="one of auto, cgroup, rlimit, watch or off",
        check=_choice("auto", "cgroup", "rlimit", "watch", "off"),
    ),
    Setting(
        "resources.history", "boolean", True, "both",
        "Keep bounded run history for admission estimates.",
        section="resources", name="history",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "resources.reserve_memory_pct", "number", 10.0, "both",
        "Host memory kept free for the OS and the user, in percent.",
        section="resources", name="reserve_memory_pct",
        validation="a number between 0 and 80",
        check=_number_between(0.0, 80.0),
    ),
    Setting(
        "resources.reserve_disk_pct", "number", 0.0, "both",
        "Optional proportional disk reserve in percent; 0 disables it. "
        "Prefer reserve_disk_gb and the requested/expected disk size.",
        section="resources", name="reserve_disk_pct",
        validation="a number between 0 and 80",
        check=_number_between(0.0, 80.0),
    ),
    Setting(
        "resources.reserve_disk_gb", "number", 1.0, "both",
        "Disk space kept free for the OS and the user, in GiB.",
        section="resources", name="reserve_disk_gb",
        validation="a number between 0 and 1000000",
        check=_number_between(0.0, 1_000_000.0),
    ),
    Setting(
        "resources.min_free_memory_pct", "number", 15.0, "both",
        "Minimum free memory required before new work starts, in percent.",
        section="resources.admission", name="min_free_memory_pct",
        validation="a number between 0 and 100",
        check=_number_between(0.0, 100.0),
        aliases=(("resources", "min_free_memory_pct"),),
    ),
    Setting(
        "resources.min_free_disk_gb", "number", 2.0, "both",
        "Minimum free disk required before new work starts, in GiB.",
        section="resources.admission", name="min_free_disk_gb",
        validation="a number between 0 and 1000000",
        check=_number_between(0.0, 1_000_000.0),
        aliases=(("resources", "min_free_disk_gb"),),
    ),
    Setting(
        "resources.wait_max_s", "integer", 300, "both",
        "Longest explicit wait for resources, in seconds.",
        section="resources.admission", name="wait_max_s",
        validation="an integer between 0 and 86400",
        check=_integer_between(0, 86_400),
        aliases=(("resources", "wait_max_s"),),
    ),
    Setting(
        "resources.job_memory_mb", "integer", 2048, "both",
        "Default memory limit for a job or bounded task, in MiB.",
        section="resources.limits", name="job_memory_mb",
        validation="an integer between 1 and 16777216",
        check=_integer_between(1, 16_777_216),
        aliases=(("resources", "job_memory_mb"),),
    ),
    Setting(
        "resources.job_disk_mb", "integer", 4096, "both",
        "Default disk budget for a job or bounded task, in MiB.",
        section="resources.limits", name="job_disk_mb",
        validation="an integer between 1 and 16777216",
        check=_integer_between(1, 16_777_216),
        aliases=(("resources", "job_disk_mb"),),
    ),
    Setting(
        "resources.job_pids", "integer", 256, "both",
        "Default process-count limit for a job or bounded task.",
        section="resources.limits", name="job_pids",
        validation="an integer between 1 and 1000000",
        check=_integer_between(1, 1_000_000),
        aliases=(("resources", "job_pids"),),
    ),
    Setting(
        "worktrees.root", "string", "../ozagia-wt", "repo",
        "Default directory for feature worktrees, relative to the repository "
        "or absolute.",
        section="resources.worktrees", name="root",
        validation="a repository-relative or absolute directory path",
        check=_check_worktree_root,
        aliases=(("worktrees", "root"),),
    ),
    Setting(
        "worktrees.min_free_gb", "number", 5.0, "both",
        "Free disk required before creating or using a worktree, in GiB.",
        section="resources.worktrees", name="min_free_gb",
        validation="a number between 0 and 1000000",
        check=_number_between(0.0, 1_000_000.0),
        aliases=(("worktrees", "min_free_gb"),),
    ),
    Setting(
        "worktrees.avoid_tmpfs", "boolean", True, "both",
        "Refuse or warn when a worktree is on tmpfs.",
        section="resources.worktrees", name="avoid_tmpfs",
        validation="true or false",
        check=_check_bool,
        aliases=(("worktrees", "avoid_tmpfs"),),
    ),
    Setting(
        "reads.structured_outline_lines", "integer", 2000, "repo",
        "Line limit for a structured read with no range; 0 turns it off.",
        section="reads", name="structured_outline_lines",
        validation="an integer between 0 and 10000000",
        check=_integer_between(0, 10_000_000),
    ),
    Setting(
        "reads.structured_outline_bytes", "integer", 65_536, "repo",
        "Byte limit for a structured read with no range; 0 turns it off.",
        section="reads", name="structured_outline_bytes",
        validation="an integer between 0 and 1000000000",
        check=_integer_between(0, 1_000_000_000),
    ),
    Setting(
        "reads.outline_lines", "integer", 400, "repo",
        "Line limit for an ordinary text read with no range; 0 turns it off.",
        section="reads", name="outline_lines",
        validation="an integer between 0 and 10000000",
        check=_integer_between(0, 10_000_000),
    ),
    Setting(
        "reads.outline_bytes", "integer", 40_960, "repo",
        "Byte limit for an ordinary text read with no range; 0 turns it off.",
        section="reads", name="outline_bytes",
        validation="an integer between 0 and 1000000000",
        check=_integer_between(0, 1_000_000_000),
    ),
    Setting(
        "reads.repeat", "string", "note", "repo",
        "What a same-session re-read of an unchanged range gets.",
        section="reads", name="repeat",
        validation="one of stub, note or off",
        check=_choice(*READ_REPEAT_POLICIES),
    ),
    Setting(
        "markdown.history", "string", "history", "repo",
        "Versioned directory for dated one-off Markdown.",
        section="markdown", name="history",
        validation="a repository-relative directory, not a glob",
        check=_check_markdown_history,
    ),
    Setting(
        "markdown.history_index", "boolean", True, "repo",
        "Generate an index for the history directory.",
        section="markdown", name="history_index",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "markdown.new_file_budget", "integer", 3, "both",
        "New Markdown files allowed per session or task before a reason is "
        "required.",
        section="markdown", name="new_file_budget",
        validation="an integer between 0 and 1000",
        check=_integer_between(0, 1000),
    ),
    Setting(
        "markdown.duplicate_threshold", "number", 0.85, "both",
        "Similarity above which a new note is reported as a near-duplicate.",
        section="markdown", name="duplicate_threshold",
        validation="a number between 0 and 1",
        check=_number_between(0.0, 1.0),
    ),
    Setting(
        "markdown.root_allow", "string_list",
        ("README.md", "CHANGELOG.md", "LICENSE", "CONTRIBUTING.md",
         "AGENTS.md", "SECURITY.md"), "repo",
        "Root-level Markdown files that may exist outside the routing rules.",
        section="markdown", name="root_allow",
        validation="root-level file names",
        check=_check_root_allow,
    ),
    Setting(
        "files.ledger", "boolean", True, "both",
        "Record files created or changed by ozagia sessions.",
        section="files", name="ledger",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "files.trash", "string", ".ozagia/trash", "repo",
        "Repository-relative directory that cleanup moves files to.",
        section="files", name="trash",
        validation="a repository-relative path",
        check=_check_trash,
    ),
    Setting(
        "files.retention_days", "integer", 30, "both",
        "Days to keep scratch or trash entries before cleanup suggests "
        "removal.",
        section="files", name="retention_days",
        validation="an integer between 0 and 36500",
        check=_integer_between(0, 36_500),
    ),
    Setting(
        "models.default", "string", "", "both",
        "Default model id as provider/model; empty uses the host default.",
        section="models", name="default",
        validation="a model id, or empty for the host default",
        check=_check_model_id,
    ),
    Setting(
        "models.fallback", "string", "", "both",
        "Fallback model id used when the default is unavailable; empty "
        "disables it.",
        section="models", name="fallback",
        validation="a model id, or empty for no fallback",
        check=_check_model_id,
    ),
    Setting(
        "models.local_only", "boolean", False, "both",
        "Refuse remote model providers.",
        section="models", name="local_only",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "tasks.default_budget_tokens", "integer", 40_000, "both",
        "Default token budget for a bounded task.",
        section="tasks", name="default_budget_tokens",
        validation="an integer between 1 and 1000000000",
        check=_integer_between(1, 1_000_000_000),
    ),
    Setting(
        "tasks.max_wall_s", "integer", 900, "both",
        "Default wall-clock limit for a bounded task, in seconds.",
        section="tasks", name="max_wall_s",
        validation="an integer between 1 and 604800",
        check=_integer_between(1, 604_800),
    ),
    Setting(
        "review.min_reviewers", "integer", 1, "both",
        "Minimum independent reviewers for a review run.",
        section="review", name="min_reviewers",
        validation="an integer between 0 and 16",
        check=_integer_between(0, 16),
    ),
    Setting(
        "review.require_clean", "boolean", True, "both",
        "Require a clean worktree before review or merge checks.",
        section="review", name="require_clean",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "review.layers", "string_list", (), "repo",
        "Path prefixes from the lowest layer to the highest for layering "
        "checks.",
        section="review", name="layers",
        validation="repository-relative directories (may be empty)",
        check=_check_test_dirs, restart_required=True,
    ),
    Setting(
        "migration.python", "string", "", "repo",
        "Python source tree for the migration overlay; empty disables it.",
        section="migration", name="python",
        validation="a repository-relative directory or empty",
        check=_check_migration_path, restart_required=True,
    ),
    Setting(
        "migration.rust", "string", "", "repo",
        "Rust source tree for the migration overlay; empty disables it.",
        section="migration", name="rust",
        validation="a repository-relative directory or empty",
        check=_check_migration_path, restart_required=True,
    ),
    Setting(
        "migration.infer", "boolean", False, "repo",
        "Report name/path migration candidates; never accepts them.",
        section="migration", name="infer",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "testing.mode", "string", "affected", "both",
        "Default test-selection mode for bounded tasks.",
        section="testing", name="mode",
        validation="one of none, smoke, affected, package, all",
        check=_TEST_MODE,
    ),
    Setting(
        "testing.fallback", "string", "all", "both",
        "What a plan does when a changed file has no linked test or the graph "
        "is missing or stale.",
        section="testing", name="fallback",
        validation="one of all, refuse, affected_with_warning",
        check=_choice(*TESTING_FALLBACKS),
    ),
    Setting(
        "testing.max_tests", "integer", 50, "both",
        "Maximum number of test files a plan selects.",
        section="testing", name="max_tests",
        validation="an integer between 1 and 100000",
        check=_integer_between(1, 100_000),
    ),
    Setting(
        "testing.timeout_s", "integer", 300, "both",
        "Timeout a caller should apply to the planned test run, in seconds.",
        section="testing", name="timeout_s",
        validation="an integer between 1 and 86400",
        check=_integer_between(1, 86_400),
    ),
    Setting(
        "testing.captured", "string", "all", "both",
        "Default mode for an interactive captured pytest; off is an alias "
        "for none and disables selection.",
        section="testing", name="captured",
        validation="one of none (or off), smoke, affected, package, all",
        check=_check_captured,
        aliases=(("tests", "select"),),
    ),
    Setting(
        "testing.cache", "boolean", False, "both",
        "Skip a selected test whose inputs are unchanged since it passed.",
        section="testing", name="cache",
        validation="true or false",
        check=_check_bool,
        aliases=(("tests", "cache"),),
    ),
    Setting(
        "lint.enabled", "boolean", True, "repo",
        "Lint changed files after a handled edit; the legacy loader treats "
        "an unset value as automatic.",
        section="lint", name="enabled",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "lint.timeout_s", "number", 3.0, "repo",
        "Budget for the linter runs of one call, in seconds.",
        section="lint", name="timeout_s",
        validation="a number between 0.001 and 600",
        check=_check_lint_timeout,
    ),
    Setting(
        "lint.python", "string", "auto", "repo",
        "Python linter: auto, ruff or off.",
        section="lint", name="python",
        validation="one of auto, ruff or off",
        check=_choice(*LINT_TOOLS["python"]),
    ),
    Setting(
        "lint.rust", "string", "auto", "repo",
        "Rust linter: auto, rustfmt or off.",
        section="lint", name="rust",
        validation="one of auto, rustfmt or off",
        check=_choice(*LINT_TOOLS["rust"]),
    ),
    Setting(
        "lint.trust_project_venv", "boolean", False, "user",
        "Allow linters from inside the repository (user config only).",
        section="lint", name="trust_project_venv",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "environments.trust_project_python", "boolean", False, "user",
        "Allow running the project's own Python interpreters to probe them "
        "(user config only; docs/environments.md).",
        section="environments", name="trust_project_python",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "jobs.enabled", "boolean", False, "repo",
        "Allow background jobs in the daemon for this repository.",
        section="jobs", name="enabled",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "iac.roots", "string_list", (), "repo",
        "Explicit Terraform/OpenTofu roots.",
        section="iac", name="roots",
        validation="repository-relative directories (may be empty)",
        check=_check_test_dirs, restart_required=True,
    ),
    Setting(
        "iac.skip_globs", "string_list", (), "repo",
        "Extra IaC source files or directories to skip; built-in backup "
        "globs still apply.",
        section="iac", name="skip_globs",
        validation="repository-relative glob patterns (may be empty)",
        check=_check_docs, restart_required=True,
    ),
    Setting(
        "security.enabled", "boolean", True, "repo",
        "Enable the security and antipattern scan for this repository.",
        section="security", name="enabled",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "security.tools", "string_list", (), "repo",
        "Explicit opt-in offline security tools.",
        section="security", name="tools",
        validation="one of the fixed tool registry names",
        check=_check_security_tools,
    ),
    Setting(
        "security.allow_network", "boolean", False, "repo",
        "Allow a security tool to refresh a remote database.",
        section="security", name="allow_network",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "security.fail_on", "string", "high", "repo",
        "Severity at which a security scan reports a blocking result.",
        section="security", name="fail_on",
        validation="one of blocking, high, medium, low or never",
        check=_check_security_fail_on,
    ),
    Setting(
        "security.exclude", "string_list",
        ("tests/**", "test/**", "docs/**", "vendor/**"), "repo",
        "Path globs excluded from security findings.",
        section="security", name="exclude",
        validation="repository-relative glob patterns",
        check=_check_docs,
    ),
    Setting(
        "security.max_findings", "integer", 200, "repo",
        "Cap the number of security findings a scan reports.",
        section="security", name="max_findings",
        validation="an integer between 1 and 10000",
        check=_integer_between(1, 10_000),
    ),
    Setting(
        "security.block_secrets", "boolean", True, "repo",
        "Block staged or pushed secrets by default.",
        section="security", name="block_secrets",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "security.secret_allowlist", "string_list", (), "repo",
        "Secret-gate allowlist entries: path:, rule: or sha256: patterns.",
        section="security", name="secret_allowlist",
        validation="path:, rule: or sha256: entries",
        check=_check_security_allowlist,
    ),
    Setting(
        "security.finding_allowlist", "string_list", (), "repo",
        "Reviewed allowlist for intentional static scan findings; prefer exact "
        "sha256 finding fingerprints over broad path: or rule: entries.",
        section="security", name="finding_allowlist",
        validation="exact sha256:<16 hex> finding fingerprints (path:/rule: "
                   "accepted but discouraged)",
        check=_check_finding_allowlist,
    ),
    Setting(
        "ui.default_aperture", "string", "architecture", "both",
        "Aperture shown first in a graph view.",
        section="ui", name="default_aperture",
        validation="a lowercase aperture id",
        check=_check_aperture,
    ),
    Setting(
        "ui.theme", "string", "auto", "both",
        "Graph and console theme.",
        section="ui", name="theme",
        validation="one of auto, light or dark",
        check=_choice("auto", "light", "dark"),
    ),
    Setting(
        "hints.library", "string", "gentle", "both",
        "Library-first hints after an edit: off, gentle (new/changed "
        "symbols) or strict (also existing symbols in the edited files).",
        section="hints", name="library",
        validation="one of off, gentle or strict",
        check=_choice("off", "gentle", "strict"),
    ),
    Setting(
        "hints.max_per_edit", "integer", 2, "both",
        "Maximum library hints shown per edited file.",
        section="hints", name="max_per_edit",
        validation="an integer between 0 and 20",
        check=_integer_between(0, 20),
    ),
    Setting(
        "hints.record", "boolean", True, "both",
        "Record shown and suppressed library hints in the state directory.",
        section="hints", name="record",
        validation="true or false",
        check=_check_bool,
    ),
    Setting(
        "hints.ecosystems", "string_list",
        ("python", "javascript", "rust"), "both",
        "Ecosystems inspected for library hints; TypeScript counts as "
        "javascript.",
        section="hints", name="ecosystems",
        validation="python, javascript or rust (may be empty)",
        check=_check_ecosystems,
    ),
)


def _build_indexes() -> tuple[
        dict[str, Setting], dict[tuple[str, str], Setting], set[str]]:
    by_key: dict[str, Setting] = {}
    by_storage: dict[tuple[str, str], Setting] = {}
    sections: set[str] = set()
    for setting in _SETTINGS:
        if setting.key in by_key:
            raise RuntimeError(f"duplicate setting {setting.key!r}")
        by_key[setting.key] = setting
        for storage in ((setting.section, setting.name), *setting.aliases):
            if storage in by_storage:
                raise RuntimeError(f"duplicate TOML location {storage!r}")
            by_storage[storage] = setting
            sections.add(storage[0])
    return by_key, by_storage, sections


_BY_KEY, _BY_STORAGE, _KNOWN_SECTIONS = _build_indexes()
_KNOWN_SECTIONS |= set(_DYNAMIC_TABLES) | set(_DYNAMIC_ALIASES)
_ENV_BY_KEY = {key: name for name, key in ENV_SETTINGS.items()}
_KEY_CANDIDATES = sorted(
    set(_BY_KEY) | {f"{section}.{name}" for section, name in _BY_STORAGE}
    | set(_DYNAMIC_TABLE_LOOKUP))


# --------------------------------------------------------------------------- #
# locations
# --------------------------------------------------------------------------- #
def _resolve_root(root: str | Path | None) -> Path:
    return Path(root).resolve() if root is not None else repo_root()


def repo_config_path(root: str | Path | None = None) -> Path:
    """``<root>/ozagia/config.toml`` (the versioned repository config)."""
    return _resolve_root(root) / REPO_CONFIG_DIRNAME / REPO_CONFIG_FILENAME


def user_config_path() -> Path:
    """``$OZAGIA_USER_CONFIG`` or ``~/.config/ozagia/config.toml``."""
    env = os.environ.get(ENV_USER_CONFIG)
    if env:
        return Path(env).expanduser().resolve()
    try:
        home = Path.home()
    except RuntimeError as exc:  # pragma: no cover - unusual environment
        raise SettingsError(f"cannot determine the home directory: {exc}") from exc
    return (home / ".config" / REPO_CONFIG_DIRNAME / REPO_CONFIG_FILENAME).resolve()


def locations(root: str | Path | None = None) -> dict[str, Any]:
    """The config/state locations and whether the config files exist."""
    root_p = _resolve_root(root)
    repo = repo_config_path(root_p)
    user = user_config_path()
    return {
        "root": str(root_p),
        "repo_config": str(repo),
        "repo_config_exists": repo.is_file(),
        "user_config": str(user),
        "user_config_exists": user.is_file(),
        "state_dir": str(state_dir(root_p)),
    }


# --------------------------------------------------------------------------- #
# reading and validation
# --------------------------------------------------------------------------- #
def _suggest_key(text: str) -> str | None:
    matches = difflib.get_close_matches(text, _KEY_CANDIDATES, n=1,
                                        cutoff=0.55)
    return matches[0] if matches else None


def _dynamic_setting(text: str) -> Setting | None:
    """A synthesized setting for one dynamic table entry, or None.

    The key is returned in its canonical form: ``models.by_task_class.foo``
    resolves to ``models.tasks.foo``. Read and write callers use the same
    canonical key, while the TOML location stays wherever the file put it.
    """
    matched: str | None = None
    for candidate in _DYNAMIC_TABLE_LOOKUP:
        prefix = candidate + "."
        if text.startswith(prefix) and (
                matched is None or len(candidate) > len(matched)):
            matched = candidate
    if matched is None:
        return None
    table = _DYNAMIC_TABLE_LOOKUP[matched]
    spec = _DYNAMIC_TABLES[table]
    name = text[len(matched) + 1:]
    try:
        name = spec.key_check(name)
    except ValueError as exc:
        raise SettingsError(f"{text}: {exc}") from None
    try:
        value_check, value_type, validation, description = _dynamic_leaf(
            table, name)
    except SettingsError as exc:
        raise SettingsError(f"{text}: {exc}") from None
    default = () if value_type == "string_list" else ""
    return Setting(
        key=f"{table}.{name}", type=value_type, default=default,
        scope="both", description=description, section=table, name=name,
        validation=validation, check=value_check,
    )


def _setting_for_key(key: Any) -> Setting:
    if not isinstance(key, str) or not key.strip():
        raise SettingsError("a setting key must be a non-empty string")
    text = key.strip()
    setting = _BY_KEY.get(text)
    if setting is None and "." in text:
        section, _, name = text.rpartition(".")
        setting = _BY_STORAGE.get((section, name))
    if setting is None:
        setting = _dynamic_setting(text)
    if setting is None:
        message = f"unknown setting {text!r}"
        suggestion = _suggest_key(text)
        if suggestion:
            message += f"; did you mean {suggestion!r}?"
        raise SettingsError(message)
    return setting


def _validate(setting: Setting, value: Any, *, where: str) -> Any:
    try:
        return setting.check(value)
    except SettingsError:
        raise
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{where}: {exc}") from exc


def _json_value(setting: Setting, value: Any) -> Any:
    if setting.type == "string_list":
        return list(value)
    if setting.type == "number":
        return float(value)
    return value


def _coerce_text(setting: Setting, text: str, *, where: str) -> Any:
    if setting.type == "string":
        return _validate(setting, text, where=where)
    if setting.type == "integer":
        try:
            value = int(text.strip(), 10)
        except (TypeError, ValueError):
            raise SettingsError(
                f"{where}: must be an integer, got {text!r}") from None
        return _validate(setting, value, where=where)
    if setting.type == "number":
        try:
            value = float(text.strip())
        except (TypeError, ValueError):
            raise SettingsError(
                f"{where}: must be a number, got {text!r}") from None
        return _validate(setting, value, where=where)
    if setting.type == "boolean":
        lowered = text.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            value = True
        elif lowered in {"false", "0", "no", "off"}:
            value = False
        else:
            raise SettingsError(
                f"{where}: must be true or false, got {text!r}")
        return _validate(setting, value, where=where)
    if setting.type == "string_list":
        return _validate(setting, _parse_list_text(text), where=where)
    raise SettingsError(f"{where}: unsupported setting type {setting.type!r}")


def _parse_list_text(text: str) -> list[Any]:
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            data = tomllib.loads(f"value = {stripped}\n")
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"invalid list: {exc}") from exc
        value = data.get("value")
        if not isinstance(value, list):
            raise SettingsError("must be a list")
        return value
    items = []
    for part in stripped.split(","):
        item = part.strip()
        if len(item) >= 2 and item[0] == item[-1] and item[0] in "'\"":
            item = item[1:-1]
        if item:
            items.append(item)
    return items


def _coerce_value(setting: Setting, value: Any, *, where: str) -> Any:
    if setting.type == "string_list" and isinstance(value, str):
        return _validate(setting, _parse_list_text(value), where=where)
    if setting.type != "string" and isinstance(value, str):
        return _coerce_text(setting, value, where=where)
    return _validate(setting, value, where=where)


def _read_toml(path: Path) -> tuple[dict[str, Any], str]:
    if path.is_dir():
        raise SettingsError(f"{path}: is a directory, not a TOML file")
    if not path.exists():
        return {}, ""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SettingsError(f"{path}: {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SettingsError(f"{path}: not UTF-8: {exc}") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path}: {exc}") from exc
    return data, text


def _is_known_table(dotted: str) -> bool:
    if dotted in _DYNAMIC_TABLE_LOOKUP:
        return True
    return any(dotted == section or section.startswith(dotted + ".")
               for section in _KNOWN_SECTIONS)


def _unknown_section(path: Path, dotted: str) -> str:
    message = f"{path}: unknown section [{dotted}]"
    matches = difflib.get_close_matches(dotted, sorted(_KNOWN_SECTIONS), n=1,
                                        cutoff=0.55)
    if matches:
        message += f"; did you mean [{matches[0]}]?"
    return message


def _unknown_leaf(path: Path, dotted: str) -> str:
    message = f"{path}: unknown setting {dotted!r}"
    suggestion = _suggest_key(dotted)
    if suggestion:
        message += f"; did you mean {suggestion!r}?"
    return message


def _parse_layer(data: Mapping[str, Any], path: Path, layer: str) -> tuple[
        dict[str, Any], dict[str, tuple[str, str]]]:
    """Validate one TOML layer and return values plus their TOML locations."""
    values: dict[str, Any] = {}
    where_defined: dict[str, str] = {}
    locations: dict[str, tuple[str, str]] = {}
    dynamic_seen: dict[str, str] = {}

    def read_leaf(prefix: str, name: str, dotted: str, raw: Any) -> None:
        """Read one registry leaf with the normal scope and duplicate checks."""
        setting = _BY_STORAGE.get((prefix, name))
        if setting is None:
            raise SettingsError(_unknown_leaf(path, dotted))
        if setting.scope != "both" and setting.scope != layer:
            raise SettingsError(
                f"{path}: [{dotted}] ({setting.key}) is "
                f"{setting.scope}-only and cannot be set in the "
                f"{layer} config")
        if setting.key in values:
            raise SettingsError(
                f"{path}: setting {setting.key!r} is defined twice: "
                f"[{where_defined[setting.key]}] and [{dotted}]")
        values[setting.key] = _validate(
            setting, raw, where=f"{path}: [{dotted}] ({setting.key})")
        where_defined[setting.key] = dotted
        locations[setting.key] = (prefix, name)

    def walk(table: Mapping[str, Any], prefix: str) -> None:
        for name, raw in table.items():
            if not isinstance(name, str):
                raise SettingsError(f"{path}: TOML keys must be strings")
            dotted = f"{prefix}.{name}" if prefix else name
            if isinstance(raw, Mapping):
                # Project-model sections hold named project entries beside
                # ordinary settings (for example
                # [environments] trust_project_python and [environments.dev]).
                # Read the real registry leaves and skip the named entries.
                if not prefix and dotted in _PROJECT_MODEL_SECTIONS:
                    for leaf, leaf_raw in raw.items():
                        if not isinstance(leaf, str):
                            raise SettingsError(
                                f"{path}: TOML keys must be strings")
                        leaf_dotted = f"{dotted}.{leaf}"
                        if (dotted, leaf) not in _BY_STORAGE:
                            continue
                        if isinstance(leaf_raw, Mapping):
                            raise SettingsError(
                                f"{path}: [{leaf_dotted}] must be a value, "
                                "not a table")
                        read_leaf(dotted, leaf, leaf_dotted, leaf_raw)
                    continue
                # A top-level table owned by another module (for example
                # [tools], read by ozagia.core.toolchain) is not a settings
                # group. Skip it instead of reporting its keys as unknown.
                if (not prefix and dotted in _OWNED_SECTIONS
                        and not _is_known_table(dotted)):
                    continue
                if (prefix, name) in _BY_STORAGE:
                    raise SettingsError(
                        f"{path}: [{dotted}] must be a value, not a table")
                canonical = _DYNAMIC_TABLE_LOOKUP.get(dotted)
                if canonical is not None:
                    spec = _DYNAMIC_TABLES[canonical]
                    previous = dynamic_seen.get(canonical)
                    if previous is not None:
                        raise SettingsError(
                            f"{path}: [{previous}] and [{dotted}] define the "
                            "same settings; use one")
                    dynamic_seen[canonical] = dotted
                    for leaf, leaf_raw in raw.items():
                        if not isinstance(leaf, str):
                            raise SettingsError(
                                f"{path}: TOML keys must be strings")
                        try:
                            leaf_name = spec.key_check(leaf)
                        except ValueError as exc:
                            raise SettingsError(
                                f"{path}: [{dotted}].{leaf}: {exc}") from None
                        try:
                            value_check, _type, _validation, _description = (
                                _dynamic_leaf(canonical, leaf_name))
                        except SettingsError as exc:
                            raise SettingsError(f"{path}: {exc}") from None
                        key = f"{canonical}.{leaf_name}"
                        if key in values:
                            raise SettingsError(
                                f"{path}: setting {key!r} is defined twice: "
                                f"[{where_defined[key]}] and "
                                f"[{dotted}.{leaf_name}]")
                        try:
                            values[key] = value_check(leaf_raw)
                        except ValueError as exc:
                            raise SettingsError(
                                f"{path}: [{dotted}].{leaf_name}: {exc}"
                            ) from None
                        where_defined[key] = f"{dotted}.{leaf_name}"
                        locations[key] = (dotted, leaf_name)
                    continue
                if not _is_known_table(dotted):
                    raise SettingsError(_unknown_section(path, dotted))
                walk(raw, dotted)
                continue
            if _is_known_table(dotted):
                raise SettingsError(f"{path}: [{dotted}] must be a table")
            read_leaf(prefix, name, dotted, raw)

    walk(data, "")
    return values, locations


# --------------------------------------------------------------------------- #
# TOML text editing
# --------------------------------------------------------------------------- #
_PLAIN_HEADER = re.compile(r"^[ \t]*\[(?P<path>[^\[\]]+)\][ \t]*(?:#.*)?\Z")
_ARRAY_HEADER = re.compile(r"^[ \t]*\[\[.*\]\][ \t]*(?:#.*)?\Z")


def _newline_for(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf and crlf >= lf and crlf >= cr:
        return "\r\n"
    if cr and cr > lf and cr > crlf:
        return "\r"
    return "\n"


def _parse_dotted_key(raw: str) -> tuple[str, ...]:
    parts: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    escaped = False
    index = 0
    while index < len(raw):
        char = raw[index]
        if quote is not None:
            if escaped:
                buffer.append(char)
                escaped = False
            elif quote == '"' and char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            else:
                buffer.append(char)
        elif char in "'\"":
            quote = char
        elif char == ".":
            part = "".join(buffer).strip()
            if not part:
                raise ValueError("empty key part")
            parts.append(part)
            buffer = []
        else:
            buffer.append(char)
        index += 1
    if quote is not None:
        raise ValueError("unterminated quoted key")
    part = "".join(buffer).strip()
    if not part:
        raise ValueError("empty key part")
    parts.append(part)
    return tuple(parts)


def _assignment(line: str) -> tuple[str, int] | None:
    body = line.rstrip("\r\n")
    quote: str | None = None
    escaped = False
    for index, char in enumerate(body):
        if quote is not None:
            if escaped:
                escaped = False
            elif quote == '"' and char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
        elif char == "#":
            return None
        elif char == "=":
            left = body[:index].strip()
            if not left:
                return None
            try:
                parts = _parse_dotted_key(left)
            except ValueError:
                return None
            return ".".join(parts), index
    return None


def _value_end(lines: list[str], start: int, equals: int) -> int:
    """The last line of the value that starts at ``lines[start][equals]``."""
    square = 0
    curly = 0
    string: str | None = None
    escaped = False
    for index in range(start, len(lines)):
        line = lines[index]
        begin = equals + 1 if index == start else 0
        end = len(line)
        while end > begin and line[end - 1] in "\r\n":
            end -= 1
        position = begin
        while position < end:
            char = line[position]
            if string is not None:
                if string in ("'''", '"""'):
                    if line.startswith(string, position):
                        string = None
                        position += 3
                        continue
                    if string == '"""' and char == "\\":
                        position += 2
                        continue
                    position += 1
                    continue
                if escaped:
                    escaped = False
                    position += 1
                    continue
                if string == '"' and char == "\\":
                    escaped = True
                    position += 1
                    continue
                if char == string:
                    string = None
                position += 1
                continue
            if char == "#":
                break
            if char in "'\"":
                if line.startswith(char * 3, position):
                    string = char * 3
                    position += 3
                    continue
                string = char
                position += 1
                continue
            if char == "[":
                square += 1
            elif char == "]":
                square -= 1
            elif char == "{":
                curly += 1
            elif char == "}":
                curly -= 1
            position += 1
        if string is None and square == 0 and curly == 0:
            return index
    return len(lines) - 1


def _trailing_comment(line: str, equals: int) -> str:
    """A comment after a single-line value, or "" (strings are respected)."""
    body = line.rstrip("\r\n")
    string: str | None = None
    escaped = False
    position = equals + 1
    while position < len(body):
        char = body[position]
        if string is not None:
            if string in ("'''", '"""'):
                if body.startswith(string, position):
                    string = None
                    position += 3
                    continue
                if string == '"""' and char == "\\":
                    position += 2
                    continue
                position += 1
                continue
            if escaped:
                escaped = False
                position += 1
                continue
            if string == '"' and char == "\\":
                escaped = True
                position += 1
                continue
            if char == string:
                string = None
            position += 1
            continue
        if char == "#":
            return body[position:]
        if char in "'\"":
            if body.startswith(char * 3, position):
                string = char * 3
                position += 3
                continue
            string = char
            position += 1
            continue
        position += 1
    return ""


def _headers(lines: list[str]) -> list[tuple[int, tuple[str, ...] | None]]:
    found: list[tuple[int, tuple[str, ...] | None]] = []
    index = 0
    while index < len(lines):
        body = lines[index].rstrip("\r\n")
        match = _PLAIN_HEADER.match(body)
        if match:
            try:
                found.append((index, _parse_dotted_key(match.group("path"))))
            except ValueError:
                found.append((index, None))
            index += 1
            continue
        if _ARRAY_HEADER.match(body):
            found.append((index, None))
            index += 1
            continue
        assignment = _assignment(lines[index])
        if assignment is not None:
            _, equals = assignment
            index = _value_end(lines, index, equals) + 1
            continue
        index += 1
    return found


def _section_bounds(
        lines: list[str], headers: list[tuple[int, tuple[str, ...] | None]],
        section: str) -> tuple[int, int] | None:
    target = tuple(section.split("."))
    for position, (line, path) in enumerate(headers):
        if path != target:
            continue
        start = line + 1
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        return start, end
    return None


def _iter_assignments(
        lines: list[str], start: int, end: int) -> Iterable[tuple[int, int, str]]:
    index = start
    while index < end:
        assignment = _assignment(lines[index])
        if assignment is None:
            index += 1
            continue
        name, equals = assignment
        last = _value_end(lines, index, equals)
        yield index, last, name
        index = last + 1


def _render_value(setting: Setting, value: Any) -> str:
    if setting.type == "boolean":
        return "true" if value else "false"
    if setting.type == "integer":
        return str(value)
    if setting.type == "number":
        return repr(float(value))
    if setting.type == "string":
        return json.dumps(value, ensure_ascii=False)
    if setting.type == "string_list":
        return "[" + ", ".join(
            json.dumps(item, ensure_ascii=False) for item in value) + "]"
    raise SettingsError(f"{setting.key}: unsupported type {setting.type!r}")


def _render_name(name: str) -> str:
    """A TOML bare key when possible, else a quoted key."""
    if re.fullmatch(r"[A-Za-z0-9_-]+", name):
        return name
    return json.dumps(name, ensure_ascii=False)


def _append_section(lines: list[str], section: str, name: str,
                    rendered: str, newline: str) -> None:
    if lines:
        if not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        if lines[-1].strip():
            lines.append(newline)
    lines.append(f"[{section}]{newline}")
    lines.append(f"{_render_name(name)} = {rendered}{newline}")


def _apply_setting(text: str, section: str, name: str, setting: Setting,
                   value: Any) -> str:
    newline = _newline_for(text)
    lines = text.splitlines(keepends=True)
    rendered = _render_value(setting, value)
    rendered_name = _render_name(name)
    headers = _headers(lines)
    bounds = _section_bounds(lines, headers, section)
    if bounds is None:
        _append_section(lines, section, name, rendered, newline)
        return "".join(lines)
    start, end = bounds
    existing = None
    insert_after = start - 1
    for first, last, assigned in _iter_assignments(lines, start, end):
        insert_after = last
        if assigned == name:
            existing = (first, last)
            break
    if existing is not None:
        first, last = existing
        suffix = ""
        if first == last:
            assignment = _assignment(lines[first])
            if assignment is not None:
                comment = _trailing_comment(lines[first], assignment[1])
                if comment:
                    suffix = f"  {comment}"
        lines[first:last + 1] = [
            f"{rendered_name} = {rendered}{suffix}{newline}"]
    else:
        position = insert_after + 1
        if position > 0 and not lines[position - 1].endswith(("\n", "\r")):
            lines[position - 1] += newline
        lines.insert(position, f"{rendered_name} = {rendered}{newline}")
    return "".join(lines)


def _unified_diff(path: Path, old_text: str, new_text: str) -> str:
    if old_text == new_text:
        return ""
    return "".join(difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=str(path), tofile=str(path),
    ))


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, text: str) -> None:
    # Settings writes are not target code edits: they may target the user
    # config outside the repository, and the versioned repository config's
    # history is git. A state-dir backup from edit/txn.py would be the wrong
    # destination, so this uses a same-directory temp file and os.replace.
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        temp_path = Path(temporary)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(text.encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            mode = (stat.S_IMODE(path.stat().st_mode)
                    if path.exists() else 0o644)
            os.chmod(temp_path, mode)
            os.replace(temp_path, path)
            _fsync_directory(path.parent)
        except BaseException:
            try:
                temp_path.unlink()
            except OSError:
                pass
            raise
    except OSError as exc:
        raise SettingsError(f"cannot write {path}: {exc}") from exc


@contextmanager
def _settings_write_lock(path: Path, *, root: str | Path | None,
                         scope: str):
    """Serialize cooperating Ozagia writers for one settings file.

    The persistent lock file is owner-only. Advisory file locks only
    coordinate Ozagia writers that use this helper; they cannot fence an
    unrelated process in the final check-to-replace window.
    """
    try:
        import fcntl
    except ImportError:
        fcntl = None
        try:
            import msvcrt
        except ImportError as exc:
            raise SettingsError(
                "settings writes need OS file locking on this platform") from exc
    else:
        msvcrt = None

    lock_path = _settings_lock_path(path, root=root, scope=scope)
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    handle = None
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o600)
        handle = os.fdopen(descriptor, "r+b")
        descriptor = -1
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        else:
            assert msvcrt is not None
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            else:
                assert msvcrt is not None
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        if handle is not None:
            handle.close()
        elif descriptor >= 0:
            os.close(descriptor)


def _settings_lock_path(path: Path, *, root: str | Path | None,
                        scope: str) -> Path:
    """Keep project lock data under .ozagia; user locks sit by their config."""
    if scope == "repo":
        assert root is not None
        return state_path(root, "settings", "write.lock")
    return path.with_name(f".{path.name}.ozagia.lock")


def _settings_target_path(root: str | Path | None, scope: str,
                          user_config: str | Path | None = None) -> Path:
    if scope not in {"repo", "user"}:
        raise SettingsError(f"scope must be 'repo' or 'user', got {scope!r}")
    root_p = _resolve_root(root)
    if scope == "repo":
        if user_config is not None:
            raise SettingsError("user_config is only valid with scope='user'")
        if not root_p.is_dir():
            raise SettingsError(f"repository root does not exist: {root_p}")
        path = repo_config_path(root_p)
    elif user_config is not None:
        path = Path(user_config).expanduser()
    else:
        path = user_config_path()
    return path.resolve()


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def schema() -> list[dict[str, Any]]:
    """The registry as plain data, in display order."""
    result = []
    for setting in _SETTINGS:
        result.append({
            "key": setting.key,
            "group": setting.key.split(".", 1)[0],
            "type": setting.type,
            "default": _json_value(setting, setting.default),
            "scope": setting.scope,
            "description": setting.description,
            "validation": setting.validation,
            "restart_required": setting.restart_required,
            "section": setting.section,
            "name": setting.name,
            "aliases": [f"{section}.{name}" for section, name in setting.aliases],
            "env": _ENV_BY_KEY.get(setting.key),
        })
    return result


def _record(setting: Setting, value: Any, source: str) -> dict[str, Any]:
    return {
        "key": setting.key,
        "value": _json_value(setting, value),
        "source": source,
        "type": setting.type,
        "scope": setting.scope,
        "default": _json_value(setting, setting.default),
        "description": setting.description,
        "validation": setting.validation,
        "restart_required": setting.restart_required,
        "section": setting.section,
    }


def values(root: str | Path | None = None, *,
           overrides: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Every setting with its value and source.

    Reads only: this function never creates ``ozagia/`` or ``.ozagia/``.
    """
    root_p = _resolve_root(root)
    user_path = user_config_path()
    repo_path = repo_config_path(root_p)
    user_data, _ = _read_toml(user_path)
    repo_data, _ = _read_toml(repo_path)
    user_values, _ = _parse_layer(user_data, user_path, "user")
    repo_values, _ = _parse_layer(repo_data, repo_path, "repo")

    result: dict[str, dict[str, Any]] = {}
    for setting in _SETTINGS:
        value = _json_value(setting, setting.default)
        source = "default"
        if setting.key in user_values:
            value = user_values[setting.key]
            source = "user"
        if setting.key in repo_values:
            value = repo_values[setting.key]
            source = "repo"
        result[setting.key] = _record(setting, value, source)

    # Open-ended override tables: every entry present in a layer is reported
    # as a setting of its own. They have no built-in default.
    for key in sorted(set(user_values) | set(repo_values)):
        if key in result:
            continue
        setting = _dynamic_setting(key)
        if setting is None:
            continue
        value = setting.default
        source = "default"
        if key in user_values:
            value = user_values[key]
            source = "user"
        if key in repo_values:
            value = repo_values[key]
            source = "repo"
        result[key] = _record(setting, value, source)

    for variable, key in ENV_SETTINGS.items():
        if variable not in os.environ:
            continue
        setting = _BY_KEY[key]
        value = _coerce_text(setting, os.environ[variable],
                             where=f"${variable} ({key})")
        result[key] = _record(setting, value, "env")

    if overrides is not None:
        if not isinstance(overrides, Mapping):
            raise SettingsError(
                "overrides must be a mapping of setting key to value")
        for key, raw in overrides.items():
            setting = _setting_for_key(key)
            value = _coerce_value(setting, raw, where=f"override {key}")
            result[setting.key] = _record(setting, value, "override")
    return result


def get(root: str | Path | None, key: str, *,
        overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One setting with its value and source."""
    setting = _setting_for_key(key)
    items = values(root, overrides=overrides)
    if setting.key in items:
        return items[setting.key]
    # An open-ended override entry that is not present in any layer.
    return _record(setting, setting.default, "default")


def testing_overrides(root: str | Path | None = None) -> dict[
        str, dict[str, str]]:
    """The open-ended ``[testing.tasks]`` and ``[testing.paths]`` tables.

    Values are validated test-selection modes. User entries are overlaid by
    repository entries, matching the registry's precedence. The returned
    dictionaries preserve TOML order, which matters for path globs.
    """
    root_p = _resolve_root(root)
    user_data, _ = _read_toml(user_config_path())
    repo_data, _ = _read_toml(repo_config_path(root_p))
    user_values, _ = _parse_layer(user_data, user_config_path(), "user")
    repo_values, _ = _parse_layer(
        repo_data, repo_config_path(root_p), "repo")
    tables: dict[str, dict[str, str]] = {"tasks": {}, "paths": {}}
    # Repository entries come first so they win both for the same key and
    # when a repository glob and a user glob both match a path.
    for layer_values in (repo_values, user_values):
        for table, name in ((TESTING_TASKS_TABLE, "tasks"),
                            (TESTING_PATHS_TABLE, "paths")):
            prefix = table + "."
            for key, value in layer_values.items():
                if key.startswith(prefix):
                    tables[name].setdefault(key[len(prefix):], value)
    return tables


def model_overrides(root: str | Path | None = None) -> dict[str, Any]:
    """The open-ended ``[models.tasks]`` and ``[models.local]`` tables.

    ``tasks`` maps a task class to its model id; repository entries override
    user entries for the same class. ``local`` holds the union of declared
    local providers and model ids, sorted for a deterministic result. The
    shape matches ``ozagia.core.models.ModelSettings``; ``models`` uses the
    same validation through its own loader.
    """
    root_p = _resolve_root(root)
    user_path = user_config_path()
    repo_path = repo_config_path(root_p)
    user_data, _ = _read_toml(user_path)
    repo_data, _ = _read_toml(repo_path)
    user_values, _ = _parse_layer(user_data, user_path, "user")
    repo_values, _ = _parse_layer(repo_data, repo_path, "repo")
    tasks: dict[str, str] = {}
    providers: set[str] = set()
    models: set[str] = set()
    for layer_values in (user_values, repo_values):
        for key, value in layer_values.items():
            if key.startswith(MODELS_TASKS_TABLE + "."):
                tasks[key[len(MODELS_TASKS_TABLE) + 1:]] = value
            elif key == f"{MODELS_LOCAL_TABLE}.providers":
                providers.update(value)
            elif key == f"{MODELS_LOCAL_TABLE}.models":
                models.update(value)
    return {
        "tasks": dict(sorted(tasks.items())),
        "local": {
            "providers": sorted(providers),
            "models": sorted(models),
        },
    }


def layer_values(root: str | Path | None = None, *,
                 scope: str = "repo") -> dict[str, Any]:
    """The values defined in one config layer, without defaults or env.

    ``scope="repo"`` reads ``<root>/ozagia/config.toml``; ``scope="user"``
    reads the user config. This is the exact file layer, so callers can tell
    a repository conflict from a user or environment override.
    """
    if scope not in {"repo", "user"}:
        raise SettingsError(f"scope must be 'repo' or 'user', got {scope!r}")
    root_p = _resolve_root(root)
    path = repo_config_path(root_p) if scope == "repo" else user_config_path()
    data, _ = _read_toml(path)
    values, _ = _parse_layer(data, path, scope)
    return values


def validate_value(key: str, value: Any) -> Any:
    """Validate one value against the registry and return its normalized form."""
    setting = _setting_for_key(key)
    return _coerce_value(setting, value, where=setting.key)


def validate_file_value(key: str, value: Any, *, where: str = "") -> Any:
    """Validate one raw TOML value without the CLI string coercion.

    File layers are strict about types: a TOML string is not accepted where
    the registry declares a string_list. ``where`` names the file and table in
    error messages.
    """
    setting = _setting_for_key(key)
    return _validate(setting, value, where=where or setting.key)


def _prepare_values(root: str | Path | None, values: Mapping[str, Any],
                    scope: str = "repo", *,
                    old_text: str | None = None) -> dict[str, Any]:
    """Validate several settings and render the write, without writing.

    ``old_text`` lets a caller that already read the target (for example the
    migration, which must cover both files in its token) render against that
    exact text. It is internal, but keeps every settings write on one writer.
    """
    if scope not in {"repo", "user"}:
        raise SettingsError(f"scope must be 'repo' or 'user', got {scope!r}")
    if not isinstance(values, Mapping) or not values:
        raise SettingsError("values must be a non-empty mapping of setting keys")
    root_p = _resolve_root(root)
    if scope == "repo":
        if not root_p.is_dir():
            raise SettingsError(f"repository root does not exist: {root_p}")
        path = repo_config_path(root_p)
    else:
        path = user_config_path()
    path = path.resolve()

    cleaned: dict[str, Any] = {}
    settings: dict[str, Setting] = {}
    for raw_key, raw_value in values.items():
        setting = _setting_for_key(raw_key)
        if setting.scope != "both" and setting.scope != scope:
            raise SettingsError(
                f"{setting.key} is {setting.scope}-only; "
                f"use scope={setting.scope!r}")
        if setting.key in cleaned:
            raise SettingsError(f"setting {setting.key!r} is given twice")
        cleaned[setting.key] = _coerce_value(
            setting, raw_value, where=f"[] {setting.key}")
        settings[setting.key] = setting

    if old_text is None:
        data, old_text = _read_toml(path)
    else:
        try:
            data = tomllib.loads(old_text) if old_text.strip() else {}
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"{path}: {exc}") from exc
    layer, locations = _parse_layer(data, path, scope)
    existed = path.is_file()
    new_text = old_text
    written: dict[str, Any] = {}
    for key, value in cleaned.items():
        if key in layer and layer[key] == value:
            continue
        setting = settings[key]
        section, name = locations.get(key, (setting.section, setting.name))
        new_text = _apply_setting(new_text, section, name, setting, value)
        written[key] = value

    changed = new_text != old_text
    if changed:
        try:
            new_data = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"{path}: cannot update in place ({exc})") from exc
        new_layer, _ = _parse_layer(new_data, path, scope)
        for key, value in cleaned.items():
            if key in written and new_layer.get(key) != value:
                raise SettingsError(
                    f"{path}: cannot write {key} without changing its meaning")
        for other_key, other_value in layer.items():
            if other_key not in written and new_layer.get(other_key) != other_value:
                raise SettingsError(
                    f"{path}: cannot write the settings without changing "
                    f"{other_key}")
        unexpected = set(new_layer) - set(layer) - set(written)
        if unexpected:
            raise SettingsError(
                f"{path}: the update would also add {sorted(unexpected)[0]!r}")

    return {
        "path": path,
        "scope": scope,
        "old_text": old_text,
        "new_text": new_text,
        "existed": existed,
        "changed": changed,
        "cleaned": cleaned,
        "settings": settings,
        "written": written,
        "layer": layer,
    }


def set_values(root: str | Path | None, values: Mapping[str, Any],
               scope: str = "repo", dry_run: bool = True) -> dict[str, Any]:
    """Set several settings, serializing every write against the file lock."""
    if dry_run:
        return _set_values_unlocked(root, values, scope, dry_run=True)
    path = _settings_target_path(root, scope)
    lock_root = _resolve_root(root) if scope == "repo" else None
    with _settings_write_lock(path, root=lock_root, scope=scope):
        return _set_values_unlocked(root, values, scope, dry_run=False)


def preview_values(root: str | Path | None, values: Mapping[str, Any], *,
                   scope: str = "repo") -> dict[str, Any]:
    """Render a typed settings proposal and return only its digests and diff."""
    if scope != "repo":
        raise SettingsError("transaction previews currently support repo scope only")
    path = _settings_target_path(root, scope)
    lock_root = _resolve_root(root)
    with _settings_write_lock(path, root=lock_root, scope=scope):
        before = path.read_bytes() if path.is_file() else b""
        try:
            old_text = before.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SettingsError(f"{path}: not UTF-8: {exc}") from exc
        prepared = _prepare_values(root, values, scope, old_text=old_text)
        after = prepared["new_text"].encode("utf-8")
        return {
            "schema": SCHEMA,
            "scope": scope,
            "config_ref": "ozagia/config.toml",
            "preimage_exists": path.is_file(),
            "proposal_exists": path.is_file() or prepared["changed"],
            "preimage_sha256": hashlib.sha256(before).hexdigest(),
            "proposal_sha256": hashlib.sha256(after).hexdigest(),
            "changed": prepared["changed"],
            "diff": _unified_diff(path, old_text, prepared["new_text"]),
        }


def _set_values_unlocked(root: str | Path | None,
                         values: Mapping[str, Any], scope: str = "repo", *,
                         dry_run: bool) -> dict[str, Any]:
    """Validate and write several settings in one atomic update.

    Existing keys keep their TOML location (including aliases); new keys use
    the canonical section. Values already equal to the file's value are left
    alone. A preview (the default) changes nothing. Unrelated TOML and
    comments are preserved.
    """
    prepared = _prepare_values(root, values, scope)
    path = prepared["path"]
    old_text = prepared["old_text"]
    new_text = prepared["new_text"]
    changed = prepared["changed"]
    written = prepared["written"]
    cleaned = prepared["cleaned"]
    settings = prepared["settings"]
    layer = prepared["layer"]
    existed = prepared["existed"]

    applied = False
    if not dry_run and changed:
        if _read_toml(path)[1] != old_text:
            raise SettingsError(
                f"{path}: changed since it was read; preview again")
        _atomic_write(path, new_text)
        applied = True
    return {
        "schema": SCHEMA,
        "scope": scope,
        "path": str(path),
        "exists": existed,
        "dry_run": dry_run,
        "changed": changed,
        "applied": applied,
        "created": not existed and applied,
        "values": {key: _json_value(settings[key], value)
                   for key, value in cleaned.items()},
        "written": {key: _json_value(settings[key], value)
                    for key, value in written.items()},
        "skipped": {key: _json_value(settings[key], value)
                    for key, value in cleaned.items()
                    if key not in written},
        "old": {key: _json_value(settings[key], layer[key])
                for key in cleaned if key in layer},
        "diff": _unified_diff(path, old_text, new_text),
    }


def set_values_if_digest(
        root: str | Path | None, values: Mapping[str, Any],
        expected_sha256: str, *, scope: str = "repo",
        expected_proposal_sha256: str | None = None,
        expected_exists: bool | None = None) -> dict[str, Any]:
    """Write typed repository settings only when the exact preimage matches.

    The expected digest is checked while holding the same advisory lock used
    by :func:`set_value` and :func:`set_values`. This serializes cooperating
    Ozagia writers. An unrelated process can still race the final check and
    atomic replace; portable filesystem APIs do not provide a universal CAS.
    User-scope writes are deliberately unsupported by this first primitive.
    """
    if scope != "repo":
        raise SettingsError("conditional settings writes support repo scope only")
    if (not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_sha256)):
        raise SettingsError("expected_sha256 must be a lowercase SHA-256 digest")
    if (expected_proposal_sha256 is not None
            and (not isinstance(expected_proposal_sha256, str)
                 or len(expected_proposal_sha256) != 64
                 or any(char not in "0123456789abcdef"
                        for char in expected_proposal_sha256))):
        raise SettingsError(
            "expected_proposal_sha256 must be a lowercase SHA-256 digest")
    if expected_exists is not None and not isinstance(expected_exists, bool):
        raise SettingsError("expected_exists must be a boolean")
    path = _settings_target_path(root, scope)
    lock_root = _resolve_root(root)
    with _settings_write_lock(path, root=lock_root, scope=scope):
        before_bytes = path.read_bytes() if path.is_file() else b""
        if expected_exists is not None and path.is_file() is not expected_exists:
            raise SettingsError(f"{path}: settings file existence changed since preview")
        before_digest = hashlib.sha256(before_bytes).hexdigest()
        if before_digest != expected_sha256:
            raise SettingsError(
                f"{path}: settings changed since preview; expected "
                f"{expected_sha256}, observed {before_digest}")
        if expected_proposal_sha256 is not None:
            try:
                before_text = before_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SettingsError(f"{path}: not UTF-8: {exc}") from exc
            prepared = _prepare_values(root, values, scope,
                                       old_text=before_text)
            proposed = hashlib.sha256(
                prepared["new_text"].encode("utf-8")).hexdigest()
            if proposed != expected_proposal_sha256:
                raise SettingsError(f"{path}: proposal digest differs from approval")
        result = _set_values_unlocked(root, values, scope, dry_run=False)
        after_bytes = path.read_bytes() if path.is_file() else b""
        result["before_digest"] = before_digest
        result["after_digest"] = hashlib.sha256(after_bytes).hexdigest()
        return result


def restore_repo_bytes_if_digest(
        root: str | Path | None, content: bytes, expected_sha256: str, *,
        expected_restored_sha256: str, restore_exists: bool = True,
        expected_exists: bool | None = None) -> dict[str, Any]:
    """Restore exact repository config bytes iff its current digest matches.

    This is reserved for transaction rollback artifacts created by
    :func:`preview_values`. It uses the same cooperative writer lock and
    atomic replacement as typed settings writes. Uncooperative editors remain
    outside the portable lock guarantee.
    """
    if not isinstance(content, bytes):
        raise SettingsError("rollback content must be bytes")
    if not isinstance(restore_exists, bool):
        raise SettingsError("restore_exists must be a boolean")
    if expected_exists is not None and not isinstance(expected_exists, bool):
        raise SettingsError("expected_exists must be a boolean")
    if not restore_exists and content:
        raise SettingsError("an absent preimage cannot contain bytes")
    for name, digest in (("expected_sha256", expected_sha256),
                         ("expected_restored_sha256", expected_restored_sha256)):
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)):
            raise SettingsError(f"{name} must be a lowercase SHA-256 digest")
    actual_restored = hashlib.sha256(content).hexdigest()
    if actual_restored != expected_restored_sha256:
        raise SettingsError("rollback artifact digest does not match")
    try:
        text = content.decode("utf-8")
        parsed = tomllib.loads(text) if text.strip() else {}
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"rollback artifact is not valid UTF-8 TOML: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SettingsError("rollback artifact must contain a TOML table")
    path = _settings_target_path(root, "repo")
    lock_root = _resolve_root(root)
    with _settings_write_lock(path, root=lock_root, scope="repo"):
        before = path.read_bytes() if path.is_file() else b""
        if expected_exists is not None and path.is_file() is not expected_exists:
            raise SettingsError(f"{path}: settings file existence changed since apply")
        before_digest = hashlib.sha256(before).hexdigest()
        if before_digest != expected_sha256:
            raise SettingsError(
                f"{path}: settings changed since apply; expected "
                f"{expected_sha256}, observed {before_digest}")
        if restore_exists:
            _atomic_write(path, text)
            after = path.read_bytes()
        else:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            _fsync_directory(path.parent)
            after = b""
        return {"path": str(path), "before_digest": before_digest,
                "after_digest": hashlib.sha256(after).hexdigest(),
                "restored": (hashlib.sha256(after).hexdigest() == actual_restored
                             and path.is_file() is restore_exists)}


def set_value(root: str | Path | None, key: str, value: Any,
              scope: str = "repo", dry_run: bool = True, *,
              user_config: str | Path | None = None) -> dict[str, Any]:
    """Set one setting, serializing every write against the file lock."""
    if dry_run:
        return _set_value_unlocked(
            root, key, value, scope, dry_run=True, user_config=user_config)
    path = _settings_target_path(root, scope, user_config)
    lock_root = _resolve_root(root) if scope == "repo" else None
    with _settings_write_lock(path, root=lock_root, scope=scope):
        return _set_value_unlocked(
            root, key, value, scope, dry_run=False, user_config=user_config)


def _set_value_unlocked(root: str | Path | None, key: str, value: Any,
                        scope: str = "repo", *, dry_run: bool,
                        user_config: str | Path | None = None) -> dict[str, Any]:
    """Validate and write one setting.

    ``dry_run=True`` (the default) returns the diff and changes nothing.
    Writes preserve unrelated TOML and replace the target file atomically.
    """
    setting = _setting_for_key(key)
    if scope not in {"repo", "user"}:
        raise SettingsError(f"scope must be 'repo' or 'user', got {scope!r}")
    if setting.scope != "both" and setting.scope != scope:
        raise SettingsError(
            f"{setting.key} is {setting.scope}-only; "
            f"use scope={setting.scope!r}")
    root_p = _resolve_root(root)
    if scope == "repo":
        if user_config is not None:
            raise SettingsError("user_config is only valid with scope='user'")
        if not root_p.is_dir():
            raise SettingsError(f"repository root does not exist: {root_p}")
        path = repo_config_path(root_p)
    elif user_config is not None:
        path = Path(user_config).expanduser()
    else:
        path = user_config_path()
    path = path.resolve()
    cleaned = _coerce_value(setting, value, where=setting.key)

    data, old_text = _read_toml(path)
    layer, locations = _parse_layer(data, path, scope)
    existed = path.is_file()
    file_old = layer.get(setting.key)
    current = get(root_p, setting.key)
    section, name = locations.get(
        setting.key, (setting.section, setting.name))
    new_text = _apply_setting(old_text, section, name, setting, cleaned)

    if new_text != old_text:
        try:
            new_data = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(
                f"{path}: cannot update {setting.key} in place; move it into "
                f"a [{section}] table and retry ({exc})") from exc
        new_layer, _ = _parse_layer(new_data, path, scope)
        if new_layer.get(setting.key) != cleaned:
            raise SettingsError(
                f"{path}: cannot update {setting.key} in place without "
                "changing its meaning")
        unexpected = set(new_layer) - set(layer) - {setting.key}
        if unexpected:
            raise SettingsError(
                f"{path}: cannot update {setting.key} in place; the edit "
                f"would also add {sorted(unexpected)[0]!r}")
        for other_key, other_value in layer.items():
            if other_key != setting.key and new_layer.get(other_key) != other_value:
                raise SettingsError(
                    f"{path}: cannot update {setting.key} in place without "
                    f"changing {other_key}")

    changed = new_text != old_text
    applied = False
    if not dry_run and changed:
        if _read_toml(path)[1] != old_text:
            raise SettingsError(
                f"{path}: changed since it was read; preview again")
        _atomic_write(path, new_text)
        applied = True
    return {
        "schema": SCHEMA,
        "key": setting.key,
        "scope": scope,
        "path": str(path),
        "exists": existed,
        "dry_run": dry_run,
        "changed": changed,
        "applied": applied,
        "created": not existed and applied,
        "old": file_old,
        "new": _json_value(setting, cleaned),
        "current": {"value": current["value"], "source": current["source"]},
        "diff": _unified_diff(path, old_text, new_text),
    }


__all__ = [
    "ENV_LOCATIONS",
    "ENV_SETTINGS",
    "ENV_STATE_DIR",
    "ENV_USER_CONFIG",
    "MODELS_LOCAL_TABLE",
    "MODELS_TASKS_ALIAS",
    "MODELS_TASKS_TABLE",
    "REPO_CONFIG_DIRNAME",
    "REPO_CONFIG_FILENAME",
    "SCHEMA",
    "TESTING_FALLBACKS",
    "TESTING_MODES",
    "TESTING_PATHS_TABLE",
    "TESTING_TASKS_TABLE",
    "Setting",
    "SettingsError",
    "get",
    "layer_values",
    "locations",
    "model_overrides",
    "preview_values",
    "repo_config_path",
    "schema",
    "set_value",
    "set_values",
    "set_values_if_digest",
    "restore_repo_bytes_if_digest",
    "testing_overrides",
    "user_config_path",
    "validate_file_value",
    "validate_value",
    "values",
]
