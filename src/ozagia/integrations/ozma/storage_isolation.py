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
        if storage["files"][TARGET] == EXPANDED:
            require(
                control["failed_tests"] == [TEST]
                and control["failures"] == 1
                and TEST in baseline["tests"]
            )
            return dict(
                status="verified",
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
