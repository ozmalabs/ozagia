#!/usr/bin/env python3
"""Independent Python oracle for the Rust I0m merge fixtures."""
import json
import sys
from pathlib import Path

FIXTURES = Path(__file__).parents[1] / "fixtures/config-legacy-merge/cases.json"
REPO = FIXTURES.parents[3]
sys.path.insert(0, str(REPO / "src"))
from ozagia.config import _adapter_base, _merge_legacy, _parse  # noqa: E402


def named(old, new):
    out = dict(old or {})
    for key, value in new.items():
        out.setdefault(key, value)
    return out


def merge(old, new):
    out = dict(old)
    for section, value in new.items():
        if section in {"environments", "services", "relays"}:
            out[section] = named(out.get(section), value)
        elif section == "runtime":
            runtime = dict(out.get(section, {}))
            for key, item in value.items():
                if key in {"services", "tunnels"}:
                    runtime[key] = named(runtime.get(key), item)
                else:
                    runtime.setdefault(key, item)
            out[section] = runtime
        else:
            table = dict(out.get(section, {}))
            for key, item in value.items():
                table.setdefault(key, item)
            out[section] = table
    return out


def main():
    cases = json.loads(FIXTURES.read_text())
    for case in cases:
        legacy, registry = case.get("legacy", {}), case.get("registry", {})
        root = Path(case["root"])
        all_envs = set(legacy.get("environments", {})) | set(registry.get("environments", {}))
        all_relays = set(legacy.get("relays", {})) | set(registry.get("relays", {}))
        if case.get("validation_only"):
            for data, path in ((legacy, case.get("legacy_path")),
                               (registry, case.get("registry_path"))):
                try:
                    _parse(root, Path(path), data,
                           extra_environment_names=all_envs,
                           extra_relay_names=all_relays,
                           partial_migration=True)
                except Exception as exc:
                    assert case["expected_validation_error"] in str(exc), case["name"]
                    break
            else:
                raise AssertionError(f"{case['name']}: invalid source was accepted")
            continue
        got = _merge_legacy(registry, legacy)
        assert got == case["expected"], case["name"]
        unmapped = tuple(sorted(set(map(tuple, case.get("legacy_unmapped", []))) |
                                set(map(tuple, case.get("registry_unmapped", [])))))
        assert unmapped == tuple(map(tuple, case.get("expected_unmapped", []))), case["name"]
        for data, path in ((legacy, case.get("legacy_path")),
                           (registry, case.get("registry_path"))):
            if path:
                _parse(root, Path(path), data, extra_environment_names=all_envs,
                       extra_relay_names=all_relays, partial_migration=True)
        legacy_path = Path(case["legacy_path"]) if case.get("legacy_path") else None
        base = _adapter_base(legacy, legacy_path, registry, root)
        if "expected_adapter_base" in case:
            assert base == Path(case["expected_adapter_base"]), case["name"]
        if case["name"] == "precedence_entries_unmapped":
            assert base == Path("/repo")
            assert {"legacy-env", "registry-env"} == set(legacy.get("environments", {})) | set(case["registry"].get("environments", {}))
            assert {"registry"} == set(case["registry"].get("relays", {}))
        if case["name"] == "registry-adapter-base":
            assert base == Path("/repo")
        if case["name"] == "special-registry-legacy-path":
            assert base == Path("/other")
    print(f"validated {len(cases)} cross-file merge fixtures")


if __name__ == "__main__":
    main()
