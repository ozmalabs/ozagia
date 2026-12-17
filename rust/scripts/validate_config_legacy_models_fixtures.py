#!/usr/bin/env python3
"""Run shared I0l slice cases through Python's _parse oracle and save outputs."""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import ConfigError, _parse  # noqa: E402

FIXTURES = ROOT / "rust/fixtures/config-legacy-models"


def project(config):
    return {
        "remote_states": [x.__dict__ for x in config.remote_states],
        "environments": [x.__dict__ for x in config.environments],
        "services": [x.__dict__ for x in config.services],
    }


def main():
    expected = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for line in (FIXTURES / "cases.jsonl").read_text().splitlines():
            case = json.loads(line)
            source = root / f"{case['id']}.toml"
            try:
                value = _parse(root, source, case["data"],
                               extra_environment_names=case.get("extra_environment_names", ()))
                result = {"id": case["id"], "ok": project(value)}
            except ConfigError as exc:
                result = {"id": case["id"], "error": str(exc).replace(str(source), "<source>")}
            expected.append(result)
    encoded = json.dumps(expected, indent=2, sort_keys=True) + "\n"
    dest = FIXTURES / "expected.json"
    if "--write" in sys.argv:
        dest.write_text(encoded)
    elif not dest.exists() or dest.read_text() != encoded:
        raise SystemExit("expected.json differs; run validator with --write to refresh oracle")
    print(f"Python _parse oracle: {len(expected)} cases; projections/errors recorded")


if __name__ == "__main__":
    main()
