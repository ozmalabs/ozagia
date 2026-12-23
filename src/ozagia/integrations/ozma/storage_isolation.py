"""Propose caller isolation coverage only if the reviewed storage suite misses it."""

from pathlib import Path
import tempfile

from ozagia.core import diagnostic_suite, supervised, storage_delivery
from ozagia.core.work_generation import digest
from . import sdk_reverse_case as case
from .local_authority import require

TARGET = storage_delivery.EXTRA
MODEL = "tools/storage_reference.py"
MODULE = "test_storage_supplement"
TEST = MODULE + ".StorageSupplement.test_request_id_is_local_to_caller"
EXPANDED = "6322eb9a3c120643a4c41dd1613fc690b2ffa0a1"
INITIAL = """
    def test_request_id_is_local_to_caller(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^not_found$'):
            self.store.receipt('b', 'id')
        try:
            second = self.store.commit('b', 'id', 'other', None, b'y')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('request ID collided with a different caller')
        self.assertEqual(second, ('committed', '2'))
        self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
        self.assertEqual(self.store.receipt('b', 'id'), second)
        self.assertEqual(self.store.commit('b', 'id', 'other', None, b'y'), second)
"""

REPAIRS = {
    31: (
        "Refused",
        32,
        "        self.assertEqual(self.store.commit('b', 'id', 'other', None, b'y'), second)",
        """\
        try:
            retry = self.store.commit('b', 'id', 'other', None, b'y')
        except Refused as exc:
            if str(exc) != 'conflict':
                raise
            self.fail('exact retry conflicted for the second caller')
        self.assertEqual(retry, second)""",
    ),
    48: (
        "KeyError",
        50,
        """\
        with self.assertRaisesRegex(Refused, '^not_found$'):
            self.store.receipt('b', 'id')""",
        """\
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('b', 'id')
        except KeyError as exc:
            if exc.args != (('b', 'id'),):
                raise
            self.fail('missing caller receipt leaked an internal lookup error')""",
    ),
}


def repair(lines):
    text = INITIAL
    for line in lines:
        _, _, old, new = REPAIRS[line]
        require(text.count(old) == 1)
        text = text.replace(old, new)
    return text


ADDITION = repair(REPAIRS)

MEDIA_TEST = MODULE + ".StorageSupplement.test_retry_media_type_conflict"
MEDIA_BLOB = "fa14f8a272c4a51f67282107867e24eb0a03f5f4"
MEDIA_CASE = """
    def test_retry_media_type_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', None, b'x', media_type='application/octet-stream')
        self.seed()
"""


REVISION_TEST = MODULE + ".StorageSupplement.test_retry_expected_revision_conflict"
REVISION_BLOB = "358cd91a9bf47a42ee85e151edbefd67907bb98b"
REVISION_CASE = """
    def test_retry_expected_revision_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'item', '1', b'x')
        self.seed()
"""


def retry_control(model, revision_field=False):
    field = b"content = item, expected, media_type, encoding, value"
    require(model.count(field) == 1)
    replacement = (
        b"content = item, None, media_type, encoding, value"
        if revision_field
        else b"content = item, expected, None, encoding, value"
    )
    return model.replace(field, replacement)


def retry_proposal(root, revision, current, storage, folder, original, model):
    revision_field = storage["files"][TARGET] == MEDIA_BLOB
    test, addition, kind = (
        (REVISION_TEST, REVISION_CASE, "retry-expected-revision")
        if revision_field
        else (MEDIA_TEST, MEDIA_CASE, "retry-media-type")
    )
    changed = retry_control(model, revision_field)
    expected = storage["tests"][2:]

    def check(data):
        with tempfile.TemporaryDirectory(dir=folder) as attempt:
            target = Path(attempt) / TARGET
            target.parent.mkdir(parents=True)
            target.write_bytes(data)
            mounts = dict(tools=folder / "tools", conformance=Path(attempt) / "conformance")
            for overlay in (None, (MODEL, changed)):
                require(current() == revision)
                row = diagnostic_suite.run_suite(mounts, [MODULE], [], folder, overlay=overlay)
                require(not row["errors"] and not row["excluded"])
                require(
                    sorted(row["tests"]) == sorted(expected + ([] if data == original else [test]))
                )
                if not overlay or data == original:
                    require(not row["failures"])
                else:
                    require(row["failures"] == 1 and row["failed_tests"] == [test])
        return [kind + " omission survived"] if data == original else []

    packet = dict(
        task=dict(id="ozma-sdk:storage:" + kind),
        revision=revision,
        snapshot=digest(storage),
    )
    report, text = supervised.propose(
        folder,
        TARGET,
        case.checksum(original),
        packet,
        check,
        [(kind, lambda src, _: src + addition)],
    )
    require(report["status"] == "review_required" and current() == revision)
    patch = report["diff"].replace(
        f"--- {TARGET}\n+++ {TARGET}\n", f"--- a/{TARGET}\n+++ b/{TARGET}\n", 1
    )
    tree = case.candidate_tree(root, revision, patch.encode(), text.encode(), path=TARGET)
    return dict(
        status="review_required",
        revision=revision,
        preview=patch,
        attempts=report["attempts"],
        candidate_tree=tree,
        passed=sorted([*expected, test]),
        detected=[test],
        product=case.checksum(text.encode()),
        acceptance=None,
        dispatch_authorized=False,
        independent_review=False,
    )


