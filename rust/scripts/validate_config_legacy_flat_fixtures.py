#!/usr/bin/env python3
"""Check shared flat-parser projections against the authoritative Python parser."""
from __future__ import annotations

import json
import sys
import tomllib
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import ConfigError, _parse  # noqa: E402


def projection(config):
    names = ("source_dirs", "test_dirs", "map_dirs", "skip_dirs", "memory_skip_dirs",
             "docs", "docs_all", "key_docs", "command_docs", "import_roots",
             "path_prefixes", "changed_exclude", "entrypoint_prefixes", "adapters",
             "structured_outline_lines", "structured_outline_bytes", "outline_lines",
             "outline_bytes", "repeat", "repeat_by_harness", "jobs_enabled", "tests_select",
             "tests_cache", "lint_enabled", "lint_timeout_s", "lint_python", "lint_rust",
             "iac_roots", "iac_skip_globs", "review_layers")
    def plain(value):
        if isinstance(value, (set, frozenset)):
            return sorted(value)
        if isinstance(value, tuple):
            return [plain(x) for x in value]
        return value
    return {name: plain(getattr(config, name)) for name in names}


def main() -> int:
    path = ROOT / "rust/fixtures/config-legacy-flat/cases.jsonl"
    expected_path = ROOT / "rust/fixtures/config-legacy-flat/expected.json"
    expected = json.loads(expected_path.read_text())
    count = 0
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        case = json.loads(line)
        try:
            with tempfile.TemporaryDirectory(prefix="ozagia-flat-") as temp:
                root = Path(temp)
                if case["root_has_src"]:
                    (root / "src").mkdir()
                cfg = _parse(root, Path(case["id"]), tomllib.loads(case["toml"]),
                             partial_migration=True)
            result = {"ok": projection(cfg)}
        except ConfigError as exc:
            result = {"error": True}
        assert expected[case["id"]] == result, f"Python oracle mismatch for {case['id']}"
        count += 1
    assert count == len(expected), "orphan expected flat-parser case"
    print(f"validated {count} shared flat-parser cases against Python")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
