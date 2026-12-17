#!/usr/bin/env python3
"""Check shared pipe-delimited fixtures against authoritative Python helpers."""
import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ozagia_keys", ROOT / "src/ozagia/core/keys.py")
module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)
case_count = 0
with (ROOT / "rust/fixtures/key-contracts.tsv").open(encoding="utf-8", newline="") as stream:
    for row in csv.reader(stream, delimiter="|"):
        if not row or row[0].startswith("#"):
            continue
        assert len(row) == 10, row
        op, a, b, c, d = row[:5]
        expected, expected_parts, expected_parts2, expected_parts3, expected_error = row[5:]
        try:
            if op == "format":
                parts = [b] if int(d) == 1 else [b, c]
                result = module.format_key((a, *parts))
            elif op == "parse":
                result = list(module.parse_key(a))
            elif op == "file_key":
                result = module.key_file(a)
            elif op == "text":
                result = module.text_key(a, int(b), int(c))
            elif op == "format_error":
                module.format_key(())
                raise AssertionError("expected ValueError")
            elif op == "parse_error":
                module.parse_key(a)
                raise AssertionError("expected ValueError")
            else:
                raise AssertionError(f"unknown op: {op}")
        except ValueError as exc:
            assert op.endswith("_error") and str(exc) == expected_error, (row, str(exc))
        else:
            assert not op.endswith("_error"), row
            if op == "parse":
                part_count = int(d)
                assert result == [expected, *[expected_parts, expected_parts2, expected_parts3][:part_count]], (row, result)
            elif op == "file_key" and expected == "~":
                assert result is None, (row, result)
            else:
                assert result == expected, (row, result)
        case_count += 1
assert case_count == 21, case_count
print(f"validated {case_count} shared key fixtures against Python source")