def reconcile(root, folder, revision, files, storage, verified):
    """Read the direct parent's completed proposal and its two dependencies."""
    from .sdk_events import completed_selection
    from ozagia.core.proposal_reconciliation import replay
    from ozagia.core.work_generation import StartHistory, prior_selections

    git = case.retention.migration_delivery.original
    chain = git(root, "rev-list", "--parents", "-n", "1", revision).decode().split()
    if len(chain) != 2 or chain[0] != revision:
        return None
    parent = chain[1]
    snapshot = digest([str(root), parent, files])
    selected = prior_selections(folder, snapshot)
    if not selected:
        return None
    history = StartHistory(folder, snapshot, readonly=True)
    rows = {}
    for key, count in selected.items():
        require(count == 1)
        row = completed_selection(folder, snapshot, key, history)
        if row is not None:
            rows[key] = row
    field, test = {
        MEDIA_BLOB: ("followup", MEDIA_TEST),
        REVISION_BLOB: ("revision_check", REVISION_TEST),
    }.get(storage["files"][TARGET], (None, TEST))
    candidates = [
        k
        for k, r in rows.items()
        if r["scope"]["kind"] == "storage-isolation"
        and r["status"] == "observed"
        and (r["result"].get(field, {}) if field else r["result"]).get("status")
        == "review_required"
    ]
    if len(candidates) != 1:
        return None
    key = candidates[0]
    old = rows[key]["result"]
    if field:
        old = old[field]
        verified = verified[field]
    cursor = key
    for kind in ("storage-isolation", "storage-reference", "local-sdk-verify"):
        row = rows[cursor]
        scope = row["scope"]
        require(
            scope["kind"] == kind
            and scope["project"] == "ozma-sdk"
            and row["status"] == "observed"
            and row["result"]["revision"] == parent
        )
        if kind == "local-sdk-verify":
            require(
                not scope["parents"]
                and row["result"]["files"] == files
                and row["result"]["status"] == "passed"
            )
            break
        require(len(scope["parents"]) == 1)
        cursor, pin = next(iter(scope["parents"].items()))
        require(
            cursor in rows
            and digest(rows[cursor]["result"]) == pin
            and rows[cursor]["result"]["status"] == "passed"
        )
    require(
        old["independent_review"] is False
        and old["dispatch_authorized"] is False
        and old["acceptance"] is None
        and old["passed"] == storage["tests"][2:]
        and old["detected"] == verified["detected"] == [test]
    )
    base = git(root, "show", parent + ":" + TARGET)
    product = git(root, "show", revision + ":" + TARGET)
    require(
        replay(base.decode(), old["preview"], TARGET, plan=True).encode() == product
        and case.checksum(product) == verified["product"] == old["product"]
    )
    tree = git(root, "rev-parse", revision + "^{tree}").decode().strip()
    exact = (
        git(
            root,
            "diff",
            "--no-renames",
            "--ignore-submodules=none",
            "--name-only",
            "-z",
            parent,
            revision,
        )
        == TARGET.encode() + b"\0"
    )
    require(not exact or tree == old["candidate_tree"])
    match = dict(
        preview_record=key,
        base=parent,
        revision=revision,
        product=old["product"],
        integrated_tree=tree,
        candidate_tree_match=tree == old["candidate_tree"],
        exact_single_file=exact,
        acceptance=None,
    )
    if exact:
        from .sdk_integration import candidate_readback

        match["private_candidate"] = candidate_readback(
            root, match, storage["tests"], test, old["preview"]
        )
    return match


def diagnose(line, row, source):
    require(line in REPAIRS and row["errors"] == [TEST] and len(row["details"]) == 1)
    exception, site, old, _ = REPAIRS[line]
    require(source.count(old) == 1)
    caller = source[: source.index(old)].count("\n") + len(old.splitlines())
    require(
        row["details"][0]
        == dict(
            test=TEST, stage="test", exception=exception, frames=[[TARGET, caller], [MODEL, site]]
        )
    )
    return "control-" + str(line) + ":" + exception


