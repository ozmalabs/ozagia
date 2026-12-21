"""Build the optional full Ocelot research engine without touching checkout binaries."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ocelot", type=Path, help="trusted Ocelot checkout")
    parser.add_argument("out", type=Path, help="wheel output directory")
    args = parser.parse_args()
    src = args.ocelot.resolve() / "runners/dsl"
    with tempfile.TemporaryDirectory() as temp:
        dst = Path(temp)
        for file in ("Cargo.toml", "pyproject.toml"):
            shutil.copy(src / file, dst)
        for part in ("src", "python"):
            shutil.copytree(
                src / part,
                dst / part,
                ignore=shutil.ignore_patterns("*.so", "*.pyd", "*.build.json", "__pycache__"),
            )
        subprocess.run(
            [
                "maturin",
                "build",
                "--release",
                "-i",
                sys.executable,
                "--out",
                str(args.out.resolve()),
            ],
            cwd=dst,
            env={**os.environ, "CARGO_TARGET_DIR": str(dst / "target")},
            check=True,
        )


if __name__ == "__main__":
    main()
