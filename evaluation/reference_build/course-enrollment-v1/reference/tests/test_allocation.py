import unittest

from enrollment.allocation import allocate


class AllocationTest(unittest.TestCase):
    def test_empty_inputs(self):
        self.assertEqual(allocate([], []), {'students': [], 'remaining': {}})
