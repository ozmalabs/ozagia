import unittest

from ballotreport.count import tally


class CountTest(unittest.TestCase):
    def test_initial_majority_stops_without_elimination(self):
        self.assertEqual(tally(['A', 'B'], [['A'], ['A', 'B'], ['B']]), {
            'winner': 'A', 'rounds': [{'counts': {'A': 2, 'B': 1}, 'exhausted': 0, 'eliminated': None}],
        })
