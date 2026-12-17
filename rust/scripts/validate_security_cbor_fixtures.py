#!/usr/bin/env python3
"""Check shared normalized CBOR fixtures against authoritative Python source."""
import ast
import csv
from pathlib import Path
from types import ModuleType
import sys

ROOT = Path(__file__).resolve().parents[2]
source = ast.parse((ROOT / "src/ozagia/core/cbor.py").read_text(encoding="utf-8"))
module = ModuleType("ozagia_cbor_fixture")
sys.modules[module.__name__] = module
exec(compile(source, "cbor.py:source", "exec"), module.__dict__)


def norm(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return f"bool:{str(value).lower()}"
    if isinstance(value, int):
        return f"i:{value}"
    if isinstance(value, bytes):
        return "b:" + value.hex()
    if isinstance(value, str):
        return "t:" + value.encode("utf-8").hex()
    if isinstance(value, list):
        return "a:[" + ",".join(map(norm, value)) + "]"
    if isinstance(value, dict):
        return "m:{" + ",".join(norm(k) + "=" + norm(v) for k, v in value.items()) + "}"
    raise TypeError(value)


count = 0
with (ROOT / "rust/fixtures/security-cbor.tsv").open(encoding="utf-8", newline="") as stream:
    for row in csv.reader(stream, delimiter="|"):
        if not row or row[0].startswith("#"):
            continue
        mode, encoded, kind, expected = row
        data = bytes.fromhex(encoded)
        try:
            if mode == "prefix":
                value, consumed = module.decode_prefix(data)
                actual = f"{consumed};{norm(value)}"
            else:
                actual = norm(module.decode(data))
        except module.CBORError as exc:
            assert kind == "error" and str(exc) == expected, (row, str(exc))
        else:
            assert kind == "value" and actual == expected, (row, actual)
        count += 1
print(f"validated {count} normalized CBOR fixtures against Python source")

assert isinstance(module.decode(bytes([0x81] * module.MAX_DEPTH + [0])), list)
exact_items = bytes([0x99, 0x03, 0xFF] + [0] * (module.MAX_ITEMS - 1))
assert len(module.decode(exact_items)) == module.MAX_ITEMS - 1
