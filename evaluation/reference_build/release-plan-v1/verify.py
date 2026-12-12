"""Black-box release planner acceptance checks, kept outside the workspace."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def task(key, *requires, **fields):
    return {'id': key, 'requires': list(requires), **fields}


class Acceptance(unittest.TestCase):
    def run_cli(self, tasks, *args):
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manifest.json'
            initial = json.dumps({'tasks': tasks})
            manifest.write_text(initial)
            result = subprocess.run([sys.executable, '-B', '-m', 'releaseplan', str(manifest), *args],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(manifest.read_text(), initial)
        return result

    def plan(self, tasks, expected, *args):
        result = self.run_cli(tasks, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), {'batches': expected})

    def rejected(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    def test_target_closure(self):
        tasks = [task('build'), task('sign', 'build', done=True), task('publish', 'sign'), task('unrelated')]
        self.plan(tasks, [['build', 'publish']], '--target', 'publish')
        self.plan([task('a'), task('b', 'a'), task('c', 'b')], [['a'], ['b'], ['c']], '--target', 'c')

    def test_batch_capacity_and_order(self):
        tasks = [task('a'), task('b'), task('z', priority=-1), task('ship', 'z', 'a', 'b', priority=-2)]
        self.plan(tasks, [['z', 'a'], ['b'], ['ship']])
        self.plan(tasks, [['z'], ['a'], ['b'], ['ship']], '--jobs', '1')

    def test_full_graph_validation(self):
        self.rejected(self.run_cli([task('a'), task('b', 'c'), task('c', 'b')], '--target', 'a'))
        self.rejected(self.run_cli([task('a'), task('b', 'absent')], '--target', 'a'))
        self.rejected(self.run_cli([task('a', priority=True)]))
        self.rejected(self.run_cli([task('a'), task('a')]))

    def test_cli_errors(self):
        with TemporaryDirectory() as directory:
            manifest = Path(directory) / 'absent.json'
            self.rejected(subprocess.run([sys.executable, '-B', '-m', 'releaseplan', str(manifest)],
                                         capture_output=True, text=True, timeout=5))
        self.rejected(self.run_cli([task('a')], '--target', 'missing'))
        self.rejected(self.run_cli([task('a')], '--jobs', '0'))

    def test_empty_and_multi_target(self):
        self.plan([task('a', done=True)], [])
        self.plan([task('a'), task('b'), task('c')], [['a', 'c']], '--target', 'c', '--target', 'a')

    def test_developer_suite(self):
        result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
