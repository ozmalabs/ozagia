"""Offline comparison of reviewed SDK storage pull requests and main push captures."""

import argparse
import json
import os
from pathlib import Path
import re

from ozagia.core import consumer_intake as inputs, sdk_tracking_ci as ci
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from .local_authority import require

TARGET = "conformance/suites/core/test_storage_supplement.py"


def compare(root, manifest, pin):
    root = Path(root).resolve(strict=True)
    manifest = Path(manifest).absolute()
    require(manifest.resolve(strict=True) == manifest)
    folder = manifest.parent
    saved = {}

    def guard():
        require(
            not any(
                os.path.lexists(d / n)
                for d in (root, root / ".ozagia", folder)
                for n in ("STOP", "PAUSE")
            )
        )

    def load(path):
        guard()
        raw = inputs.load(path)
        require(raw and len(raw) <= 1048576 and path not in saved)
        saved[path] = raw
        return inputs.parse(raw)

    data = load(manifest)
    require(digest(data) == pin and data["schema"] in (
        "org.ozagia.sdk-storage-history/1", "org.ozagia.sdk-storage-history/2"
    ))
    paired = data["schema"] == "org.ozagia.sdk-storage-history/2"
    rows = data["rows"]
    require(type(rows) is list and 0 < len(rows) <= 32)
    previous = None
    results = []
    runs = set()
    numbers = set()
    for row in rows:
        guard()
        rev = row["mergeCommit"]["oid"]
        base = row["baseRefOid"]
        number = row["number"]
        require(
            all(
                type(x) is str and re.fullmatch("[0-9a-f]{40}", x)
                for x in (rev, base, row["headRefOid"], row["headTree"])
            )
        )
        require(
            row["state"] == "MERGED"
            and row["baseRefName"] == "main"
            and type(number) is int
            and number > 0
            and number not in numbers
        )
        require(previous is None or previous == base)
        require(
            git(root, "show", "-s", "--format=%P %T", rev).decode().split()
            == [base, row["headTree"]]
        )
        require(
            git(
                root,
                "diff",
                "--no-renames",
                "--ignore-submodules=none",
                "--name-only",
                "-z",
                base,
                rev,
            )
            == TARGET.encode() + b"\0"
        )
        require(git(root, "ls-tree", rev, "--", TARGET).startswith(b"100644 blob "))
        plan = load(folder / f"sdk-{rev[:8]}-review.json")
        capture = load(folder / f"sdk-{rev[:8]}-ci.json")
        require(set(plan["runs"]) == set(ci.ROLE_RUNS))
        evidence = ci.inspect(capture, tracking=rev, plan=plan, pin=row["review_pin"])
        require(evidence["verified"] is True and runs.isdisjoint(evidence["runs"]))
        runs.update(evidence["runs"])
        extra = {}
        if paired:
            from .sdk_branch_inventory import inventory

            require(git(root, 'show', '-s', '--format=%H %P %T', row['headRefOid']).decode().split()
                    == [row['headRefOid'], base, row['headTree']])
            capture = load(folder / f"sdk{number}-premerge.json")
            require(digest(capture) == row['branch_pin'])
            checks = inventory(capture, row['headRefOid'], row['headRefName'])
            require(runs.isdisjoint(checks['runs']))
            runs.update(checks['runs'])
            extra['branch_checks'] = checks
        numbers.add(number)
        previous = rev
        results.append(
            dict(
                number=number, base=base, head=row["headRefOid"], tree=row["headTree"], ci=evidence, **extra
            )
        )
    for path, raw in saved.items():
        require(path.resolve(strict=True) == path and inputs.load(path) == raw)
    guard()
    return dict(
        scope="historical SDK storage integrations only",
        manifest=pin,
        deliveries=results,
        runs=len(runs),
        jobs=sum(x["ci"]["jobs"] + x.get('branch_checks', {}).get('jobs', 0) for x in results),
        steps=sum(x["ci"]["steps"] + x.get('branch_checks', {}).get('steps', 0) for x in results),
        approval=None,
        acceptance=None,
        live_handover=False,
        dispatch_authorized=False,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pin")
    args = parser.parse_args()
    print(json.dumps(compare(args.checkout, args.manifest, args.pin), sort_keys=True))
