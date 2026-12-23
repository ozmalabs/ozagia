"""Check whether a moving SDK tip retains the reviewed role-lease integration."""

import json
from pathlib import Path
import re

from ozagia.core import consumer_intake, migration_delivery, sdk_tip, sdk_tracking
from ozagia.core.sdk_tracking_ci import RENEWAL
from ozagia.core.work_generation import digest

TEST_PATH = "conformance/suites/python/test_delta_role_lease.py"
REVERSE_TEST = "b385d7a7c8358a02996ca00ec02165e4f7a6b140"
FILES = {
    "conformance/candidates/role-lease-v1.schema.json": "69e5efbc8fa1b10de7b41adc4cd03c52a6fe91eb",
    "conformance/suites/python/test_delta_role_lease.py": "52eddf9bc016c91d8e8962f56b9690a254aa1408",
    "python/ozma_sdk/delta_ledger.py": "6d0ac7cbb05390cba2fb181c5126455c3613f758",
    "python/ozma_sdk/delta_role_lease.py": "ff32d5f91c0801e3164b7c378be4ee1faa8e4390",
    "spec/prose/core/role-lease.md": "74b429091f731ae992744b721e183340b737175b",
}


def compare(repo, revision):
    if type(revision) is not str or not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("invalid SDK revision")
    git = migration_delivery.original
    git(repo, "merge-base", "--is-ancestor", RENEWAL, revision)
    paths = sorted(FILES)
    files = dict(FILES)

    def expected():
        return b"".join(f"100644 blob {files[path]}\t{path}\0".encode() for path in paths)

    for commit in dict.fromkeys((RENEWAL, revision)):
        actual = git(repo, "ls-tree", "-rz", commit, "--", *paths)
        if actual != expected() and commit != RENEWAL and TEST_PATH in files:
            files[TEST_PATH] = REVERSE_TEST
        if actual != expected():
            raise ValueError("role lease file or mode changed")
    return dict(
        baseline=RENEWAL,
        revision=revision,
        files=files,
        scope="five SDK Git paths only",
        retained=True,
        candidate_ci=None,
        approval=None,
        acceptance=None,
        dispatch_authorized=False,
        live_handover=False,
    )


def reconcile(state):
    from ozagia.core.bootstrap_review import read_pair, read_record
    from ozagia.core.review_portfolio import current_portfolio
    from ozagia.core.connected_fixture import V79
    from ozagia.core.renewal_review import _read

    state = Path(state)
    if state.resolve(strict=True) != state:
        raise ValueError("indirect state")
    ref = sdk_tip.tracking(state)

    def inputs():
        if current_portfolio(state.parent).name != "portfolio-v79":
            raise ValueError("stale portfolio")
        queue, review = read_pair(state)
        tip = queue["sdk_tip"]
        revision = sdk_tip.observe(ref)
        if (
            queue["snapshot"] != V79
            or tip["tracking"] != revision
            or digest(tip) != digest(dict(sdk_tracking.report(revision), record=tip["record"]))
        ):
            raise ValueError("changed SDK tracking claim")

        def read(key, kind):
            folder = state / ("generated-" + V79)
            row = read_record(folder, key, V79)
            if row["scope"]["kind"] != kind or digest(
                consumer_intake.parse(_read(folder, key + ".json"))
            ) != digest(row):
                raise ValueError("invalid record")
            return row

        sdk_tracking.audit(dict(snapshot_digest=V79), dict(sdk_tip=tip), queue, read, state)
        return revision, tip["record"], digest([queue, review])

    before = inputs()
    result = compare(ref.parents[4], before[0])
    if before != inputs() or sdk_tip.observe(ref) != before[0]:
        raise consumer_intake.InputChanged("SDK moved during comparison")
    return dict(result, record=before[1], portfolio_packet=before[2], snapshot=V79)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    print(json.dumps(reconcile(parser.parse_args().state.absolute()), sort_keys=True))
