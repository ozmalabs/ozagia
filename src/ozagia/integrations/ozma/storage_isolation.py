"""Propose caller isolation coverage only if the reviewed storage suite misses it."""

import json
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


CONTRACT = "spec/contracts/item-store-draft-1.json"
CONTRACT_BLOB = "57acef572d1e3e09000669436442862916dd0664"
ITEM_TEST = MODULE + ".StorageSupplement.test_retry_item_conflict"
ITEM_BLOB = "31801fc01ff8fcd38e1d9fc10afc638fa193c8f6"
ITEM_CASE = """
    def test_retry_item_conflict(self):
        self.seed()
        with self.assertRaisesRegex(Refused, '^conflict$'):
            self.store.commit('a', 'id', 'other', None, b'x')
        self.seed()
"""


def contract_scan(root, revision, current, folder, model, baseline):
    git = case.retention.migration_delivery.original
    if (
        git(root, "ls-tree", revision, "--", CONTRACT)
        != f"100644 blob {CONTRACT_BLOB}\t{CONTRACT}\n".encode()
    ):
        return dict(status="held", reason="unreviewed contract", revision=revision)
    op = json.loads(git(root, "show", revision + ":" + CONTRACT))["operations"]["commit"]
    fields = [name for name in op["input"]["required"] if name != "requestId"]
    require(
        fields == ["item", "expectedRevision", "mediaType", "encoding", "value"]
        and op["repeatSafe"] is True
    )
    hits = {}
    for index, name in enumerate(fields):
        require(current() == revision)
        changed = omit(model, index)
        row = diagnostic_suite.run_suite(
            {k: folder / k for k in ("tools", "conformance")},
            [MODULE],
            [],
            folder,
            overlay=(MODEL, changed),
        )
        require(
            row["tests"] == baseline
            and not row["errors"]
            and not row["excluded"]
            and row["failures"] == len(row["failed_tests"])
        )
        hits[name] = row["failed_tests"]
    require(current() == revision)
    gaps = [name for name in fields if not hits[name]]
    # The separately reviewed reference suite already checks encoding on retry.
    reference = "conformance/suites/core/test_storage_reference.py"
    if (
        git(root, "ls-tree", revision, "--", reference)
        != b"100644 blob fe1f5426b7cffab5b8e40fea97d82eb0bc29e331\t" + reference.encode() + b"\n"
    ):
        return dict(status="held", reason="unreviewed reference suite", revision=revision)
    pending = [name for name in gaps if name != "encoding"]
    return dict(
        status="observed",
        revision=revision,
        contract=CONTRACT_BLOB,
        scope=MODULE,
        detected=hits,
        uncovered=gaps,
        covered_elsewhere=["encoding"],
        pending=pending,
        selected=pending[0] if pending else None,
    )


def omit(model, index):
    names = [b"item", b"expected", b"media_type", b"encoding", b"value"]
    field = b"content = " + b", ".join(names)
    require(model.count(field) == 1 and 0 <= index < len(names))
    names[index] = b"None"
    return model.replace(field, b"content = " + b", ".join(names))


def retry_control(model, revision_field=False):
    return omit(model, 1 if revision_field else 2)


EFFECT_BLOB = "bae48b78021afe81f18a5b92aed1a4ef7356aa29"
REVOCATION_BLOB = "1eba08e12ac0cbd02b75e776c95b475459d211cb"
HEAD_BLOB = "382e0babf56c455783b11e898141dc32fa08817c"
QUOTA_BLOB = '54a3fc7315fc8e76973c16e32c02c7328e1f0505'
QUOTA_TEST = MODULE + '.StorageSupplement.test_quota_retry_has_no_write'
QUOTA_CASE = """
    def test_quota_retry_has_no_write(self):
        self.seed()
        args = ('a', 'limited', 'item', '1', b'y')
        self.assertEqual(self.store.commit(*args, quota=True), ('quota', None))
        try:
            self.assertEqual(self.store.commit(*args), ('quota', None))
        except Refused as exc:
            self.fail(f'quota replay refused: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'z'), ('committed', '2'))
"""

STALE_BLOB = '9071eff29ff1f9a65f773ccf7bd0db584cfc3039'
DENIED_TEST = MODULE + '.StorageSupplement.test_denied_commit_leaves_request_unused'
DENIED_CASE = '''
    def test_denied_commit_leaves_request_unused(self):
        self.store.authorize = lambda caller, op, item: op != 'commit'
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('a', 'id', 'item', None, b'x')
        self.store.authorize = lambda *_: True
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('a', 'id')
            self.assertEqual(self.store.page('a', None), ((), None))
            self.assertEqual(self.store.commit('a', 'id', 'item', None, b'y'), ('committed', '1'))
            self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
        except (KeyError, Refused) as exc:
            self.fail(f'first authorized commit or receipt lookup failed: {exc}')
'''


