import unittest

from releaseplan.planner import make_plan


class TestPlanner(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(make_plan({'tasks': []}, [], 1), [])

    def test_unknown_target(self):
        with self.assertRaisesRegex(ValueError, 'unknown target'):
            make_plan({'tasks': []}, ['missing'], 1)
