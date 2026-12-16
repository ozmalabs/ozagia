"""Independent checks for the Course Enrollment CLI."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def course(key, seats=1, requires=(), slots=()):
    return dict(id=key, seats=seats, requires=list(requires), slots=list(slots))


def student(key, choices=(), completed=()):
    return dict(id=key, completed=list(completed), choices=list(choices))


def decisions(key, *pairs):
    return dict(id=key, decisions=[dict(course=course_id, status=status) for course_id, status in pairs])


class Acceptance(unittest.TestCase):
    def cli(self, catalog, requests, *command):
        return subprocess.run([sys.executable, '-B', '-m', 'enrollment', str(catalog), str(requests), *command],
                              capture_output=True, text=True, timeout=5)

    def invoke(self, catalog, requests, *command):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = {root / 'catalog.json': json.dumps(catalog), root / 'requests.json': json.dumps(requests)}
            for path, content in inputs.items():
                path.write_text(content, encoding='utf-8')
            result = self.cli(*inputs, *command)
            for path, content in inputs.items():
                self.assertEqual(path.read_text(encoding='utf-8'), content)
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

    def test_rounds_and_student_view(self):
        catalog = [course('A'), course('B'), course('C', 0)]
        requests = [student('z', ['B']), student('b', ['A']), student('a', ['A', 'B']), student('empty')]
        a = decisions('a', ('A', 'enrolled'), ('B', 'full'))
        expected = {'students': [a, decisions('b', ('A', 'full')), decisions('empty'),
                                 decisions('z', ('B', 'enrolled'))], 'remaining': dict(A=0, B=0, C=0)}
        self.accepted(self.invoke(catalog, requests, 'allocate'), expected)
        self.accepted(self.invoke(catalog, list(reversed(requests)), 'student', 'a'), a)

    def test_precedence_and_completion(self):
        catalog = [course('A', 2, slots=['M']), course('B', 0, ['A'], ['M']),
                   course('C', 0, slots=['M']), course('D', 1, ['B'])]
        requests = [student('a', ['A', 'B', 'C']), student('b', ['D'], ['B'])]
        self.accepted(self.invoke(catalog, requests, 'allocate'), {
            'students': [decisions('a', ('A', 'enrolled'), ('B', 'prerequisite'), ('C', 'conflict')),
                         decisions('b', ('D', 'enrolled'))], 'remaining': dict(A=1, B=0, C=0, D=0),
        })

    def test_invalid_catalog(self):
        self.accepted(self.invoke([course('A')], [], 'allocate'), {'students': [], 'remaining': {'A': 1}})
        for catalog in ([course('A'), course('A')], [course('A', True)], [course('A', requires=['B'])],
                        [course('A', requires=['B']), course('B', requires=['A'])],
                        [course('A', slots=['X', 'X'])], [dict(course('A'), extra=True)]):
            with self.subTest(catalog=catalog):
                self.rejected(self.invoke(catalog, [], 'allocate'))

    def test_invalid_requests_before_student_output(self):
        catalog = [course('A'), course('B')]
        valid = student('a', ['A'])
        self.accepted(self.invoke(catalog, [valid], 'student', 'a'), decisions('a', ('A', 'enrolled')))
        for invalid in (valid, student('b', ['unknown']), student('b', ['A', 'A']), student('b', ['A'], ['A']),
                        student('b', completed=['missing']), student('')):
            with self.subTest(invalid=invalid):
                self.rejected(self.invoke(catalog, [valid, invalid], 'student', 'a'))

    def test_empty_and_io(self):
        self.accepted(self.invoke([], [], 'allocate'), {'students': [], 'remaining': {}})
        self.rejected(self.invoke([], [], 'student', 'missing'))
        self.rejected(self.invoke([], [], 'unknown'))
        with TemporaryDirectory() as directory:
            missing = Path(directory) / 'missing.json'
            self.rejected(self.cli(missing, missing, 'allocate'))

    def test_developer_suite(self):
        self.assertTrue(Path('README.md').read_text().strip())
        result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
