import unittest

from ledger.reconcile import reconcile


class ReconcileTest(unittest.TestCase):
    def test_empty_transfer_list_preserves_opening_balances(self):
        self.assertEqual(reconcile({'opening': {'bank': 5}, 'transfers': []}),
                         {'balances': {'bank': 5}, 'applied': []})
