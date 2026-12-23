"""Run the clean integration check only for an explicitly selected Ozagia commit."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from ozagia import check
from ozagia.core import testing
from ozagia.core.migration_delivery import original
from ozagia.core.work_generation import digest
from .local_authority import require


def follow(work, parent, revision, current, target):
    checkout, pin = target
    root = Path(checkout).resolve(strict=True)
    planner = digest(Path(testing.__file__).read_bytes().hex())

    def guard():
        require(digest(Path(testing.__file__).read_bytes().hex()) == planner)
        require(
            re.fullmatch("[0-9a-f]{40}", pin)
            and current() == revision
            and not any(
                os.path.lexists(folder / name)
                for folder in (root, root / ".ozagia")
                for name in ("STOP", "PAUSE")
            )
        )
        require(
            original(root, "rev-parse", "--verify", "HEAD").decode().strip() == pin
            and not original(root, "status", "--porcelain", "--untracked-files=normal")
        )
        require(
            original(root, "ls-tree", pin, "--", "src/ozagia/__init__.py").startswith(
                b"100644 blob "
            )
        )

    def run():
        guard()
        with tempfile.TemporaryDirectory() as tmp:
            output = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    "-m",
                    "ozagia.check",
                    "--root",
                    str(root),
                    "--integrated",
                    "--json",
                    "--python",
                    sys.executable,
                ],
                cwd=tmp,
                env=dict(
                    PATH="/usr/bin:/bin",
                    HOME=tmp,
                    LC_ALL="C.UTF-8",
                    PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                    GIT_CONFIG_NOSYSTEM="1",
                ),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=340,
            )
        guard()
        result = json.loads(output.stdout)
        require(
            result["integration"]["head"] == pin
            and result["integration"]["ozagia_source"] == "src/ozagia/__init__.py"
            and result["independent_review"] is False
        )
        skipped = sorted(t["nodeid"] for t in result["tests"] if t["outcome"] == "skipped")
        require(len(skipped) == result["counts"]["skipped"])
        ok = output.returncode == 0 and result["ok"] is True and result["counts"]["passed"] > 0
        return dict(
            status="passed" if ok else "held",
            revision=pin,
            base=result["integration"]["base"],
            counts=result["counts"],
            skipped=skipped,
            selected=result["selection"]["selected_files"],
            reported=result['reported_files'],
            unreported=result['unreported_files'],
            warnings=result["selection"]["warnings"],
            verification="self-check",
            planner=planner,
            independent_review=False,
            acceptance=None,
            dispatch_authorized=False,
        )

    guard()
    key = work.add(
        "ozagia",
        "sdk-self-check",
        [
            str(root),
            pin,
            digest(Path(__file__).read_text()),
            digest(Path(check.__file__).read_text()),
            planner,
        ],
        run,
        heavy=True,
        parents=[parent],
    )
    executed = work.execute()
    guard()
    result = work.results.get(
        key, dict(status="held", revision=pin, reason=work.records[key]["status"])
    )
    require(result["revision"] == pin)
    if key in work.results:
        require(result.get("planner") == planner)
    return dict(result, record=key, reused=not executed)
