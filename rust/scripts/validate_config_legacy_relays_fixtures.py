#!/usr/bin/env python3
"""Run shared relay fixture cases through config.py's legacy parser oracle."""
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import ConfigError, _parse  # noqa: E402

FIXTURES = ROOT / "rust/fixtures/config-legacy-relays"

def project(relay):
    return {"name": relay.name, "specs": [{"kind": s.kind, "name": s.name,
            "options": [[k, v] for k, v in s.options]} for s in relay.specs],
            "allowed_kinds": list(relay.allowed_kinds), "max_timeout_s": relay.max_timeout_s,
            "command_allowlist": None if relay.command_allowlist is None else [list(x) for x in relay.command_allowlist],
            "max_output_bytes": relay.max_output_bytes}

def main():
    cases = [json.loads(x) for x in (FIXTURES / "cases.jsonl").read_text().splitlines() if x]
    expected = []
    for case in cases:
        data = tomllib.loads(case["toml"])
        try:
            parsed = _parse(Path("."), None, data)
            actual = {"ok": [project(x) for x in parsed.relays]}
        except ConfigError as exc:
            actual = {"error": str(exc)}
        expected.append({"id": case["id"], **actual})
    target = FIXTURES / "expected.json"
    rendered = json.dumps(expected, indent=2, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        target.write_text(rendered)
    elif not target.exists() or target.read_text() != rendered:
        print("stored Python oracle projections differ; rerun with --write", file=sys.stderr)
        return 1
    print(f"Python relay oracle: {len(cases)} shared cases")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
