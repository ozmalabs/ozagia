#!/usr/bin/env python3
"""Validate shared scoped config source cases against authoritative Python."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from ozagia import config

manifest = Path(__file__).resolve().parents[1] / "fixtures/config-scoped.tsv"
base = Path(tempfile.mkdtemp(prefix="ozagia-scoped-python-"))
root, cwd, home = base / "project", base / "project/work", base / "home"
for path in (root, cwd, home): path.mkdir(parents=True, exist_ok=True)
original_cwd = Path.cwd()
try:
    os.chdir(cwd)
    for line in manifest.read_text().splitlines():
        if not line or line.startswith("#"): continue
        case, layout, env_kind, state, expected, root_rel, legacy_rel, repo_rel, active_rel, paths_rel = line.split("|")
        for path in (root / ".ozagia.toml", root / "custom-state/config.toml", root / "ozagia/config.toml", root / "legacy.toml", cwd / "legacy.toml"):
            path.unlink(missing_ok=True)
        for path in (cwd, root / "custom-state", root / "ozagia"): path.mkdir(parents=True, exist_ok=True)
        if layout in ("repo", "root_and_state", "absolute_state"): (root / "ozagia/config.toml").write_text("")
        if layout == "root_and_state": (root / ".ozagia.toml").write_text("")
        if layout == "state": (root / "custom-state/config.toml").write_text("")
        if layout == "env": (cwd / "legacy.toml").write_text("")
        if layout == "absolute_state": (root / "custom-state/config.toml").write_text("")
        env = {"external": str(base / "external.toml"), "repo": str(root / "ozagia/config.toml"),
               "relative": "legacy.toml", "dot_relative": "./legacy.toml", "parent": str(root / "../project/ozagia/config.toml"),
               "inside_parent": str(cwd / "nested/../legacy.toml"),
               "outside_parent": str(root / "../outside.toml"), "~": ""}[env_kind]
        if env_kind == "inside_parent": (cwd / "legacy.toml").write_text("")
        os.environ.pop(config.ENV_CONFIG, None); os.environ.pop(config.ENV_STATE_DIR, None)
        if env: os.environ[config.ENV_CONFIG] = env
        if state == "absolute": state = str(root / "custom-state")
        if state != "~": os.environ[config.ENV_STATE_DIR] = state
        actual = config.config_sources(root, scoped_reads=True)
        assert (actual.legacy_kind or "none") == expected, f"{case}: {actual}"
        rel = lambda path: "~" if path is None else path.relative_to(base).as_posix()
        assert rel(actual.root) == root_rel, case
        assert rel(actual.legacy) == legacy_rel, case
        assert rel(actual.repo_config) == repo_rel, (case, rel(actual.repo_config), repo_rel)
        assert rel(actual.active) == active_rel, case
        assert ",".join(rel(path) for path in actual.paths) == paths_rel, case
finally:
    import shutil
    os.chdir(original_cwd)
    shutil.rmtree(base)
