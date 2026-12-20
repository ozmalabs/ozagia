"""Independent fixture rubric. Read bytes on stdin; no producer or journal access."""

import hashlib
import json
import sys


def verify(raw):
    expected = {
        "task": "ozma-sdk:meta:G07",
        "revision": "05ebf951180f7b2a18e675c0b0fb3ca76ee49441",
        "operation": "consumer-attestation",
        "direction": "consumer-to-sdk",
        "scope": "fixture-only",
        "owners": {name: None for name in ("Studio", "Ozagia", "OzmaOS", "controller")},
        "ci": "unknown",
    }
    # Require canonical bytes too: duplicate fields and trailing data fail.
    canonical = (json.dumps(expected, sort_keys=True) + "\n").encode()
    return dict(workspace=hashlib.sha256(raw).hexdigest(), passed=raw == canonical)


if __name__ == "__main__":
    print(json.dumps(verify(sys.stdin.buffer.read(4097))))
