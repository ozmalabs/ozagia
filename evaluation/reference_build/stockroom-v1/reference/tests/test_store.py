from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stockroom.store import execute


class StoreTest(unittest.TestCase):
    def test_empty_batch_creates_no_events(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / 'warehouse.db'
            self.assertEqual(execute(database, 'apply', []), {'applied': 0})
            self.assertEqual(execute(database, 'history'), {'events': []})
