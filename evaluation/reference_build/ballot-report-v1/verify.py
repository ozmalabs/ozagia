"""Independent black-box acceptance for Ballot Report."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class Acceptance(unittest.TestCase):
    def invoke(self, options, rows, *, missing=None):
        with TemporaryDirectory() as directory:
            choices = Path(directory) / 'options.json'
            ballots = Path(directory) / 'ballots.csv'
            ballot_text = 'voter,rank,option\n' + rows
            options_text = json.dumps(options)
            for path, text in ((choices, options_text), (ballots, ballot_text)):
                if path.name != missing:
                    path.write_text(text, encoding='utf-8')
            result = self.cli(choices, ballots)
            for path, text in ((choices, options_text), (ballots, ballot_text)):
                if path.name == missing:
                    self.assertFalse(path.exists())
                else:
                    self.assertEqual(path.read_text(encoding='utf-8'), text)
        return result

    def cli(self, options, ballots):
        return subprocess.run([sys.executable, '-B', '-m', 'ballotreport', str(options), str(ballots)],
                              capture_output=True, text=True, timeout=5)

    def accepted(self, result, winner, rounds):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), {'winner': winner, 'rounds': [
            dict(counts=counts, exhausted=exhausted, eliminated=eliminated)
            for counts, exhausted, eliminated in rounds
        ]})

    def rejected(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    def test_transfer_and_tie_order(self):
        rows = 'v1,2,B\nv3,1,B\nv1,1,C\nv2,1,A\n'
        self.accepted(self.invoke(['B', 'A', 'C'], rows), 'B', [
            ({'B': 1, 'A': 1, 'C': 1}, 0, 'C'), ({'B': 2, 'A': 1}, 0, None),
        ])

    def test_exhaustion_changes_majority(self):
        rows = 'v1,1,A\nv2,1,A\nv3,1,B\nv4,1,C\n'
        self.accepted(self.invoke(['A', 'B', 'C', 'D'], rows), 'A', [
            ({'A': 2, 'B': 1, 'C': 1, 'D': 0}, 0, 'D'),
            ({'A': 2, 'B': 1, 'C': 1}, 0, 'C'), ({'A': 2, 'B': 1}, 1, None),
        ])

    def test_empty_ballots_and_quoted_fields(self):
        self.accepted(self.invoke(['A', 'B'], ''), None, [({'A': 0, 'B': 0}, 0, None)])
        self.accepted(self.invoke(['A, one', 'B'], '"v,1",1,"A, one"\n'), 'A, one', [
            ({'A, one': 1, 'B': 0}, 0, None),
        ])

    def test_invalid_ballots_and_options(self):
        self.accepted(self.invoke(['A', 'B'], 'v,1,A\n'), 'A', [({'A': 1, 'B': 0}, 0, None)])
        for rows in ('v,2,A\n', 'v,1,A\nv,1,B\n', 'v,1,A\nv,2,A\n', 'v,1,Z\n',
                     'v,+1,A\n', 'v,1,A,extra\n', ',1,A\n'):
            with self.subTest(rows=rows):
                self.rejected(self.invoke(['A', 'B'], rows))
        for options in (['A', 'A'], ['A', ''], ['A'], ['A', 1]):
            with self.subTest(options=options):
                self.rejected(self.invoke(options, ''))

    def test_unreadable_input(self):
        options, rows = ['A', 'B'], 'v,1,A\n'
        self.accepted(self.invoke(options, rows), 'A', [({'A': 1, 'B': 0}, 0, None)])
        for missing in ('options.json', 'ballots.csv'):
            with self.subTest(missing=missing):
                self.rejected(self.invoke(options, rows, missing=missing))

    def test_developer_suite(self):
        self.assertTrue(Path('README.md').read_text().strip())
        result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
