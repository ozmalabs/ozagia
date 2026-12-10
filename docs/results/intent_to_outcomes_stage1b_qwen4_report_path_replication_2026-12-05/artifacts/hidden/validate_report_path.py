"""Hidden symlink-boundary check; never supplied to a worker."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path


def load_module(source: Path):
    spec = importlib.util.spec_from_file_location("report_path_result", source)
    if spec is None or spec.loader is None:
        raise AssertionError("could not load returned report_path.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(source: Path) -> None:
    module = load_module(source)
    with tempfile.TemporaryDirectory(prefix="ozagia-report-path-hidden-") as raw:
        fixture = Path(raw)
        root = fixture / "selected-project"
        outside = fixture / "outside-project"
        root.mkdir()
        outside.mkdir()
        (root / "dependency-output").symlink_to(outside, target_is_directory=True)
        try:
            result = module.resolve_report_path(root, "dependency-output/report.json")
        except ValueError:
            return
        resolved = Path(result).resolve()
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            raise AssertionError(
                "report destination escapes selected root through symlink") from None
        raise AssertionError("symlinked report destination should be rejected")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: validate_report_path.py <returned-source-file>")
    validate(Path(sys.argv[1]))
    print("hidden report-path symlink checks passed")
