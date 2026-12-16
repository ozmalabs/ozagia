#!/usr/bin/env python3
"""Run shared runtime parser fixtures through the Python _parse oracle."""
import json
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT / "rust"
sys.path.insert(0, str(ROOT / "src"))
from ozagia.config import _parse  # noqa: E402


def project(cfg):
    return {
        "services": [{"name": x.name, "command": list(x.command), "workdir": x.workdir,
                      "relay": x.relay, "mode": x.mode, "description": x.description,
                      "env": [list(p) for p in x.env]} for x in cfg.runtime_services],
        "tunnels": [{"name": x.name, "relay": x.relay, "target": x.target,
                     "local_port": x.local_port, "description": x.description}
                    for x in cfg.runtime_tunnels],
    }


def main():
    path = RUST / "fixtures/config-legacy-runtime/cases.jsonl"
    cases = [json.loads(line) for line in path.read_text().splitlines() if line]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for case in cases:
            try:
                value = _parse(root, Path(case["id"]), tomllib.loads(case["toml"]),
                               extra_relay_names=case["relays"])
            except Exception:
                if case.get("error"):
                    continue
                raise
            if case.get("error"):
                raise AssertionError(f"{case['id']}: expected rejection")
            actual = project(value)
            if actual != case.get("expect"):
                raise AssertionError(f"{case['id']}: expected {case.get('expect')}, got {actual}")
        print(f"validated {len(cases)} runtime fixtures")


if __name__ == "__main__":
    main()
