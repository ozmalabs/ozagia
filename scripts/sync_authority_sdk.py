"""Copy reviewed MIT OzmaDelta sources without executing the SDK checkout."""

import argparse
import hashlib
from pathlib import Path
import subprocess

REVISION = "e0c3c40b8d8bf3afb9e6bccedc2cd2d266c33dcb"
ROLE_REVISION = "2365d0792eaa11128368afcf6b4558b3ef15eab0"
FILES = {
    "delta_role_lease.py": "3b1f8703b6737e8bc0b9f445e18fd410b3690382351b2edd2cfd6d1a59a9f263",
    "LICENSE": "ced3c8d4e041ca3920abb09d692d804f4ed7cd3cb6dd3bf8f21e5409c093f7b8",
    "delta_evidence.py": "8c69063cb49a6aea2dc739fc05d417681065a2cd6a9271a5270a6e2c6077b3d0",
    "delta_lease.py": "10968203b28ec85332f67e2e84782fa0a3fb2eb3c2f4572fa2c43ee6a6b4a120",
    "delta_ledger.py": "a935704d385e76689ec6fe18a7dc18e5385b8b985e2f73773d42bf9060a6e5e3",
    "delta_events.py": "833f0d2daded3582ea5bee6911a46a5652a94a8eaca0ab6111c99439bbf408b3",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk")
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
target = Path(__file__).resolve().parents[1] / "src/ozagia/integrations/ozma/_authority_sdk"
for name, pin in FILES.items():
    source = name if name == "LICENSE" else "python/ozma_sdk/" + name
    revision = ROLE_REVISION if name == "delta_role_lease.py" else REVISION
    data = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", args.sdk, "show", revision + ":" + source]
    )
    if hashlib.sha256(data).hexdigest() != pin:
        raise SystemExit("changed SDK source: " + name)
    if args.check:
        if (target / name).read_bytes() != data:
            raise SystemExit("binding drift: " + name)
    else:
        (target / name).write_bytes(data)
