import inspect
import unittest

import store


class StoreTests(unittest.TestCase):
    def test_shipping(self):
        self.assertEqual(store.checkout(9999), 10599)
        self.assertEqual(store.quotation(10000), {"freight": 0})
        self.assertEqual(store.invoice(11000), (11000, 0))

    def test_route_discovery(self):
        self.assertIn('register("/invoices")', inspect.getsource(store.invoice_route))
