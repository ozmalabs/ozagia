"""Separate offline checker for reviewed storage test increments."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ozagia.core import diagnostic_suite, sdk_receipt_tests as receipts
from ozagia.core.media_delivery import git
from ozagia.core.work_generation import digest
from ozagia.core.proposal_reconciliation import replay
from . import sdk_reverse_case as case
from .local_authority import require

TARGET = "conformance/suites/core/test_storage_supplement.py"
CASES = {
    '6a805180ed9a2f96f3be014c59222ba41006c76b': ('17811ea88caaab969ca3cc32dd1129ee91135857', 26, 'test_cursor_is_local_to_collection'),
    'ddcdcf8ae767b4fb5c08179401f03935bfbf6e0a': ('6a805180ed9a2f96f3be014c59222ba41006c76b', 25, 'test_receipts_are_local_to_collection'),
    'f92b99ef83b43021c46ca63e8b201abd98f8ec00': ('ddcdcf8ae767b4fb5c08179401f03935bfbf6e0a', 24, 'test_rejection_does_not_reserve_another_callers_request'),
    '91f4fb8d1d67979b45439fbbaf6fa8e6cffe2293': ('f92b99ef83b43021c46ca63e8b201abd98f8ec00', 23, 'test_rejected_receipts_are_local_to_caller'),
    '87a59a7ddb7761fb513031a0e032de1c0073f369': ('91f4fb8d1d67979b45439fbbaf6fa8e6cffe2293', 22, 'test_denied_change_precedes_rejection_conflict'),
    '79fa2a3630f340185de890a03e7155bbc0eac801': ('87a59a7ddb7761fb513031a0e032de1c0073f369', 21, 'test_denied_retry_preserves_rejection'),
    'cbfad86dc7cbfe8c8c1e79ce4c82910bc948be5d': (
        '79fa2a3630f340185de890a03e7155bbc0eac801', 20, 'test_denied_commit_leaves_request_unused',
    ),
    'fe18a542b374abb89ba0d682f9572ab99cb61482': (
        'cbfad86dc7cbfe8c8c1e79ce4c82910bc948be5d', 19, 'test_conflict_preserves_rejected_receipt',
    ),
    '4aacb9f3b1514b10c47d63d728c7cc875526c8a9': (
        'fe18a542b374abb89ba0d682f9572ab99cb61482', 18, 'test_rejected_receipt_item_authority',
    ),
    '9071eff29ff1f9a65f773ccf7bd0db584cfc3039': (
        '4aacb9f3b1514b10c47d63d728c7cc875526c8a9', 17, 'test_receipt_request_authority',
    ),
    '54a3fc7315fc8e76973c16e32c02c7328e1f0505': (
        '9071eff29ff1f9a65f773ccf7bd0db584cfc3039', 16, 'test_stale_retry_has_no_write',
    ),
    '382e0babf56c455783b11e898141dc32fa08817c': (
        '54a3fc7315fc8e76973c16e32c02c7328e1f0505', 15, 'test_quota_retry_has_no_write',
    ),
    "1eba08e12ac0cbd02b75e776c95b475459d211cb": (
        "382e0babf56c455783b11e898141dc32fa08817c",
        14,
        "test_retry_preserves_newer_head",
    ),
    "bae48b78021afe81f18a5b92aed1a4ef7356aa29": (
        "1eba08e12ac0cbd02b75e776c95b475459d211cb",
        13,
        "test_exact_retry_after_revocation",
    ),
    "31801fc01ff8fcd38e1d9fc10afc638fa193c8f6": (
        "bae48b78021afe81f18a5b92aed1a4ef7356aa29",
        13,
        "test_retry_item_conflict",
    ),
    "358cd91a9bf47a42ee85e151edbefd67907bb98b": (
        "31801fc01ff8fcd38e1d9fc10afc638fa193c8f6",
        12,
        "test_retry_item_conflict",
    ),
    "fa14f8a272c4a51f67282107867e24eb0a03f5f4": (
        "358cd91a9bf47a42ee85e151edbefd67907bb98b",
        11,
        "test_retry_expected_revision_conflict",
    ),
    "00ab5e78d5e2be99d3a215333ec5210c045ab8b9": (
        "6322eb9a3c120643a4c41dd1613fc690b2ffa0a1",
        9,
        "test_request_id_is_local_to_caller",
    ),
    "6322eb9a3c120643a4c41dd1613fc690b2ffa0a1": (
        "fa14f8a272c4a51f67282107867e24eb0a03f5f4",
        10,
        "test_retry_media_type_conflict",
    ),
}


def control(source, count, name=None):
    if name == 'test_cursor_is_local_to_collection':
        require(count == 26)
        old = b"            previous, rows = self.cursors.get(cursor, (None, ()))\n"
        new = b"            previous, rows = self.authorize._catalog.get(cursor, (None, ()))\n"
        register = b"            self.cursors[next_cursor] = context, rows[1:]\n"
        require(source.count(register)==1)
        source=source.replace(register, register+b"            self.authorize._catalog = self.cursors\n")
    elif name == 'test_receipts_are_local_to_collection':
        require(count == 25)
        old = b"        self.handles = {}\n"
        new = b"""        self._peer = getattr(authorize, '_collection', None)
        authorize._collection = self
        if self._peer is not None:
            self.receipts = self._peer.receipts