RETRY_BLOB = '87a59a7ddb7761fb513031a0e032de1c0073f369'
RETRY_TEST = MODULE + '.StorageSupplement.test_denied_retry_preserves_rejection'
RETRY_CASE = '''
    def test_denied_retry_preserves_rejection(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected, b'x')
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, quota=(status == 'quota')), recorded)
            self.store.authorize = lambda caller, op, item: op != 'commit'
            try:
                with self.assertRaisesRegex(Refused, '^denied$'):
                    self.store.commit(*args)
            finally:
                self.store.authorize = lambda *_: True
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.commit(*args), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'denied retry damaged the original receipt: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))
'''

CHANGE_BLOB = '91f4fb8d1d67979b45439fbbaf6fa8e6cffe2293'
CHANGE_TEST = MODULE + '.StorageSupplement.test_denied_change_precedes_rejection_conflict'
CHANGE_CASE = '''
    def test_denied_change_precedes_rejection_conflict(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected)
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, b'x', quota=(status == 'quota')), recorded)
            self.store.authorize = lambda caller, op, item: op != 'commit'
            try:
                with self.assertRaisesRegex(Refused, '^denied$'):
                    self.store.commit(*args, b'y')
            finally:
                self.store.authorize = lambda *_: True
            with self.assertRaisesRegex(Refused, '^conflict$'):
                self.store.commit(*args, b'y')
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'original receipt lost after changed retry: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))
'''

SCOPE_BLOB = 'f92b99ef83b43021c46ca63e8b201abd98f8ec00'
SCOPE_TEST = MODULE + '.StorageSupplement.test_rejected_receipts_are_local_to_caller'
SCOPE_CASE = '''
    def test_rejected_receipts_are_local_to_caller(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            recorded = (status, None)
            self.assertEqual(self.store.commit('a', status, 'item', expected, b'x',
                                               quota=(status == 'quota')), recorded)
            try:
                with self.assertRaisesRegex(Refused, '^not_found$'):
                    self.store.receipt('other', status)
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (KeyError, Refused) as exc:
                self.fail(f'rejected receipt lookup failed: {exc}')
'''

REUSE_BLOB = 'ddcdcf8ae767b4fb5c08179401f03935bfbf6e0a'
REUSE_TEST = MODULE + '.StorageSupplement.test_rejection_does_not_reserve_another_callers_request'
REUSE_CASE = '''
    def test_rejection_does_not_reserve_another_callers_request(self):
        for status, expected, revision in (('quota', None, '1'), ('stale_revision', 'missing', '2')):
            recorded = (status, None)
            self.assertEqual(self.store.commit('a', status, status, expected, b'x',
                                               quota=(status == 'quota')), recorded)
            try:
                accepted = ('committed', revision)
                self.assertEqual(self.store.commit('b', status, status, None, b'y'), accepted)
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.receipt('b', status), accepted)
            except (KeyError, Refused) as exc:
                self.fail(f'request ID collision after rejection: {exc}')
'''

COLLECTION_BLOB = '6a805180ed9a2f96f3be014c59222ba41006c76b'
COLLECTION_TEST = MODULE + '.StorageSupplement.test_receipts_are_local_to_collection'
COLLECTION_CASE = '''
    def test_receipts_are_local_to_collection(self):
        def allow(*_):
            return True

        first = Collection(allow, lambda _: 1)
        second = Collection(allow, lambda _: 1)
        rejected = ('quota', None)
        committed = ('committed', '1')
        self.assertEqual(first.commit('a', 'id', 'item', None, b'x', quota=True), rejected)
        try:
            with self.assertRaisesRegex(Refused, '^not_found$'):
                second.receipt('a', 'id')
            self.assertEqual(second.commit('a', 'id', 'item', None, b'y'), committed)
            self.assertEqual(first.receipt('a', 'id'), rejected)
            self.assertEqual(second.receipt('a', 'id'), committed)
        except (KeyError, Refused) as exc:
            self.fail(f'receipt crossed a collection boundary: {exc}')
'''

CURSOR_BLOB = '17811ea88caaab969ca3cc32dd1129ee91135857'
CURSOR_TEST = MODULE + '.StorageSupplement.test_cursor_is_local_to_collection'
CURSOR_CASE = """
    def test_cursor_is_local_to_collection(self):
        def allow(*_):
            return True

        first = Collection(allow, lambda _: 1)
        second = Collection(allow, lambda _: 1)
        first.commit('a', 'one', 'first', None, b'x')
        first.commit('a', 'two', 'second', None, b'y')
        rows, cursor = first.page('a', None)
        self.assertEqual(rows, (('first', '1'),))
        self.assertIsNotNone(cursor)
        with self.assertRaisesRegex(Refused, '^cursor_invalid$'):
            second.page('a', None, cursor=cursor)
        self.assertEqual(first.page('a', None, cursor=cursor), ((('second', '2'),), None))
"""


def cursor_control(model):
    anchor=b"        self.cursors = {}\n"
    require(model.count(anchor)==1)
    return model.replace(anchor,b"        self.cursors = vars(authorize).setdefault('cursors', {})\n")


def collection_control(model):
    anchor = b"        self.receipts = {}\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, b"        self.receipts = vars(authorize).setdefault('receipts', {})\n")

