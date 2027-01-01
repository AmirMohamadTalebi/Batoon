"""Developer-owned local quote arithmetic; no invoice creation or wallet I/O."""
from dataclasses import FrozenInstanceError
import unittest

import batoon as bt
from test_offline_network import block_external_network


class InvoicePricePlanTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_exact_rial_arithmetic_fresh_native_price_records_and_detachment(self):
        items = [("دفتر", 2, 15000), ("ارسال", 1, 5000)]
        plan = bt.InvoicePricePlan(items)
        self.assertEqual(plan.total_rials, 35000)
        self.assertEqual(plan.line_count, 2)
        self.assertEqual(plan.items, tuple(items))
        lines = plan.prices()
        self.assertEqual(lines, (bt.LabeledPrice("دفتر", 30000), bt.LabeledPrice("ارسال", 5000)))
        self.assertIsNot(plan.prices(), lines)
        self.assertIsNot(plan.prices()[0], lines[0])
        items[:] = [("different", 1, 0)]
        self.assertEqual(plan.items, (("دفتر", 2, 15000), ("ارسال", 1, 5000)))
        self.assertEqual(plan.total_rials, 35000)
        self.assertEqual(repr(plan), "InvoicePricePlan(lines=2)")
        with self.assertRaises(FrozenInstanceError):
            plan.total_rials = 0

    def test_local_zero_and_exact_maximum(self):
        maximum = 2**63 - 1
        zero = bt.InvoicePricePlan((("synthetic sample", 3, 0),))
        self.assertEqual(zero.total_rials, 0)
        self.assertEqual(zero.prices(), (bt.LabeledPrice("synthetic sample", 0),))
        max_plan = bt.InvoicePricePlan((("one", 1, maximum - 2), ("two", 2, 1)))
        self.assertEqual(max_plan.total_rials, maximum)
        self.assertEqual([line.amount for line in max_plan.prices()], [maximum - 2, 2])
        repeated = bt.InvoicePricePlan([("same", 1, 1)] * 64)
        self.assertEqual((repeated.line_count, repeated.total_rials), (64, 64))

    def test_bounds_invalid_later_line_and_existing_native_behavior(self):
        valid = ("first", 2, 20)
        for invalid in (
            ("", 1, 1), (" ", 1, 1), ("\ud800", 1, 1), ("x" * 129, 1, 1),
            ("too few", 0, 1), ("too many", 1_000_001, 1), ("negative", 1, -1),
            ("too large", 1, 2**63), ("line overflow", 2, 2**62),
        ):
            with self.assertRaises(ValueError):
                bt.InvoicePricePlan([valid, invalid])
        with self.assertRaises(ValueError):
            bt.InvoicePricePlan([("first", 1, 2**63 - 1), ("total overflow", 1, 1)])
        for invalid in ([], [valid] * 65):
            with self.assertRaises(ValueError):
                bt.InvoicePricePlan(invalid)
        for invalid in (("x", True, 1), ("x", 1, True), ("x", 1, 1.0), ("x", 1), [1, 2, 3]):
            with self.assertRaises(TypeError):
                bt.InvoicePricePlan([valid, invalid])
        with self.assertRaises(TypeError):
            bt.InvoicePricePlan({"first": (2, 20)})
        # Local plan restrictions do not change existing native LabeledPrice.
        self.assertEqual(bt.LabeledPrice("existing", -1).amount, -1)
        self.assertEqual(bt.InvoicePricePlan([valid]).total_rials, 40)
