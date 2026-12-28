import unittest

import reports


class ReportTests(unittest.TestCase):
    def test_daily(self):
        rows = [
            {"number": "A-1", "cents": 1200},
            {"number": "A-2", "cents": -200},
            {"number": "A-3", "cents": 4500},
        ]
        self.assertEqual(reports.daily_summary(rows),
                         "count=3;gross=5700;refunds=200;net=5500;largest=4500")

    def test_weekly(self):
        rows = [
            {"number": "A-1", "cents": 1200},
            {"number": "A-2", "cents": -200},
            {"number": "A-3", "cents": 4500},
        ]
        self.assertEqual(reports.weekly_summary(rows),
                         "count=3;gross=5700;refunds=200;net=5500;largest=4500")
