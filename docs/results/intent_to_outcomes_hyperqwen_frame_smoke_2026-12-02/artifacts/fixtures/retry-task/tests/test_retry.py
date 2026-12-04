import unittest
from src.retry import max_retries


class RetryTests(unittest.TestCase):
    def test_missing_value_uses_default(self):
        self.assertEqual(max_retries({}), 5)

    def test_positive_explicit_value_is_retained(self):
        self.assertEqual(max_retries({"max_retries": 7}), 7)


if __name__ == "__main__":
    unittest.main()
