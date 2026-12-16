"""Independent CLI acceptance for Window Report."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


def booking(key, start, end, seats=1, room='blue'):
    return {'id': key, 'room': room, 'start': start, 'end': end, 'seats': seats}


class Acceptance(unittest.TestCase):
    def invoke(self, rooms, bookings):
        with TemporaryDirectory() as directory:
            capacity = Path(directory) / 'capacity.json'
            source = Path(directory) / 'bookings.jsonl'
            capacity_text = json.dumps(rooms)
            source_text = '\n\n'.join(map(json.dumps, bookings))
            capacity.write_text(capacity_text)
            source.write_text(source_text)
            result = subprocess.run([sys.executable, '-m', 'windowreport', str(capacity), str(source)],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(capacity.read_text(), capacity_text)
            self.assertEqual(source.read_text(), source_text)
        return result

    def accepted(self, result, expected):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertEqual(json.loads(result.stdout), {'rooms': expected})

    def rejected(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.strip())
        self.assertNotIn('Traceback', result.stderr)

    def test_half_open_and_room_order(self):
        rows = [booking('late', 30, 40, 2), booking('early', 10, 30, 2)]
        self.accepted(self.invoke({'green': 3, 'blue': 2}, rows), [
            {'room': 'blue', 'peak': 2, 'overloaded': []}, {'room': 'green', 'peak': 0, 'overloaded': []},
        ])

    def test_merge_adjacent_overload(self):
        rows = [booking('base', 10, 30, 2), booking('first', 10, 20, 1), booking('second', 20, 30, 2),
                booking('later', 50, 60, 3)]
        self.accepted(self.invoke({'blue': 2}, rows), [{'room': 'blue', 'peak': 4, 'overloaded': [[10, 30], [50, 60]]}])

    def test_booking_validation(self):
        row = booking('one', 0, 1440)
        for invalid in (dict(row, seats=True), dict(row, end=0), dict(row, start=-1), dict(row, room='absent')):
            with self.subTest(row=invalid):
                self.rejected(self.invoke({'blue': 2}, [invalid]))
        self.rejected(self.invoke({'blue': 2, 'green': 2}, [row, dict(row, room='green')]))

    def test_capacity_and_io(self):
        self.rejected(self.invoke({'blue': True}, []))
        with TemporaryDirectory() as directory:
            missing = str(Path(directory) / 'absent')
            self.rejected(subprocess.run([sys.executable, '-m', 'windowreport', missing, missing],
                                         capture_output=True, text=True, timeout=5))

    def test_developer_suite(self):
        self.assertTrue(Path('README.md').read_text().strip())
        result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