""" + old
    elif name == 'test_rejection_does_not_reserve_another_callers_request':
        require(count == 24)
        old = b"        if key in self.receipts:\n"
        new = b"""        if any(k[0] != caller and k[1] == request_id and v[1][0] == 'stale_revision'
               for k, v in self.receipts.items()):
            return ('stale_revision', None)
""" + old
    elif name == 'test_rejected_receipts_are_local_to_caller':
        require(count == 23)
        old = b"        if (caller, request_id) not in self.receipts:\n"
        new = b"""        if (caller, request_id) not in self.receipts and any(
                key[1] == request_id and result[1][0] == 'stale_revision'
                for key, result in self.receipts.items()):
            raise Refused('stale_revision')
""" + old
    elif name == 'test_denied_change_precedes_rejection_conflict':
        require(count == 22)
        old = b"        self.check(caller, 'commit', item)\n"
        new = b"""        try:
            self.check(caller, 'commit', item)
        except Refused:
            saved = self.receipts.get((caller, request_id))
            if saved and saved[1][0] == 'stale_revision' and saved[0] != (item, expected, media_type, encoding, value):
                raise Refused('conflict')
            raise
"""
    elif name == 'test_denied_retry_preserves_rejection':
        require(count == 21)
        old = b"        self.check(caller, 'commit', item)\n"
        new = b"""        prior = self.receipts.get((caller, request_id))
        if prior and prior[1][0] == 'stale_revision' and not self.authorize(caller, 'commit', item):
            self.receipts[caller, request_id] = prior[0], ('quota', None)
""" + old
    elif name == 'test_denied_commit_leaves_request_unused':
        require(count == 20)
        old = b"        self.check(caller, 'commit', item)\n"
        new = b"""        if (caller, request_id) not in self.receipts and self.authorize(caller, 'commit', item) is False:
            self.receipts[caller, request_id] = ((item, expected, media_type, encoding, value), ('quota', None))
