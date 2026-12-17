#!/usr/bin/env python3
"""Run shared I0l cases against Python's authoritative `_parse` oracle."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import ConfigError, _parse  # noqa: E402

FIXTURES = ROOT / "rust/fixtures/config-legacy-migration"


def main() -> int:
    cases = json.loads((FIXTURES / "cases.json").read_text())
    expected = {}
    for case in cases:
        try:
            with tempfile.TemporaryDirectory(prefix="ozagia-migration-") as tmp:
                root = Path(tmp) / "repo"
                root.mkdir()
                for directory in case["directories"]:
                    (root / directory).mkdir(parents=True, exist_ok=True)
                for link, destination in case["resolved"].items():
                    path = root / link
                    path.parent.mkdir(parents=True, exist_ok=True)
                    target = root / destination if destination is not None else root.parent / "external"
                    target.mkdir(parents=True, exist_ok=True)
                    path.symlink_to(target, target_is_directory=True)
                cfg = _parse(root, Path(case["id"]), case["data"],
                             partial_migration=case["partial"])
            migration = cfg.migration
            result = {"ok": {"python": migration.python, "rust": migration.rust,
                             "infer": migration.infer,
                             "pairs": [{"python": p.python, "rust": p.rust,
                                        "status": p.status} for p in migration.pairs]}}
        except ConfigError:
            result = {"error": True}
        expected[case["id"]] = result
    output = FIXTURES / "expected.json"
    if "--update" in sys.argv:
        output.write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n")
    else:
        stored = json.loads(output.read_text())
        assert stored == expected, "stored I0l outputs differ from Python _parse"
    print(f"validated {len(cases)} migration fixtures against Python _parse")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
