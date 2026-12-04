import unittest

from src.timeout import timeout_seconds


class TimeoutTests(unittest.TestCase):
    def test_missing_timeout_uses_default(self):
        self.assertEqual(timeout_seconds({}), 30)

    def test_explicit_positive_timeout_is_retained(self):
        self.assertEqual(timeout_seconds({"timeout": 45}), 45)


if __name__ == "__main__":
    unittest.main()
