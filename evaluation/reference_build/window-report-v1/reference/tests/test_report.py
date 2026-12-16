import unittest

from windowreport.report import build_report


class ReportTest(unittest.TestCase):
    def test_unused_room(self):
        self.assertEqual(build_report({'blue': 2}, []),
                         {'rooms': [{'room': 'blue', 'peak': 0, 'overloaded': []}]})
