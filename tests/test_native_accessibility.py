"""Opt-in Linux integration test; no graphical dependencies in the unit suite."""

import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(
    os.getenv("OZAGIA_ATSPI") not in ("1", "speech"),
    reason="requires a built Qt host, Xvfb, D-Bus and system AT-SPI bindings",
)
def test_external_accessibility():
    script = Path(__file__).resolve().parents[1] / "scripts/native_accessibility.py"
    options = ["--speech"] if os.environ["OZAGIA_ATSPI"] == "speech" else []
    subprocess.run(["/usr/bin/python3", script, *options], check=True, timeout=120)
