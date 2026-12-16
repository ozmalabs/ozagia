#!/usr/bin/env python3
"""Run the shared path fixtures against authoritative Python config helpers."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ozagia_config", ROOT / "src/ozagia/config.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
assert spec.loader is not None
spec.loader.exec_module(module)
count = 0
with tempfile.TemporaryDirectory(prefix="ozagia-config-fixtures-") as tmp:
    base = Path(tmp)
    root = base / "project"
    external = base / "external"
    root.mkdir()
    external.mkdir()
    (external / "nested").mkdir()
    symlink_supported = False
    try:
        (root / "link").symlink_to(external / "nested", target_is_directory=True)
        symlink_supported = True
    except (OSError, NotImplementedError):
        pass
    for line in (ROOT / "rust/fixtures/config-paths.tsv").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        case, kind, expected_rel, parts, expected_path = line.split("|")
        if kind == "symlink_parent" and not symlink_supported:
            continue
        override = {"~": None, "empty": Path(""), "relative": Path("shared-state"),
                    "absolute": external, "same_root": Path("."),
                    "symlink_parent": Path("link/../resolved-state")}[kind]
        # Exercise explicit helper behavior while keeping the fixture data shared.
        state = module.state_dir
        original = module.os.environ.get(module.ENV_STATE_DIR)
        try:
            if override is None or kind == "empty":
                module.os.environ.pop(module.ENV_STATE_DIR, None)
            else:
                module.os.environ[module.ENV_STATE_DIR] = str(override)
            assert state(root) == (external if kind == "absolute" else
                                   root / "shared-state" if kind == "relative" else
                                   root if kind == "same_root" else
                                   external / "resolved-state" if kind == "symlink_parent" else
                                   root / ".ozagia"), case
            rel = module.state_rel(root)
            assert (rel if rel is not None else "~") == expected_rel, case
            result = module.state_path(root, *([] if parts == "." else parts.split("/")))
            target = (external if kind == "absolute" else root / "shared-state" if kind == "relative" else
                      root if kind == "same_root" else
                      external / "resolved-state" if kind == "symlink_parent" else
                      root / ".ozagia")
            expected = target.joinpath(*([] if expected_path == "." else expected_path.split("/")))
            assert result == expected, (case, result, expected)
        finally:
            if original is None:
                module.os.environ.pop(module.ENV_STATE_DIR, None)
            else:
                module.os.environ[module.ENV_STATE_DIR] = original
        count += 1
    # Existing symlink ancestor plus nonexistent descendant: Python resolves
    # the ancestor and normalizes the tail without requiring the leaf to exist.
    if hasattr(__import__("os"), "symlink"):
        import os
        link = base / "linked-root"
        try:
            os.symlink(root, link)
        except (OSError, NotImplementedError):
            pass
        else:
            assert module.state_dir(link) == root / ".ozagia"
            assert (link / "missing/../later").resolve() == root / "later"
            count += 1
print(f"validated {count} shared config path fixtures against Python source")

# Ordinary config source selection fixtures exercise authoritative Python code.
source_count = 0
with tempfile.TemporaryDirectory(prefix="ozagia-config-sources-") as tmp:
    base = Path(tmp)
    root, cwd, home = base / "project", base / "work", base / "home"
    root.mkdir(); cwd.mkdir(); home.mkdir()
    old_cwd = Path.cwd()
    old_env = {key: os.environ.get(key) for key in (module.ENV_CONFIG, module.ENV_STATE_DIR)}
    try:
        os.chdir(cwd)
        for row in (ROOT / "rust/fixtures/config-sources.tsv").read_text().splitlines():
            if not row or row.startswith("#"):
                continue
            case, layout, expected_kind, expected_legacy, expected_precedence, active, expected_root, expected_active_path, expected_paths = row.split("|")
            for path in (root / ".ozagia.toml", root / "ozagia", root / "custom-state", root / "custom-env.toml", cwd / "legacy.toml"):
                if path.is_dir():
                    import shutil
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            if layout in ("root", "both"):
                (root / ".ozagia.toml").write_text("")
            if layout in ("state", "both", "relative_state"):
                (root / "custom-state").mkdir()
                (root / "custom-state/config.toml").write_text("")
            if layout in ("repo", "both", "env_repo"):
                (root / "ozagia").mkdir()
                (root / "ozagia/config.toml").write_text("")
            env_config = None
            if layout == "env":
                (root / "custom-env.toml").write_text("")
                env_config = str(root / "custom-env.toml")
            elif layout == "missing_env":
                env_config = "missing.toml"
            elif layout == "env_repo":
                env_config = str(root / "ozagia/config.toml")
            elif layout == "relative_env":
                (cwd / "legacy.toml").write_text("")
                env_config = "legacy.toml"
            if env_config is None:
                os.environ.pop(module.ENV_CONFIG, None)
            else:
                os.environ[module.ENV_CONFIG] = env_config
            if layout in ("state", "both", "relative_state"):
                os.environ[module.ENV_STATE_DIR] = "custom-state"
            else:
                os.environ.pop(module.ENV_STATE_DIR, None)
            try:
                result = module.config_sources(Path("project") if layout == "relative_root" else root)
            except module.ConfigError as exc:
                assert expected_kind == "error", case
                assert str(exc) == f"$OZAGIA_CONFIG names {cwd / 'missing.toml'}, which is not a file", case
            else:
                assert expected_kind != "error", case
                assert (result.active_kind or "none") == expected_kind, case
                assert (result.legacy_kind or "none") == expected_legacy, case
                assert ",".join(result.precedence) == expected_precedence, case
                assert ("active" if result.active else "none") == active, case
                assert result.root.relative_to(base).as_posix() == expected_root, case
                actual_active_path = result.active.relative_to(base).as_posix() if result.active else ""
                assert actual_active_path == expected_active_path, (case, actual_active_path, expected_active_path)
                actual_paths = ",".join(path.relative_to(base).as_posix() for path in result.paths)
                assert actual_paths == expected_paths, (case, actual_paths, expected_paths)
            source_count += 1
    finally:
        os.chdir(old_cwd)
        for key, value in old_env.items():
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
print(f"validated {source_count} shared ordinary config source fixtures against Python source")
