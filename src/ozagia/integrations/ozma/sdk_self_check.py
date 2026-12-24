"""Run the clean integration check only for an explicitly selected Ozagia commit."""

import json
from hashlib import sha256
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
from . import overview_bundle, overview_repair, overview_verifier


def pinned_report(path, pin, guard):
    from ozagia.core.consumer_intake import stamp, identity
    import stat

    path = Path(path).absolute()
    guard()
    before = stamp(path)
    require(path.resolve(strict=True) == path and before is not None)

    def read():
        limit = 4 * 1024 * 1024
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_size <= limit
            and identity(info) == before
        )
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            require(identity(os.fstat(f.fileno())) == before)
            data = f.read(limit + 1)
            require(len(data) == info.st_size and identity(os.fstat(f.fileno())) == before)
        require(stamp(path) == before and path.resolve(strict=True) == path)
        return data

    raw = read()
    require(raw and sha256(raw).hexdigest() == pin)

    def recheck():
        guard()
        require(read() == raw)

    return raw, recheck


def compare(local, path, pin, guard):
    from ozagia.core.consumer_intake import unique

    raw, recheck = pinned_report(path, pin, guard)
    require(local["status"] == "passed")
    report = json.loads(raw, object_pairs_hook=unique)
    validate_report(local, report)
    recheck()
    return dict(
        status="matched",
        capture=pin,
        passed=local["total"],
        separately_passed=local["skipped"],
        independent_review=False,
        acceptance=None,
        dispatch_authorized=False,
    )


def validate_report(local, report):
    require(
        report["integration"]
        == dict(base=local["base"], head=local["revision"], ozagia_source="src/ozagia/__init__.py")
    )
    require(
        report["verification"] == "self-check"
        and report["independent_review"] is False
        and report["ok"] is True
        and report["status"] == "passed"
        and report["timed_out"] is False
        and type(report["exit_code"]) is int
        and report["exit_code"] == 0
    )
    require(
        report["collection_errors"] == []
        and report["unsupported_files"] == []
        and report["unreported_files"] == []
        and not local["unreported"]
    )
    require(
        report["selection"]["selected_files"] == local["selected"]
        and report["reported_files"] == local["reported"] == sorted(local["selected"])
    )
    tests = report["tests"]
    ids = sorted(t["nodeid"] for t in tests)
    require(len(ids) == len(set(ids)) == local["total"] > 0 and digest(ids) == local["inventory"])
    require(report["counts"] == dict(passed=len(ids), failed=0, error=0, skipped=0))
    require(all(type(n) is int for n in report["counts"].values()))
    require(
        all(t["outcome"] == "passed" and t["nodeid"].split("::", 1)[0] == t["file"] for t in tests)
    )
    require(
        sorted({t["file"] for t in tests}) == local["reported"]
        and set(local["skipped"]) <= set(ids)
    )


def follow(work, parent, revision, current, target, *, repair_revision=None, bundle_dir=None, replay_only=False):
    checkout, pin, *comparison = target
    # Optional report pair precedes the optional ancestor in the CLI target.
    base = comparison.pop() if len(comparison) in (1, 3) else None
    if base is not None:
        require(re.fullmatch("[0-9a-f]{40}", base) and base != pin)
    require(len(comparison) in (0, 2))
    root = Path(checkout).resolve(strict=True)
    planner = digest(Path(testing.__file__).read_bytes().hex())
    overview = [
        digest(Path(m.__file__).read_bytes().hex())
        for m in (overview_repair, overview_repair.repo_shape, overview_verifier)
    ]

    def guard():
        require(digest(Path(testing.__file__).read_bytes().hex()) == planner)
        require(
            overview
            == [
                digest(Path(m.__file__).read_bytes().hex())
                for m in (overview_repair, overview_repair.repo_shape, overview_verifier)
            ]
        )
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

        if base is not None:
            require(original(root, "merge-base", base, pin).decode().strip() == base)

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
                    *(["--integration-base", base] if base else []),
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
            and (base is None or result["integration"]["base"] == base)
            and result["integration"]["ozagia_source"] == "src/ozagia/__init__.py"
            and result["independent_review"] is False
        )
        skipped = sorted(t["nodeid"] for t in result["tests"] if t["outcome"] == "skipped")
        ids = sorted(t["nodeid"] for t in result["tests"])
        require(len(skipped) == result["counts"]["skipped"])
        ok = output.returncode == 0 and result["ok"] is True and result["counts"]["passed"] > 0
        if ok:
            require(len(ids) == len(set(ids)) == result["counts"]["passed"] + len(skipped))
            require(all(t["outcome"] in ("passed", "skipped") for t in result["tests"]))
        preview = None
        if original(root, "ls-tree", pin, "--", overview_repair.TARGET):
            if root.name != "ozagia":
                preview = dict(
                    status="unassessed", reason="overview requires checkout named ozagia"
                )
            else:
                try:
                    preview = overview_repair.proposal(root, pin, **({'replay':True} if repair_revision else {}))
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    preview = dict(status="held", reason=type(exc).__name__)
            guard()
        rehearsal = None
        if preview and preview["status"] == "review_required":
            try:
                rehearsal = overview_verifier.rehearse(root, pin, preview, guard)
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                rehearsal = dict(status="held", reason=type(exc).__name__)
            guard()
        return dict(
            status="passed"
            if ok and (preview is None or preview["status"] in ("current", "unassessed"))
            else "held",
            overview=preview,
            overview_verification=rehearsal,
            revision=pin,
            base=result["integration"]["base"],
            counts=result["counts"],
            skipped=skipped,
            total=len(ids),
            inventory=digest(ids),
            selected=result["selection"]["selected_files"],
            reported=result["reported_files"],
            unreported=result["unreported_files"],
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
            base,
            digest(Path(__file__).read_text()),
            digest(Path(check.__file__).read_text()),
            overview,
            bool(repair_revision),
            planner,
        ],
        run,
        heavy=True,
        parents=[parent],
    )
    if replay_only:
        require(key in work.results)
    executed = False if replay_only else work.execute()
    guard()
    result = work.results.get(
        key, dict(status="held", revision=pin, reason=work.records[key]["status"])
    )
    require(result["revision"] == pin)
    if key in work.results:
        require(result.get("planner") == planner)
        require(base is None or result.get("base") == base)
    row = dict(result, record=key, reused=not executed)
    if bundle_dir is not None:
        try:
            if row['overview']['status'] == 'current':
                row['overview_bundle'] = dict(status='current', published=False)
            else:
                require(row['overview']['status'] == 'review_required' and row['overview_verification']['status'] == 'verified')
                row['overview_bundle'] = overview_bundle.export(
                    root, pin, bundle_dir, guard, replay=bool(repair_revision), rehearsal=row['overview_verification']
                )
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            row['overview_bundle'] = dict(status='held',reason=type(exc).__name__,published=False)
        guard()
    if repair_revision is not None:
        try:
            row['repair_comparison'] = overview_verifier.compare_repair(
                root, pin, row['overview'], row['overview_verification'], repair_revision, guard
            )
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            row['repair_comparison'] = dict(status='held',reason=type(exc).__name__,approval=None,
                                            acceptance=None,dispatch_authorized=False)
        guard()
    if comparison:
        try:
            row["comparison"] = compare(row, *comparison, guard)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            RuntimeError,
            AttributeError,
        ) as exc:
            row["comparison"] = dict(
                status="held", error=type(exc).__name__, acceptance=None, dispatch_authorized=False
            )
        guard()
    return row
