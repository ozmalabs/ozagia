"""Opt in with the local SDK checkout and warm offline build caches."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(not os.getenv("OZAGIA_UPGRADE_SDK"), reason="offline Qt runtime build")
def test_native_upgrade():
    script = Path(__file__).resolve().parents[1] / "scripts/native_upgrade.py"
    output = subprocess.check_output(
        [sys.executable, script, "--sdk", os.environ["OZAGIA_UPGRADE_SDK"]],
        text=True,
        timeout=1200,
    )
    print(output)
    lines = output.splitlines()
    assert "SIGKILL before publishing floor" in lines
    assert "SIGKILL before publishing 2.runtime" in lines
    assert "verified launcher recovered v2 without installer retry" in lines
    before, after, restored = [line.split()[-1] for line in lines if " archive " in line]
    assert before != after
    assert restored == before
    assert [line for line in lines if "verified menu" in line] == [
        f"{version}.runtime verified menu and Qt render" for version in (1, 1, 2, 3)
    ]
