import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ozagia.core.intent_assignment import Authority, LocalAssignmentOwner
from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment


class LedgerMigration(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'synthetic.db'
        self.calls = []

    def owner(self):
        def driver(*args):
            self.calls.append(args)
            return {'read_only': True}
        return LocalAssignmentOwner(self.path, driver, clock=lambda: 10)

    def assign(self, owner, cost=1, capped=True):
        rules = [IntentRule('budget_cap', 1, 'mandatory', Provenance('explicit', 'test'))]
        catalog = CatalogSnapshot('cat', (Deployment('local', True, True, ('answer',), max_cost=cost),))
        return owner.assign(authority=Authority('p', 'next', 'v', True, True, True),
                            task='question', policy=resolve_policy(rules if capped else []),
                            catalog=catalog, capability='answer', max_cost=1, ttl=60, enabled=True)

    def sql(self, *statements):
        with closing(sqlite3.connect(self.path)) as db, db:
            for statement in statements:
                if isinstance(statement, tuple):
                    db.execute(*statement)
                else:
                    db.execute(statement)

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            return list(db.iterdump()), db.execute('PRAGMA schema_version').fetchone()

    def seed(self, affinity='REAL'):
        self.owner()
        self.sql('DROP TABLE budget_reservations',
                 f'CREATE TABLE budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, '
                 f'policy_revision TEXT NOT NULL, amount {affinity} NOT NULL, state TEXT NOT NULL)',
                 "INSERT INTO assignments VALUES ('a','old','unknown',1,61,NULL),('b','second','reserved',2,62,NULL)",
                 "INSERT INTO budget_reservations VALUES ('a','p','v',0.25,'unknown'),('b','p','v',0.5,'reserved')")

    def test_residue(self):
        self.seed()
        self.sql('ALTER TABLE budget_reservations RENAME TO budget_reservations_legacy')
        for stage in ('missing', 'empty', 'partial', 'case'):
            if stage == 'empty':
                self.sql('CREATE TABLE budget_reservations (id TEXT PRIMARY KEY, principal TEXT NOT NULL, '
                         'policy_revision TEXT NOT NULL, amount TEXT NOT NULL, state TEXT NOT NULL)')
            if stage == 'partial':
                self.sql("INSERT INTO budget_reservations SELECT * FROM budget_reservations_legacy WHERE id='a'")
            if stage == 'case':
                self.sql('ALTER TABLE budget_reservations_legacy RENAME TO old',
                         'ALTER TABLE old RENAME TO Budget_Reservations_Legacy')
            with self.subTest(stage=stage):
                before = self.snapshot()
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError, 'manual reconciliation'):
                        self.owner()
                    self.assertEqual(self.snapshot(), before)

    def test_rollback_retry_reopen(self):
        self.seed()
        for invalid in (-1, float('inf'), -float('inf'), 'NaN', 'oops', b'1'):
            with self.subTest(value=invalid):
                self.sql(("UPDATE budget_reservations SET amount=? WHERE id='b'", (invalid,)))
                before = self.snapshot()
                with self.assertRaises(sqlite3.OperationalError):
                    self.owner()
                self.assertEqual(self.snapshot(), before)
        self.sql("UPDATE budget_reservations SET amount=1.0000000000000002 WHERE id='b'")
        rows = self.owner().recover()
        self.assertEqual([r['budget_amount'] for r in rows], ['0.25', '1.0000000000000002'])
        before = self.snapshot()
        for _ in range(3):
            self.assertEqual(self.owner().recover(), rows)
            self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.calls)

    def test_unpaired(self):
        self.seed()
        owner = self.owner()
        self.sql("DELETE FROM budget_reservations WHERE id='a'")
        before = self.snapshot()
        row, other = owner.recover()
        self.assertEqual((row['id'], row['budget_state'], row['budget_amount']), ('a', 'unpaired', None))
        self.assertEqual(other['budget_amount'], '0.5')
        self.assertEqual(owner.reconcile('a', owner_lookup=self.calls.append).status, 'blocked')
        for capped in (True, False):
            self.assertEqual(self.assign(owner, 0.25, capped).status, 'blocked')
        self.assertFalse(self.calls)
        self.assertEqual(self.snapshot(), before)

    def test_budget_only(self):
        self.seed()
        owner = self.owner()
        self.sql("DELETE FROM assignments WHERE id='a'")
        self.assertEqual(self.assign(owner, 0.25).status, 'blocked')
        self.assertFalse(self.calls)

    def test_invalid_text(self):
        self.seed('TEXT')
        owner = self.owner()
        for invalid in ('-2', 'NaN', 'Infinity', '-Infinity', 'bad', b'1', '1e9999999', '0_0'):
            with self.subTest(value=invalid):
                self.sql("DELETE FROM assignments WHERE task='next'",
                         "DELETE FROM budget_reservations WHERE id NOT IN ('a','b')")
                self.sql(("UPDATE budget_reservations SET amount=? WHERE id='a'", (invalid,)))
                before = self.snapshot()
                self.assertEqual(self.assign(owner, 0.5).status, 'blocked')
                self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.calls)

    def test_invalid_reservation_cannot_settle(self):
        self.seed('TEXT')
        self.sql("UPDATE budget_reservations SET amount='Infinity' WHERE id='a'")
        receipt = dict(read_only=True, assignment_id='a', task_id='old', principal='p',
                       policy_revision='v', actual_spend='1')
        before = self.snapshot()
        self.assertEqual(self.owner().reconcile('a', owner_lookup=lambda _: receipt).status, 'unknown')
        self.assertEqual(self.snapshot(), before)

    def test_changed_after_open(self):
        self.seed('TEXT')
        owner = self.owner()
        self.sql("UPDATE budget_reservations SET state='invalid' WHERE id='a'")
        self.assertEqual(self.assign(owner, 0.25).status, 'blocked')
        self.sql("UPDATE budget_reservations SET state='reserved' WHERE id='a'",
                 'CREATE TABLE budget_reservations_legacy AS SELECT * FROM budget_reservations')
        self.assertEqual(self.assign(owner, 0.25).status, 'blocked')
        self.assertFalse(self.calls)

    def test_tiny_positive_hold(self):
        self.seed('TEXT')
        self.sql("UPDATE budget_reservations SET amount='1e-40' WHERE id='a'")
        self.assertEqual(self.assign(self.owner(), 0.5).status, 'blocked')
        self.assertFalse(self.calls)

    def test_valid_pair_and_reconcile(self):
        self.seed()
        owner = self.owner()
        receipt = dict(read_only=True, assignment_id='a', task_id='old', principal='p',
                       policy_revision='v', actual_spend='0.20')
        self.assertEqual(owner.reconcile('a', owner_lookup=lambda _: receipt).status, 'completed')
        self.assertEqual(self.owner().recover()[0]['budget_amount'], '0.20')
        self.assertEqual(self.assign(owner, 0.3).status, 'completed')
        self.assertEqual(self.assign(owner, 0.01).status, 'blocked')
        self.assertEqual(self.calls, [('local', 'next')])