def reuse_control(model):
    anchor = b"        key = caller, request_id\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, anchor + b"""        for (owner, request), (_, prior) in self.receipts.items():
            if owner != caller and request == request_id and prior[0] == 'quota':
                raise Refused('conflict')
""")

def scope_control(model):
    anchor = b"            raise Refused('not_found')\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, b"""            for (_, key), (_, outcome) in self.receipts.items():
                if key == request_id and outcome[0] == 'quota':
                    return outcome
""" + anchor)

def denied_change_control(model):
    anchor = b"        self.check(caller, 'commit', item)\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, b"""        prior = self.receipts.get((caller, request_id))
        if prior and prior[1][0] == 'quota' and prior[0][-1] != value:
            raise Refused('conflict')
""" + anchor)

def denied_change_scan(root,revision,current,storage,folder,original,model,baseline,followup,probe):
    # The reviewed contract requires authorization before inspecting a receipt.
    git = case.retention.migration_delivery.original
    op=json.loads(git(root,'show',revision+':'+CONTRACT))['operations']['commit']
    require('Authorize before checking the receipt.' in op['guarantees'][1])
    observed=probe(denied_change_control(model))
    require(observed['tests']==baseline['tests'])
    if storage['files'][TARGET] in (CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
        require(observed['failed_tests']==[CHANGE_TEST] and observed['failures']==1)
        return dict(followup,detected=[CHANGE_TEST])
    require(not observed['failures'])
    return retry_proposal(root,revision,current,storage,folder,original,model)

def denied_retry_control(model):
    anchor = b"        self.check(caller, 'commit', item)\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, b"""        try:
            self.check(caller, 'commit', item)
        except Refused:
            key = caller, request_id
            if key in self.receipts and self.receipts[key][1][0] == 'quota':
                del self.receipts[key]
            raise
""")

def denied_control(model):
    anchor = b"        self.check(caller, 'commit', item)\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, b"""        try:
            self.check(caller, 'commit', item)
        except Refused:
            self.receipts.setdefault((caller, request_id), ((item, expected, media_type, encoding, value), ('denied', None)))
            raise
""")


CONFLICT_TEST = MODULE + '.StorageSupplement.test_conflict_preserves_rejected_receipt'
CONFLICT_CASE = '''
    def test_conflict_preserves_rejected_receipt(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            args = ('a', status, 'item', expected)
            recorded = (status, None)
            self.assertEqual(self.store.commit(*args, b'x', quota=(status == 'quota')), recorded)
            with self.assertRaisesRegex(Refused, '^conflict$'):
                self.store.commit(*args, b'y')
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
                self.assertEqual(self.store.commit(*args, b'x'), recorded)
            except (Refused, KeyError) as exc:
                self.fail(f'conflict damaged the rejection receipt: {exc}')
            self.assertEqual(self.store.page('a', None), ((), None))
'''


def conflict_control(model, status):
    require(status in ('quota','stale_revision'))
    anchor = b"                raise Refused('conflict')\n"
    require(model.count(anchor)==1)
    return model.replace(anchor, f"                if outcome[0] == {status!r}:\n                    del self.receipts[key]\n".encode()+anchor)


REJECTED_TEST = MODULE + '.StorageSupplement.test_rejected_receipt_item_authority'
REJECTED_CASE = '''
    def test_rejected_receipt_item_authority(self):
        for status, expected in (('quota', None), ('stale_revision', '1')):
            recorded = (status, None)
            outcome = self.store.commit('a', status, 'item', expected, b'x', quota=(status == 'quota'))
            self.assertEqual(outcome, recorded)
            self.store.authorize = lambda caller, op, item: (caller, op, item) != ('a', 'lookup', 'item')
            with self.assertRaisesRegex(Refused, '^denied$'):
                self.store.receipt('a', status)
            self.store.authorize = lambda *_: True
            try:
                self.assertEqual(self.store.receipt('a', status), recorded)
            except (Refused, KeyError) as exc:
                self.fail(f'rejected receipt lost after restoring access: {exc}')
'''


def rejected_control(model):
    check = b"        self.check(caller, 'lookup', content[0])\n"
    require(model.count(check) == 1)
    return model.replace(check, b"        if outcome[0] == 'committed':\n    " + check)


LOOKUP_TEST = MODULE + '.StorageSupplement.test_receipt_request_authority'
LOOKUP_BLOB = '4aacb9f3b1514b10c47d63d728c7cc875526c8a9'
REJECTED_BLOB = 'fe18a542b374abb89ba0d682f9572ab99cb61482'
CONFLICT_BLOB = 'cbfad86dc7cbfe8c8c1e79ce4c82910bc948be5d'
DENIED_BLOB = '79fa2a3630f340185de890a03e7155bbc0eac801'
CONFLICT_BLOBS = (CONFLICT_BLOB, DENIED_BLOB, RETRY_BLOB, CHANGE_BLOB, SCOPE_BLOB, REUSE_BLOB, COLLECTION_BLOB,CURSOR_BLOB)
LOOKUP_BLOBS = (LOOKUP_BLOB, REJECTED_BLOB, *CONFLICT_BLOBS)
LOOKUP_CASE = """
    def test_receipt_request_authority(self):
        self.seed()
        self.store.authorize = lambda caller, op, item: (caller, op, item) != ('a', 'lookup', None)
        for request in ('id', 'missing'):
            with self.assertRaisesRegex(Refused, '^denied$'):
                self.store.receipt('a', request)
        self.store.authorize = lambda *_: True
        try:
            self.assertEqual(self.store.receipt('a', 'id'), ('committed', '1'))
            with self.assertRaisesRegex(Refused, '^not_found$'):
                self.store.receipt('a', 'missing')
        except (Refused, KeyError) as exc:
            self.fail(f'receipt lookup after restoring access failed: {exc}')
