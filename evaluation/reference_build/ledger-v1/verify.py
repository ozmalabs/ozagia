"""Black-box acceptance checks, kept outside the agent checkout."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def transfer(key, source, target, amount):
    return {'id': key, 'source': source, 'target': target, 'amount': amount}


class Acceptance(unittest.TestCase):
    def invoke(self, opening, transfers):
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manifest.json'
            text = json.dumps({'opening': opening, 'transfers': transfers})
            manifest.write_text(text)
            result = subprocess.run([sys.executable, '-m', 'ledger', str(manifest)],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(manifest.read_text(), text)
        return result

    def success(self, result, balances, applied):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'balances': balances, 'applied': applied})
        self.assertEqual(result.stderr, '')

    def rejected(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    def test_full_balance(self):
        self.success(self.invoke({'a': 9, 'b': 0}, [transfer('all', 'a', 'b', 9)]),
                     {'a': 0, 'b': 9}, ['all'])

    def test_retry_is_idempotent(self):
        row = transfer('retry', 'a', 'b', 3)
        self.success(self.invoke({'a': 9, 'b': 0}, [row, dict(row)]), {'a': 6, 'b': 3}, ['retry'])
        self.rejected(self.invoke({'a': 9, 'b': 0}, [row, dict(row, amount=2)]))

    def test_unreadable_manifest(self):
        with TemporaryDirectory() as directory:
            self.rejected(subprocess.run([sys.executable, '-m', 'ledger', str(Path(directory) / 'missing')],
                                         capture_output=True, text=True, timeout=5))

    def test_ordered_transfers(self):
        rows = [transfer('z', 'a', 'b', 4), transfer('a', 'b', 'c', 3)]
        self.success(self.invoke({'a': 5, 'b': 0, 'c': 0}, rows), {'a': 1, 'b': 1, 'c': 3}, ['z', 'a'])

    def test_invalid_transfer(self):
        for row in (transfer('x', 'a', 'b', True), transfer('x', 'a', 'a', 1),
                    transfer('x', 'a', 'c', 1), transfer('x', 'a', 'b', 6)):
            with self.subTest(row=row):
                self.rejected(self.invoke({'a': 5, 'b': 0}, [row]))

    def test_developer_suite(self):
        self.assertTrue(Path('README.md').read_text().strip())
        result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