""" + old
    elif name == 'test_conflict_preserves_rejected_receipt':
        require(count == 19)
        old = b"                raise Refused('conflict')\n"
        new = b"                if outcome[0] == 'quota':\n                    self.receipts[key] = content, outcome\n" + old
    elif name == 'test_rejected_receipt_item_authority':
        require(count == 18)
        old = b"        self.check(caller, 'lookup', content[0])\n"
        new = b"        if outcome[0] == 'stale_revision':\n            return outcome\n" + old
    elif name == 'test_receipt_request_authority':
        require(count == 17)
        old = b"        self.check(caller, 'lookup', None)\n"
        new = b"        if (caller, request_id) in self.receipts:\n    " + old
    elif name == 'test_stale_retry_has_no_write':
        require(count == 16)
        old = b'            return outcome\n'
        new = b"            if outcome == ('stale_revision', None) and expected == self.heads.get(item):\n                self.values[item, 'orphan'] = media_type, value\n" + old
    elif name == 'test_quota_retry_has_no_write':
        require(count == 15)
        old = b'            return outcome\n'
        new = b"            if outcome == ('quota', None):\n                self.values[item, 'orphan'] = media_type, value\n" + old
    elif name == "test_retry_preserves_newer_head":
        require(count == 14)
        old = b"            return outcome\n"
        new = (
            b"            if outcome[0] == 'committed' and self.heads[item] != outcome[1]:\n                self.values[item, 'extra'] = media_type, value\n"
            + old
        )
    elif name == "test_exact_retry_after_revocation":
        require(count == 13)
        old = b"        self.check(caller, 'commit', item)"
        new = b"""        if self.receipts.get((caller, request_id), (None,))[0] != (item, expected, media_type, encoding, value):
            self.check(caller, 'commit', item)"""
    elif count == 9:
        old = b"if key in self.receipts:"
        new = b"if caller == 'b' and ('a', request_id) in self.receipts:\n            raise Refused('conflict')\n        if key in self.receipts:"
    elif count == 13:
        old = b"                raise Refused('conflict')"
        new = (
            b"                if item != original[0]:\n                    self.values[item, 'orphan'] = media_type, value\n"
            + old
        )
    elif count == 12:
        old = b"if content != original:"
        new = b"if content[1:] != original[1:]:"
    elif count == 11:
        old = b"if content != original:"
        new = b"if content[:1]+content[2:] != original[:1]+original[2:]:"
    else:
        require(count == 10)
        old = b"if content != original:"
        new = b"if content[:2]+content[3:] != original[:2]+original[3:]:"
    require(source.count(old) == 1)
    return source.replace(old, new)


def verify(root, base, patch):
    event_folder = root / ".ozagia/sdk-events" / digest(str(root))

    def guard():
        require(
            not any(
                os.path.lexists(d / n)
                for d in (
                    root,
                    root / ".ozagia",
                    event_folder,
                    root / ".ozagia/sdk-candidates",
                    root / ".ozagia/sdk-candidates" / base,
                )
                for n in ("STOP", "PAUSE")
            )
        )
        require(git(root, "rev-parse", "HEAD").decode().strip() == base)

    guard()
    blob = git(root, "rev-parse", base + ":" + TARGET).decode().strip()
    require(blob in CASES)
    product_blob, count, name = CASES[blob]
    expected = "test_storage_supplement.StorageSupplement." + name
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for path, pin in (
            (TARGET, blob),
            (receipts.TEST, "2ffdb84430b2995a7d8cd9a1b32502e8015a63dd"),
            (receipts.PATH, "45f537d5753855a76198470f05794911d537db40"),
        ):
            require(
                git(root, "ls-tree", base, "--", path) == f"100644 blob {pin}\t{path}\n".encode()
            )
            (folder / path).parent.mkdir(exist_ok=True, parents=True)
            (folder / path).write_bytes(git(root, "show", base + ":" + path))
        target = folder / TARGET
        data = replay(target.read_text(), patch, TARGET, plan=True).encode()
        changed = control((folder / receipts.PATH).read_bytes(), count, name)
        extending = count == 13 and name == "test_retry_item_conflict"

        def run(mutated):
            guard()
            row = diagnostic_suite.run_suite(
                {k: folder / k for k in ("tools", "conformance")},
                [receipts.MODULE, "test_storage_supplement"],
                [],
                folder,
                overlay=(receipts.PATH, changed) if mutated else None,
            )
            require(not row["errors"] and not row["excluded"])
            return row

        before = run(True)
        require(
            before["count"] == count
            and not before["failures"]
            and (expected in before["tests"]) == extending
        )
        target.write_bytes(data)
        require(
            git(root, "hash-object", "--no-filters", str(target)).decode().strip() == product_blob
        )
        tree = case.candidate_tree(root, base, patch.encode(), data, path=TARGET)
        after = run(False)
        hit = run(True)
        require(
            not after["failures"]
            and after["count"] == count + int(not extending)
            and sorted(after["tests"]) == sorted(set(before["tests"]) | {expected})
        )
        require(
            hit["tests"] == after["tests"]
            and hit["failed_tests"] == [expected]
            and hit["failures"] == 1
        )
        guard()
        return dict(
            base=base,
            tree=tree,
            product=case.checksum(data),
            verified=True,
            results=dict(
                parent_with_fault_passed=before["count"],
                candidate_passed=after["count"],
                candidate_with_fault_failed=hit["failed_tests"],
            ),
            tests=after["tests"],
            detected=expected,
            pid=os.getpid(),
            approval=None,
            verification="local process",
        )


def review(root, base, proposal, tree, guard, *, stage=None, epoch=None):
    guard()
    with tempfile.TemporaryDirectory() as tmp:
        raw = subprocess.check_output(
            [
                sys.executable,
                "-IB",
                "-m",
                __name__,
                str(root),
                base,
                *([] if stage is None else [str(stage), str(epoch)]),
            ],
            input=proposal["preview"].encode(),
            cwd=tmp,
            env=dict(PATH="/usr/bin:/bin", HOME=tmp, LC_ALL="C.UTF-8"),
            timeout=180,
        )
    guard()
    result = json.loads(raw)
    require(result["pid"] != os.getpid() and result["tree"] == tree)
    return result


def leased_review(root, base, patch, stage, epoch):
    from .local_sdk_workers import leased

    require(
        stage.resolve(strict=True) == stage
        and stage.is_dir()
        and stage.stat().st_uid == os.geteuid()
        and not stage.stat().st_mode & 0o077
    )

    def stopped():
        return any(
            os.path.lexists(d / n)
            for d in (root, root / ".ozagia", stage, stage.parent.parent)
            for n in ("STOP", "PAUSE")
        )

    row = leased(stage, "review", stopped, lambda: verify(root, base, patch), epoch=epoch)
    result = row.pop("value")
    return dict(result, review_lease=row)


if __name__ == "__main__":
    require(len(sys.argv) in (3, 5))
    args = (Path(sys.argv[1]), sys.argv[2], sys.stdin.read())
    print(
        json.dumps(
            verify(*args)
            if len(sys.argv) == 3
            else leased_review(*args, Path(sys.argv[3]), int(sys.argv[4]))
        )
    )
