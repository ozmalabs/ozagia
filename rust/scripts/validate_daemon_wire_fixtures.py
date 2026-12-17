#!/usr/bin/env python3
"""Compare shared daemon wire fixtures with the legacy Python envelope rules."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "noncore/daemon-wire/fixtures/cases.json"
MAX_BYTES = 16 * 1024 * 1024


def main() -> None:
    fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
    assert fixture["max_frame_bytes"] == MAX_BYTES
    for case in fixture["cases"]:
        name = case["name"]
        raw = bytes(case["bytes"]) if "bytes" in case else case.get("wire", "").encode("utf-8")
        kind = case["kind"]
        if case.get("cap_test") == "pad_to_limit":
            raw = b'{"id":1,"op":"x"}'
            raw += b" " * (MAX_BYTES - 1 - len(raw)) + b"\n"
        elif case.get("cap_test") == "over_limit":
            raw = b" " * (MAX_BYTES + 1)
        assert len(raw) <= MAX_BYTES if kind != "oversized" else len(raw) > MAX_BYTES, name
        if kind == "blank":
            assert not raw.strip(), name
        elif kind in ("request", "response"):
            value = json.loads(raw)
            assert isinstance(value, dict), name
            if "id" in case:
                assert value["id"] == case["id"], name
            if "op" in case:
                assert value["op"] == case["op"], name
            if "large_integer" in case:
                assert value["large_integer"] == case["large_integer"], name
        elif kind == "error":
            try:
                value = json.loads(raw)
            except (ValueError, UnicodeDecodeError) as exc:
                message = f"bad JSON: {exc}"
                if "error" in case:
                    assert message == case["error"], (name, message)
                else:
                    assert message.startswith(case["error_prefix"]), name
            else:
                assert not isinstance(value, dict), name
                assert case["error"] == "a request must be a JSON object", name
        elif kind != "oversized":
            raise AssertionError(f"unknown fixture kind: {kind}")
    for case in fixture["reply_ids"]:
        # This mirrors the client's .get("id") in (rid, None) acceptance.
        reply = {} if case["name"] == "missing" else {"id": case["reply_id"]}
        assert (reply.get("id") in (case["request_id"], None)) == case["accepted"], case["name"]
    print(f"validated {len(fixture['cases'])} daemon wire fixtures and {len(fixture['reply_ids'])} reply ID cases")


if __name__ == "__main__":
    main()