def propose(root, revision, current, storage):
    git = case.retention.migration_delivery.original
    require(storage["status"] == "passed" and storage["revision"] == revision == current())
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for path in (TARGET, MODEL):
            require(
                git(root, "rev-parse", revision + ":" + path).decode().strip()
                == storage["files"][path]
            )
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(git(root, "show", revision + ":" + path))
        original = (folder / TARGET).read_bytes()
        model = (folder / MODEL).read_bytes()
        require(model.count(b"key = caller, request_id") == 1)
        # Alias one caller on commit only. Existing single-caller tests must still pass.
        changed = model.replace(
            b"key = caller, request_id", b"key = 'a' if caller == 'b' else caller, request_id"
        )
        mounts = {k: folder / k for k in ("tools", "conformance")}

        def run(control):
            require(current() == revision)
            row = diagnostic_suite.run_suite(
                mounts, [MODULE], [], folder, overlay=(MODEL, changed) if control else None
            )
            require(not row["errors"] and not row["excluded"] and current() == revision)
            return row

        baseline = run(False)
        require(baseline["tests"] == storage["tests"][2:] and not baseline["failures"])
        control = run(True)
        if storage["files"][TARGET] in (EXPANDED, MEDIA_BLOB, REVISION_BLOB):
            require(
                control["failed_tests"] == [TEST]
                and control["failures"] == 1
                and TEST in baseline["tests"]
            )
            extra = {}
            if storage["files"][TARGET] in (MEDIA_BLOB, REVISION_BLOB):
                changed = retry_control(model)
                result = run(True)
                require(result["failed_tests"] == [MEDIA_TEST] and result["failures"] == 1)
                followup = dict(
                    status="verified",
                    revision=revision,
                    detected=[MEDIA_TEST],
                    product=case.checksum(original),
                    acceptance=None,
                )
                if storage["files"][TARGET] == REVISION_BLOB:
                    changed = retry_control(model, True)
                    result = run(True)
                    require(result["failed_tests"] == [REVISION_TEST] and result["failures"] == 1)
                    extra["revision_check"] = dict(followup, detected=[REVISION_TEST])
                else:
                    extra["revision_check"] = retry_proposal(
                        root, revision, current, storage, folder, original, model
                    )
            else:
                followup = retry_proposal(root, revision, current, storage, folder, original, model)
            return dict(
                status="verified",
                followup=followup,
                **extra,
                revision=revision,
                detected=[TEST],
                product=case.checksum(original),
                acceptance=None,
            )
        if control["failures"]:
            return dict(status="already_detected", revision=revision, acceptance=None)
        packet = dict(
            task=dict(id="ozma-sdk:storage:caller-isolation"),
            revision=revision,
            snapshot=digest(storage),
        )

        from ozagia.core import sdk_receipt_tests as receipts

        controls = receipts.controls(folder)
        fixes = []

        def check(data):
            if data == original:
                return ["caller collision survived"]
            require(current() == revision)
            failures = []
            with tempfile.TemporaryDirectory(dir=folder) as attempt:
                target = Path(attempt) / TARGET
                target.parent.mkdir(parents=True)
                target.write_bytes(data)
                projection = dict(mounts, conformance=Path(attempt) / "conformance")
                for line, raw in controls:
                    # The first-write control belongs to the separate receipt recovery suite.
                    if line == 29:
                        continue
                    require(current() == revision)
                    row = diagnostic_suite.run_suite(
                        projection, [MODULE], [], folder, overlay=(MODEL, raw)
                    )
                    require(
                        sorted(row["tests"]) == sorted([*baseline["tests"], TEST])
                        and not row["excluded"]
                        and row["failures"] > 0
                    )
                    if row["errors"]:
                        failures.append(diagnose(line, row, data.decode()))
                        fixes.append(line)
                    elif line in fixes:
                        require(TEST in row["failed_tests"])
            return failures

        def corrected(source, failures):
            require(fixes and len(fixes) == len(failures) == len(set(fixes)))
            return source + repair(fixes)

        report, text = supervised.propose(
            folder,
            TARGET,
            case.checksum(original),
            packet,
            check,
            [
                ("caller-replay", lambda source, _: source + INITIAL),
                ("classify-known-errors", corrected),
            ],
        )
        require(report["status"] == "review_required" and current() == revision)
        supervised.stage(folder, TARGET, report["base"], text, case.checksum(text.encode()))
        after = run(False)
        require(
            not after["failures"] and sorted(after["tests"]) == sorted([*baseline["tests"], TEST])
        )
        negative = run(True)
        require(
            negative["failures"] == 1
            and negative["failed_tests"] == [TEST]
            and negative["tests"] == after["tests"]
        )
        patch = report["diff"].replace(
            "--- " + TARGET + "\n+++ " + TARGET + "\n",
            "--- a/" + TARGET + "\n+++ b/" + TARGET + "\n",
            1,
        )
        tree = case.candidate_tree(root, revision, patch.encode(), text.encode(), path=TARGET)
        require(current() == revision)
        return dict(
            status="review_required",
            revision=revision,
            preview=patch,
            attempts=report["attempts"],
            candidate_tree=tree,
            passed=after["tests"],
            detected=negative["failed_tests"],
            product=case.checksum(text.encode()),
            acceptance=None,
            dispatch_authorized=False,
            independent_review=False,
        )
