from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workboard.store import Rejected, execute


class StoreTest(unittest.TestCase):
    def test_rejected_import_does_not_replace_project(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'board.sqlite'
            project = {'id': 'ops', 'name': 'Operations'}
            execute(db, 'project-add', project)
            with self.assertRaises(Rejected):
                execute(db, 'import', {'version': 8, 'projects': [], 'items': []})
            self.assertEqual(execute(db, 'export', {})['projects'], [project])