"""

def lookup_control(model):
    check = b"        self.check(caller, 'lookup', None)\n"
    require(model.count(check) == 1)
    return model.replace(check, b'')
STALE_TEST = MODULE + '.StorageSupplement.test_stale_retry_has_no_write'
STALE_CASE = """
    def test_stale_retry_has_no_write(self):
        args = ('a', 'early', 'item', '1', b'y')
        self.assertEqual(self.store.commit(*args), ('stale_revision', None))
        self.seed()
        # The expected revision now exists, but the first rejection is terminal.
        try:
            self.assertEqual(self.store.commit(*args), ('stale_revision', None))
        except Refused as exc:
            self.fail(f'stale replay refused: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'y'), ('committed', '2'))
"""

def rejection_write(model, status):
    require(status in ('quota', 'stale_revision'))
    anchor = b'            return outcome\n'
    require(model.count(anchor) == 1)
    condition = f"outcome[0] == '{status}'"
    if status == 'stale_revision':
        condition += ' and expected == self.heads.get(item)'
    return model.replace(anchor, f"            if {condition}:\n                self.heads[item] = 'unexpected'\n".encode() + anchor)

def quota_write(model):
    return rejection_write(model, 'quota')

def rejection_scan(operation, baseline, probe):
    """Choose only a terminal disposition whose replay fault escaped the suite."""
    import re
    matches = re.findall(r'persist (\w+) or (\w+) as terminal rejection receipts', '\n'.join(operation['guarantees']))
    require(matches == [('stale_revision', 'quota')] and operation['repeatSafe'] is True)
    hits = {}
    for status in matches[0]:
        require(status in operation['failures'])
        row = probe(status)
        require(row['tests'] == baseline and not row['errors'] and not row['excluded']
                and row['failures'] == len(row['failed_tests']) and set(row['failed_tests']) <= set(baseline))
        hits[status] = row['failed_tests']
    pending = [status for status, detected in hits.items() if not detected]
    return dict(scope=MODULE, contract=CONTRACT_BLOB, detected=hits, pending=pending, selected=pending[0] if pending else None)

HEAD_TEST = MODULE + ".StorageSupplement.test_retry_preserves_newer_head"
HEAD_CASE = """
    def test_retry_preserves_newer_head(self):
        self.seed()
        self.assertEqual(self.store.commit('a', 'next', 'item', '1', b'y'), ('committed', '2'))
        try:
            self.seed()
        except Refused as exc:
            self.fail(f'exact retry failed after update: {exc}')
        self.assertEqual(self.store.page('a', None), ((('item', '2'),), None))
        self.assertEqual(self.store.commit('a', 'last', 'item', '2', b'z'), ('committed', '3'))
"""


def restore_old_head(model):
    old = b"            return outcome\n"
    require(model.count(old) == 1)
    return model.replace(
        old,
        b"            if outcome[0] == 'committed':\n                self.heads[item] = outcome[1]\n"
        + old,
    )


REVOCATION_TEST = MODULE + ".StorageSupplement.test_exact_retry_after_revocation"
REVOCATION_CASE = """
    def test_exact_retry_after_revocation(self):
        self.seed()
        self.store.authorize = lambda *_: False
        with self.assertRaisesRegex(Refused, '^denied$'):
            self.store.commit('a', 'id', 'item', None, b'x')
        self.store.authorize = lambda *_: True
        try:
            self.seed()
        except Refused as exc:
            self.fail(f'authorized replay failed after restoring access: {exc}')
"""


REPLAY_DIAGNOSTIC = "control-31:Refused on restored exact replay"


def replay_obligations(row, expected, initial):
    require(not row["excluded"] and sorted(row["tests"]) == sorted([*expected, REVOCATION_TEST]))
    require(row["failures"] == len(row["failed_tests"]) and row["failures"] > 0)
    if not initial:
        require(not row["errors"] and not row["details"] and REVOCATION_TEST in row["failed_tests"])
        return []
    require(
        row["errors"] == [REVOCATION_TEST]
        and row["details"]
        == [
            dict(
                test=REVOCATION_TEST,
                stage="test",
                exception="Refused",
                frames=[[TARGET, 116], [TARGET, 16], [MODEL, 32]],
            )
        ]
    )
    return [REPLAY_DIAGNOSTIC]


def revoked_retry(model):
    anchor = b"        self.check(caller, 'commit', item)"
    require(model.count(anchor) == 1)
    return model.replace(
        anchor,
        b"""        if (caller, request_id) in self.receipts:
            original, outcome = self.receipts[caller, request_id]
            if original == (item, expected, media_type, encoding, value):
                return outcome
"""
        + anchor,
    )


EFFECT_CASE = """        self.assertEqual(self.store.page('a', None), ((('item', '1'),), None))
        self.assertEqual(self.store.commit('a', 'next', 'other', None, b'x'), ('committed', '2'))
"""


def effect_control(model):
    target = b"                raise Refused('conflict')"
    require(model.count(target) == 1)
    return model.replace(
        target,
        b"""                if item != original[0]:
                    rev = str(len(self.values)+1)
                    self.values[item, rev] = media_type, value
                    self.heads[item] = rev
"""
        + target,
    )


def retry_proposal(root, revision, current, storage, folder, original, model, *, rejection=None):
    revision_field = storage["files"][TARGET] == MEDIA_BLOB
    test, addition, kind = (
        (REVISION_TEST, REVISION_CASE, "retry-expected-revision")
        if revision_field
        else (MEDIA_TEST, MEDIA_CASE, "retry-media-type")
    )
    extending = storage["files"][TARGET] == ITEM_BLOB
    if storage['files'][TARGET] == COLLECTION_BLOB:
        test, addition, kind = CURSOR_TEST, CURSOR_CASE, 'catalog-cursor-collection'
        changed = cursor_control(model)
    elif storage['files'][TARGET] == REUSE_BLOB:
        test, addition, kind = COLLECTION_TEST, COLLECTION_CASE, 'receipt-collection-scope'
        changed = collection_control(model)
    elif storage['files'][TARGET] == SCOPE_BLOB:
        test, addition, kind = REUSE_TEST, REUSE_CASE, 'rejection-independent-request'
        changed = reuse_control(model)
    elif storage['files'][TARGET] == CHANGE_BLOB:
        test, addition, kind = SCOPE_TEST, SCOPE_CASE, 'rejected-receipt-caller-scope'
        changed = scope_control(model)
    elif storage['files'][TARGET] == RETRY_BLOB:
        test, addition, kind = CHANGE_TEST, CHANGE_CASE, 'denial-before-rejection-conflict'
        changed = denied_change_control(model)
    elif storage['files'][TARGET] == DENIED_BLOB:
        test, addition, kind = RETRY_TEST, RETRY_CASE, 'denied-retry-preserves-rejection'
        changed = denied_retry_control(model)
    elif storage['files'][TARGET] == CONFLICT_BLOB:
        test, addition, kind = DENIED_TEST, DENIED_CASE, 'denied-commit-unused-request'
        changed = denied_control(model)
    elif storage['files'][TARGET] == REJECTED_BLOB:
        test, addition, kind = CONFLICT_TEST, CONFLICT_CASE, 'conflict-preserves-rejected-receipt'
        changed = conflict_control(model, rejection)
    elif storage['files'][TARGET] == LOOKUP_BLOB:
        test, addition, kind = REJECTED_TEST, REJECTED_CASE, 'rejected-receipt-item-authority'
        changed = rejected_control(model)
    elif storage['files'][TARGET] == STALE_BLOB:
        test, addition, kind = LOOKUP_TEST, LOOKUP_CASE, 'receipt-request-authority'
        changed = lookup_control(model)
    elif storage['files'][TARGET] == QUOTA_BLOB:
        require(rejection == 'stale_revision')
        test, addition, kind = STALE_TEST, STALE_CASE, 'stale-retry-no-write'
        changed = rejection_write(model, rejection)
    elif storage["files"][TARGET] == HEAD_BLOB:
        test, addition, kind = QUOTA_TEST, QUOTA_CASE, 'quota-retry-no-write'
        changed = quota_write(model)
    elif storage["files"][TARGET] == REVOCATION_BLOB:
        test, addition, kind = HEAD_TEST, HEAD_CASE, "retry-preserves-head"
        changed = restore_old_head(model)
    elif storage["files"][TARGET] == EFFECT_BLOB:
        test, addition, kind = REVOCATION_TEST, REVOCATION_CASE, "revoked-exact-retry"
        changed = revoked_retry(model)
    elif extending:
        test, addition, kind = ITEM_TEST, EFFECT_CASE, "conflict-side-effect"
        changed = effect_control(model)
    elif storage["files"][TARGET] == REVISION_BLOB:
        test, addition, kind = ITEM_TEST, ITEM_CASE, "retry-item"
        changed = omit(model, 0)
    else:
        changed = retry_control(model, revision_field)
    expected = storage["tests"][2:]
    strategies = [(kind, lambda src, _: src + addition)]
    if test == REVOCATION_TEST:
        from ozagia.core import sdk_receipt_tests as receipts

        replay_model = dict(receipts.controls(folder))[31]
        initial = addition.split("        try:", 1)[0] + "        self.seed()\n"

        def repair(src, failed):
            require(failed == (REPLAY_DIAGNOSTIC,))
            return src + addition

        strategies = [(kind, lambda src, _: src + initial), ("assert-restored-replay", repair)]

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
                    sorted(row["tests"])
                    == sorted(expected + ([] if data == original or extending else [test]))
                )
                if not overlay or data == original:
                    require(not row["failures"])
                else:
                    require(row["failures"] == 1 and row["failed_tests"] == [test])
            if test == REVOCATION_TEST and data != original:
                require(current() == revision)
                replay = diagnostic_suite.run_suite(
                    mounts, [MODULE], [], folder, overlay=(MODEL, replay_model)
                )
                require(current() == revision)
                return replay_obligations(replay, expected, data == original + initial.encode())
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
        strategies,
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
        passed=sorted(expected if extending else [*expected, test]),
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
        ITEM_BLOB: ("item_check", ITEM_TEST),
        EFFECT_BLOB: ("effect_check", ITEM_TEST),
        REVOCATION_BLOB: ("revocation_check", REVOCATION_TEST),
        HEAD_BLOB: ("head_check", HEAD_TEST),
        QUOTA_BLOB: ('quota_check', QUOTA_TEST),
        STALE_BLOB: ('stale_check', STALE_TEST),
        LOOKUP_BLOB: ('lookup_check', LOOKUP_TEST),
        REJECTED_BLOB: ('rejected_check', REJECTED_TEST),
        CONFLICT_BLOB: ('conflict_check', CONFLICT_TEST),
        DENIED_BLOB: ('denied_check', DENIED_TEST),
        RETRY_BLOB: ('denied_retry_check', RETRY_TEST),
        CHANGE_BLOB: ('denied_change_check', CHANGE_TEST),
        SCOPE_BLOB: ('scope_check', SCOPE_TEST),
        REUSE_BLOB: ('reuse_check', REUSE_TEST),
        COLLECTION_BLOB: ('collection_check', COLLECTION_TEST),
        CURSOR_BLOB: ('cursor_check', CURSOR_TEST),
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


def caller_hits(blob, control):
    expected = [TEST, REUSE_TEST] if blob in (REUSE_BLOB, COLLECTION_BLOB,CURSOR_BLOB) else [TEST]
    require(sorted(control['failed_tests']) == sorted(expected) and control['failures'] == len(expected))
    return sorted(expected)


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
        if storage["files"][TARGET] in (
            EXPANDED,
            MEDIA_BLOB,
            REVISION_BLOB,
            ITEM_BLOB,
            EFFECT_BLOB,
            REVOCATION_BLOB,
            HEAD_BLOB,
            QUOTA_BLOB,
            STALE_BLOB,
            *LOOKUP_BLOBS,
        ):
            caller_tests = caller_hits(storage['files'][TARGET], control)
            require(set(caller_tests) <= set(baseline["tests"]))
            extra = {}
            if storage["files"][TARGET] in (
                MEDIA_BLOB,
                REVISION_BLOB,
                ITEM_BLOB,
                EFFECT_BLOB,
                REVOCATION_BLOB,
                HEAD_BLOB,
                QUOTA_BLOB,
                STALE_BLOB,
                *LOOKUP_BLOBS,
            ):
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
                if storage["files"][TARGET] in (
                    REVISION_BLOB,
                    ITEM_BLOB,
                    EFFECT_BLOB,
                    REVOCATION_BLOB,
                    HEAD_BLOB,
                    QUOTA_BLOB,
                    STALE_BLOB,
                    *LOOKUP_BLOBS,
                ):
                    changed = retry_control(model, True)
                    result = run(True)
                    require(result["failed_tests"] == [REVISION_TEST] and result["failures"] == 1)
                    extra["revision_check"] = dict(followup, detected=[REVISION_TEST])
                    scan = contract_scan(root, revision, current, folder, model, baseline["tests"])
                    extra["contract_scan"] = scan
                    if storage["files"][TARGET] in (
                        ITEM_BLOB,
                        EFFECT_BLOB,
                        REVOCATION_BLOB,
                        HEAD_BLOB,
                        QUOTA_BLOB,
                        STALE_BLOB,
                        *LOOKUP_BLOBS,
                    ):
                        # Removing the stored item also misdirects the receipt authority check.
                        item_hits = [ITEM_TEST]
                        if storage['files'][TARGET] in (REJECTED_BLOB,*CONFLICT_BLOBS):
                            item_hits.append(REJECTED_TEST)
                        require(scan['status'] == 'observed' and sorted(scan['detected']['item']) == sorted(item_hits))
                        extra["item_check"] = dict(followup, detected=[ITEM_TEST])
                        if storage["files"][TARGET] in (EFFECT_BLOB, REVOCATION_BLOB, HEAD_BLOB, QUOTA_BLOB, STALE_BLOB, *LOOKUP_BLOBS):
                            changed = effect_control(model)
                            result = run(True)
                            require(
                                result["failed_tests"] == [ITEM_TEST] and result["failures"] == 1
                            )
                            extra["effect_check"] = dict(followup, detected=[ITEM_TEST])
                            if storage["files"][TARGET] in (REVOCATION_BLOB, HEAD_BLOB, QUOTA_BLOB, STALE_BLOB, *LOOKUP_BLOBS):
                                changed = revoked_retry(model)
                                result = run(True)
                                revoked_hits = [REVOCATION_TEST]
                                if storage['files'][TARGET] in (RETRY_BLOB,CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                                    revoked_hits.append(RETRY_TEST)
                                require(sorted(result['failed_tests']) == sorted(revoked_hits)
                                        and result['failures'] == len(revoked_hits))
                                extra['revocation_check'] = dict(followup, detected=result['failed_tests'])
                                if storage["files"][TARGET] in (HEAD_BLOB, QUOTA_BLOB, STALE_BLOB, *LOOKUP_BLOBS):
                                    changed = restore_old_head(model)
                                    result = run(True)
                                    require(
                                        result["failed_tests"] == [HEAD_TEST]
                                        and result["failures"] == 1
                                    )
                                    extra["head_check"] = dict(followup, detected=[HEAD_TEST])
                                    if storage['files'][TARGET] in (QUOTA_BLOB, STALE_BLOB, *LOOKUP_BLOBS):
                                        def probe(status):
                                            nonlocal changed
                                            changed = rejection_write(model, status)
                                            return run(True)

                                        operation = json.loads(git(root, 'show', revision + ':' + CONTRACT))['operations']['commit']
                                        terminal = rejection_scan(operation, baseline['tests'], probe)
                                        extra['rejection_scan'] = terminal
                                        quota_hits = [QUOTA_TEST]
                                        if storage['files'][TARGET] in CONFLICT_BLOBS:
                                            quota_hits.append(CONFLICT_TEST)
                                        if storage['files'][TARGET] in (RETRY_BLOB,CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                                            quota_hits.append(RETRY_TEST)
                                        require(sorted(terminal['detected']['quota']) == sorted(quota_hits))
                                        extra['quota_check'] = dict(followup, detected=terminal['detected']['quota'])
                                        if terminal['selected']:
                                            extra['stale_check'] = retry_proposal(
                                                root, revision, current, storage, folder, original, model,
                                                rejection=terminal['selected'],
                                            )
                                        else:
                                            require(terminal['detected']['stale_revision'] == [STALE_TEST])
                                            extra['stale_check'] = dict(followup, detected=[STALE_TEST])
                                            lookup = json.loads(git(root, 'show', revision + ':' + CONTRACT))['operations']['lookupReceipt']
                                            require(lookup['pattern'] == 'read' and lookup['effects'] == []
                                                    and 'denied' in lookup['failures'] and 'not_found' in lookup['failures']
                                                    and lookup['guarantees'][0].startswith('Check current authority over the request and its effect.'))
                                            changed = lookup_control(model)
                                            probe_result = run(True)
                                            require(probe_result['tests'] == baseline['tests'])
                                            if storage['files'][TARGET] in LOOKUP_BLOBS:
                                                require(probe_result['failed_tests'] == [LOOKUP_TEST] and probe_result['failures'] == 1)
                                                extra['lookup_check'] = dict(followup, detected=[LOOKUP_TEST])
                                                require('recorded stale_revision or quota rejection' in lookup['guarantees'][0])
                                                changed = rejected_control(model)
                                                rejected = run(True)
                                                require(rejected['tests'] == baseline['tests'])
                                                if storage['files'][TARGET] in (REJECTED_BLOB,*CONFLICT_BLOBS):
                                                    require(rejected['failed_tests'] == [REJECTED_TEST] and rejected['failures'] == 1)
                                                    extra['rejected_check'] = dict(followup, detected=[REJECTED_TEST])
                                                    require('conflict and unavailable do not create or replace receipts' in operation['guarantees'][3])
                                                    def conflict_probe(status):
                                                        nonlocal changed
                                                        changed = conflict_control(model,status)
                                                        return run(True)

                                                    conflicts = rejection_scan(operation,baseline['tests'],conflict_probe)
                                                    extra['conflict_scan'] = conflicts
                                                    if storage['files'][TARGET] in CONFLICT_BLOBS:
                                                        conflict_hits=[CONFLICT_TEST]
                                                        if storage['files'][TARGET] in (CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                                                            conflict_hits.append(CHANGE_TEST)
                                                        require(all(sorted(hits)==sorted(conflict_hits) for hits in conflicts['detected'].values()))
                                                        extra['conflict_check'] = dict(followup,detected=[CONFLICT_TEST])
                                                        require('Denied, invalid_value, too_large, conflict and unavailable do not create or replace receipts' in operation['guarantees'][3])
                                                        changed = denied_control(model)
                                                        denied = run(True)
                                                        require(denied['tests']==baseline['tests'])
                                                        if storage['files'][TARGET] in (DENIED_BLOB, RETRY_BLOB, CHANGE_BLOB, SCOPE_BLOB, REUSE_BLOB, COLLECTION_BLOB,CURSOR_BLOB):
                                                            require(denied['failed_tests']==[DENIED_TEST] and denied['failures']==1)
                                                            extra['denied_check'] = dict(followup,detected=[DENIED_TEST])
                                                            def test_model(fault):
                                                                nonlocal changed
                                                                changed=fault
                                                                return run(True)
                                                            changed = denied_retry_control(model)
                                                            probe = run(True)
                                                            require(probe['tests']==baseline['tests'])
                                                            if storage['files'][TARGET] in (RETRY_BLOB,CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                                                                hits=[RETRY_TEST]
                                                                if storage['files'][TARGET] in (CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                                                                    hits.append(CHANGE_TEST)
                                                                require(sorted(probe['failed_tests'])==sorted(hits) and probe['failures']==len(hits))
                                                                extra['denied_retry_check'] = dict(followup,detected=probe['failed_tests'])
                                                                extra['denied_change_check'] = denied_change_scan(
                                                                    root,revision,current,storage,folder,original,model,baseline,followup,test_model)
                                                            elif not probe['failures']:
                                                                extra['denied_retry_check'] = retry_proposal(root,revision,current,storage,folder,original,model)
                                                        elif not denied['failures']:
                                                            extra['denied_check'] = retry_proposal(root,revision,current,storage,folder,original,model)
                                                    elif conflicts['selected']:
                                                        extra['conflict_check'] = retry_proposal(
                                                            root,revision,current,storage,folder,original,model,
                                                            rejection=conflicts['selected'])
                                                elif not rejected['failures']:
                                                    extra['rejected_check'] = retry_proposal(
                                                        root, revision, current, storage, folder, original, model
                                                    )
                                            elif not probe_result['failures']:
                                                extra['lookup_check'] = retry_proposal(
                                                    root, revision, current, storage, folder, original, model
                                                )
                                    else:
                                        extra['quota_check'] = retry_proposal(
                                            root, revision, current, storage, folder, original, model
                                        )
                                else:
                                    extra["head_check"] = retry_proposal(
                                        root, revision, current, storage, folder, original, model
                                    )
                            else:
                                extra["revocation_check"] = retry_proposal(
                                    root, revision, current, storage, folder, original, model
                                )
                        else:
                            extra["effect_check"] = retry_proposal(
                                root, revision, current, storage, folder, original, model
                            )
                    elif scan.get("selected") == "item":
                        extra["item_check"] = retry_proposal(
                            root, revision, current, storage, folder, original, model
                        )
                else:
                    extra["revision_check"] = retry_proposal(
                        root, revision, current, storage, folder, original, model
                    )
            else:
                followup = retry_proposal(root, revision, current, storage, folder, original, model)
            if storage['files'][TARGET] in (CHANGE_BLOB,SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                require(extra['denied_change_check']['status']=='verified')
                require('Scope receipts by caller and collection.' in operation['guarantees'][1])
                changed=scope_control(model)
                observed=run(True)
                require(observed['tests']==baseline['tests'])
                if storage['files'][TARGET] in (SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                    require(observed['failed_tests']==[SCOPE_TEST] and observed['failures']==1)
                    extra['scope_check']=dict(followup,detected=[SCOPE_TEST])
                else:
                    require(not observed['failures'])
                    extra['scope_check']=retry_proposal(root,revision,current,storage,folder,original,model)
            if storage['files'][TARGET] in (SCOPE_BLOB,REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                require(extra['scope_check']['status']=='verified')
                changed=reuse_control(model)
                observed=run(True)
                require(observed['tests']==baseline['tests'])
                if storage['files'][TARGET] in (REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                    require(observed['failed_tests']==[REUSE_TEST] and observed['failures']==1)
                    extra['reuse_check']=dict(followup,detected=[REUSE_TEST])
                else:
                    require(not observed['failures'])
                    extra['reuse_check']=retry_proposal(root,revision,current,storage,folder,original,model)
            if storage['files'][TARGET] in (REUSE_BLOB,COLLECTION_BLOB,CURSOR_BLOB):
                require(extra['reuse_check']['status']=='verified')
                changed=collection_control(model)
                observed=run(True)
                require(observed['tests']==baseline['tests'])
                if storage['files'][TARGET] in (COLLECTION_BLOB,CURSOR_BLOB):
                    require(observed['failed_tests']==[COLLECTION_TEST] and observed['failures']==1)
                    extra['collection_check']=dict(followup,detected=[COLLECTION_TEST])
                    catalog=revision+':spec/contracts/item-catalog-draft-1.json'
                    require(git(root,'rev-parse',catalog).decode().strip()=='6231de293ed2abd59595e31b76644294861037f0')
                    search=json.loads(git(root,'show',catalog))['operations']['search']
                    require('Bind cursor to the caller, collection, snapshot and filter;' in search['guarantees'][0])
                    changed=cursor_control(model)
                    observed=run(True)
                    require(observed['tests']==baseline['tests'])
                    if storage['files'][TARGET]==CURSOR_BLOB:
                        require(observed['failed_tests']==[CURSOR_TEST] and observed['failures']==1)
                        extra['cursor_check']=dict(followup,detected=[CURSOR_TEST])
                    else:
                        require(not observed['failures'])
                        extra['cursor_check']=retry_proposal(root,revision,current,storage,folder,original,model)
                else:
                    require(not observed['failures'])
                    extra['collection_check']=retry_proposal(root,revision,current,storage,folder,original,model)
            return dict(
                status="verified",
                followup=followup,
                **extra,
                revision=revision,
                detected=caller_tests,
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
