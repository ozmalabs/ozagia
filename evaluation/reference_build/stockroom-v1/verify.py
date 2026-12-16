"""Independent Stockroom checks through the public CLI."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def receipt(sku, qty):
    return dict(op='receive', sku=sku, qty=qty)


def hold(key, sku, qty):
    return dict(op='hold', id=key, sku=sku, qty=qty)


class Acceptance(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.database = self.root / 'stock.db'

    def cli(self, *args, database=None):
        return subprocess.run([sys.executable, '-B', '-m', 'stockroom', str(database or self.database), *args],
                              capture_output=True, text=True, timeout=8)

    def apply(self, commands, filename='batch.json'):
        path = self.root / filename
        text = json.dumps(commands)
        path.write_text(text, encoding='utf-8')
        result = self.cli('apply', str(path))
        self.assertEqual(path.read_text(encoding='utf-8'), text)
        return result

    def accepted(self, result, expected):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), expected)

    def rejected(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    def test_lifecycle_and_order(self):
        commands = [receipt('Z', 10), receipt('A', 2), hold('z', 'Z', 3), hold('a', 'A', 2), hold('m', 'Z', 2)]
        self.accepted(self.apply(commands), {'applied': 5})
        self.accepted(self.cli('status'), {
            'items': [dict(sku='A', on_hand=2, available=0), dict(sku='Z', on_hand=10, available=5)],
            'holds': [dict(id='a', sku='A', qty=2), dict(id='m', sku='Z', qty=2), dict(id='z', sku='Z', qty=3)],
        })
        self.accepted(self.apply([dict(op='release', id='z'), dict(op='ship', id='a')]), {'applied': 2})
        self.accepted(self.cli('status'), {
            'items': [dict(sku='A', on_hand=0, available=0), dict(sku='Z', on_hand=10, available=8)],
            'holds': [dict(id='m', sku='Z', qty=2)],
        })
        self.rejected(self.apply([hold('z', 'Z', 1)]))
        self.rejected(self.apply([hold('a', 'Z', 1)]))
        self.rejected(self.apply([dict(op='ship', id='a')]))

    def test_atomic_rollback_and_history(self):
        initial = receipt('A', 8)
        reservation = hold('one', 'A', 5)
        self.accepted(self.apply([initial, reservation]), {'applied': 2})
        self.rejected(self.apply([dict(op='ship', id='one'), receipt('B', 4), hold('too-many', 'A', 4)]))
        self.accepted(self.cli('status'), {
            'items': [dict(sku='A', on_hand=8, available=3)],
            'holds': [dict(id='one', sku='A', qty=5)],
        })
        self.accepted(self.cli('history'), {'events': [dict(initial, seq=1), dict(reservation, seq=2)]})
        release = dict(op='release', id='one')
        self.accepted(self.apply([release]), {'applied': 1})
        self.accepted(self.cli('history'), {'events': [dict(initial, seq=1), dict(reservation, seq=2), dict(release, seq=3)]})

    def test_concurrent_holds_do_not_oversell(self):
        self.accepted(self.apply([receipt('A', 5)]), {'applied': 1})
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.apply, [hold(key, 'A', 4)], f'{key}.json') for key in ('a', 'b')]
            results = [future.result() for future in futures]
        self.assertEqual(sorted(result.returncode for result in results), [0, 2])
        winner = ('a', 'b')[next(index for index, result in enumerate(results) if result.returncode == 0)]
        self.accepted(self.cli('history'), {'events': [dict(receipt('A', 5), seq=1), dict(hold(winner, 'A', 4), seq=2)]})
        self.accepted(self.cli('status'), {
            'items': [dict(sku='A', on_hand=5, available=1)], 'holds': [dict(id=winner, sku='A', qty=4)],
        })

    def test_invalid_events_and_ceiling(self):
        self.accepted(self.apply([receipt('A', 1_000_000_000)]), {'applied': 1})
        for batch in ([receipt('A', 1)], [receipt('B', True)], [hold('r', 'missing', 1)],
                      [dict(receipt('B', 1), extra=0)], [dict(op=[])], {'op': 'receive'}):
            with self.subTest(batch=batch):
                self.rejected(self.apply(batch))
        self.accepted(self.cli('history'), {'events': [dict(receipt('A', 1_000_000_000), seq=1)]})

    def test_empty_and_io_errors(self):
        self.accepted(self.cli('status'), {'items': [], 'holds': []})
        self.accepted(self.apply([]), {'applied': 0})
        self.accepted(self.cli('history'), {'events': []})
        self.rejected(self.cli('apply', str(self.root / 'missing.json')))
        self.rejected(self.cli('status', database=self.root))
        self.rejected(self.cli('unknown'))

    def test_developer_suite(self):
        self.assertTrue(Path('README.md').read_text().strip())
        result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
