"""Compare committed controller and SDK inputs before running the reviewed media suites."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile

from ozagia.core import suite_selection as suites
from ozagia.core.migration_delivery import original as git
from ozagia.core.work_generation import digest
from .local_authority import require


class ControllerPaused(PermissionError):
    """The controller's own marker interrupted a disposable comparison."""


def _selection(work, project, kind, inputs, run, parent, guard):
    def checked():
        try:
            return run()
        except ControllerPaused:
            return dict(
                status="held", reason="controller marker during check", dispatch_authorized=False
            )

    key = work.add(project, kind, inputs, checked, heavy=True, parents=[parent])
    if (
        work.records[key]["status"] == "interrupted"
        or work.results.get(key, {}).get("reason") == "controller marker during check"
    ):
        guard()
        return work.add(
            project, kind, [*inputs, "retry-once", key], checked, heavy=True, parents=[parent]
        )
    return key


def head(controller):
    return git(controller, "rev-parse", "--verify", "HEAD").decode().strip()


def delivery(work, parent, controller, tip, guard):
    from ozagia.core import controller_hls as hls

    env = controller / ".venv/lib/python3.13/site-packages"
    if sys.version_info[:2] != (3, 13) or not env.is_dir():
        return dict(status="held", reason="requires Python 3.13 and controller .venv")
    paths = ["controller", "tests/conftest.py", "tests/unit/conftest.py", hls.TEST]
    base = hls.media.impact.inventory.PIN
    if git(
        controller,
        "diff",
        "--no-ext-diff",
        "--name-only",
        "--ignore-submodules=none",
        base,
        tip,
        "--",
        *paths,
    ):
        return dict(status="held", reason="controller HLS projection changed")

    def run():
        guard()
        with tempfile.TemporaryDirectory() as tmp:
            report = hls.compare(controller, Path(tmp), env, guard=guard)
        guard()
        return dict(
            status="passed",
            controller=tip,
            projection=base,
            report=report,
            acceptance=None,
            dispatch_authorized=False,
        )

    key = _selection(
        work,
        "ozma-controller",
        "media-hls-comparison",
        [
            tip,
            str(env.resolve()),
            digest(Path(hls.__file__).read_text()),
            digest(Path(__file__).read_text()),
        ],
        run,
        parent,
        guard,
    )
    executed = work.execute()
    guard()
    result = work.results.get(key, dict(status="held", reason=work.records[key]["status"]))
    return dict(result, record=key, reused=not executed)


def follow(work, parent, root, revision, current, controller, *, expected=None):
    controller = Path(controller).resolve(strict=True)
    identity = controller.stat()
    tip = head(controller)
    require(expected is None or tip == expected)
    member = dict(
        id="ozma-media",
        root=str(controller),
        revision=suites.PINS["ozma-media"][1],
        comparison_sdk=dict(id="ozma-sdk", root=str(root), revision=suites.SDK),
    )

    def guard():
        if any(
            os.path.lexists(d / name)
            for d in (controller, controller / ".ozagia")
            for name in ("STOP", "PAUSE")
        ):
            raise ControllerPaused()
        require(
            current() == revision
            and head(controller) == tip
            and os.path.samestat(identity, controller.stat())
        )

    def run():
        import pytest

        packages = Path(pytest.__file__).resolve().parent.parent
        results = {}
        with tempfile.TemporaryDirectory() as tmp:
            for phase in suites.SUITES:
                guard()
                _, files = suites.projection(member, phase, git)
                for name, raw in files.items():
                    repo, ref, path = (
                        (root, revision, name[4:])
                        if name.startswith("sdk/")
                        else (controller, tip, name)
                    )
                    require(git(repo, "show", ref + ":" + path) == raw)
                guard()
                row = suites.run(member, phase, git, packages, Path(tmp))
                check = suites.verify(member, phase, git, row)
                require(check["verified"])
                results[str(phase)] = dict(
                    check=check, inputs=row["inputs"], passed=row["result"]["passed"]
                )
        guard()
        return dict(
            status="passed",
            revision=revision,
            controller=tip,
            phases=results,
            tests=sum(len(v["passed"]) for v in results.values()),
            scope="offline media projection only",
            acceptance=None,
            dispatch_authorized=False,
        )

    try:
        guard()
        key = _selection(
            work,
            "ozma-media",
            "media-sdk-comparison",
            [
                str(controller),
                identity.st_dev,
                identity.st_ino,
                tip,
                digest(Path(__file__).read_text()),
                digest(Path(suites.__file__).read_text()),
            ],
            run,
            parent,
            guard,
        )
        executed = work.execute()
        guard()
        row = work.results.get(
            key,
            dict(
                status="held", revision=revision, controller=tip, reason=work.records[key]["status"]
            ),
        )
        if row.get("reason") == "controller marker during check":
            return dict(row, revision=revision, controller=tip, record=key, reused=not executed)
        require(row["revision"] == revision and row["controller"] == tip)
        result = dict(row, record=key, reused=not executed)
        if row["status"] == "passed":
            try:
                result["delivery"] = delivery(work, key, controller, tip, guard)
            except (OSError, subprocess.SubprocessError):
                result["delivery"] = dict(status="held", reason="delivery inputs unavailable")
        return result
    except (PermissionError, subprocess.SubprocessError):
        return dict(
            status="held",
            revision=revision,
            controller=tip,
            reason="media inputs unavailable or changed",
        )
