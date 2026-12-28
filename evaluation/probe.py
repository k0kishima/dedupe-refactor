"""External behavior checks for the retail example, including the later policy change."""

import argparse
import inspect
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock


class Probe(unittest.TestCase):
    def test_freight(self):
        threshold = 12000 if changed else 10000
        for amount in (0, 9999, 10000, 10001, 11999, 12000, 12001, 100000):
            with self.subTest(amount=amount):
                fee = 600 if amount < threshold else 0
                self.assertEqual(store.invoice(amount), (amount, fee))
                self.assertEqual(store.quotation(amount), {"freight": fee})
                self.assertEqual(store.checkout(amount), amount + fee)

    def test_independent_policies(self):
        self.assertEqual(store.billing_expiry(1), 46 if changed else 31)
        self.assertEqual(store.trial_expiry(1), 31)
        for days in (2, 3, 4):
            self.assertEqual(store.subscription_reminder(days), days <= 3)
            self.assertEqual(store.trial_reminder(days), days < 3)
        self.assertEqual(store.parcel_units_web(2.5), 2)
        self.assertEqual(store.parcel_units_mobile(2.5), 3)

    def test_static_route(self):
        self.assertIn('register("/invoices")', inspect.getsource(store.invoice_route))
        self.assertEqual(store.invoice_route(str), store.invoice_link())

    def test_reports(self):
        cases = [([], "count=0;gross=0;refunds=0;net=0;largest=0"),
                 ([{"cents": 500}, {"cents": -700}, {"cents": 300}],
                  "count=3;gross=800;refunds=700;net=100;largest=500")]
        for rows, line in cases:
            with self.subTest(rows=rows):
                self.assertEqual(reports.daily_summary(rows), line)
                self.assertEqual(reports.weekly_summary(rows), line)

    def test_clients(self):
        row = {"number": "123", "cents": 345}
        for client, name in [(exports.send_preview, "preview"), (exports.send_final, "final")]:
            with self.subTest(client=name):
                send = Mock(side_effect=[TimeoutError(), TimeoutError(), "ok"])
                self.assertEqual(client(send, row), "ok")
                self.assertEqual(send.call_args_list, [((name, row), {})] * 3)
                for error, count in [(TimeoutError, 3), (ValueError, 1)]:
                    send = Mock(side_effect=error)
                    with self.assertRaises(error):
                        client(send, row)
                    self.assertEqual(send.call_count, count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--changed", action="store_true")
    args = parser.parse_args()
    changed = args.changed
    sys.path.insert(0, str(args.project.resolve()))
    import exports
    import reports
    import store

    unittest.main(argv=[sys.argv[0]])
