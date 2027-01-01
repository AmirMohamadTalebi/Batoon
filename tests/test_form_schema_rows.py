"""All-row completeness reports on ordinary synthetic developer records."""
import copy
from dataclasses import FrozenInstanceError
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


class FormSchemaRowsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def schema(self):
        return bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=1, maximum=10),
            "date": bt.FormField.iso_date(),
        })

    def test_practical_all_errors_and_successful_canonical_batch(self):
        schema = self.schema()
        rows = [{"quantity": "۲", "date": "2027-01-01"},
                {"quantity": "1"}, {"date": "2027-01-02", "quantity": "0"}]
        report = schema.validate_rows(rows)
        self.assertIsInstance(report, bt.FormRowsResult)
        self.assertFalse(report.ok)
        self.assertEqual(report.row_count, 3)
        self.assertEqual(report.invalid_rows, (2, 3))
        self.assertEqual(tuple((item.row_index, item.issue.key, item.issue.kind, item.issue.reason)
                               for item in report.issues),
                         ((2, "date", "missing", None), (3, "quantity", "invalid", "out_of_range")))
        with self.assertRaises(ValueError):
            _ = report.values
        self.assertIsNone(report._values)
        rows[1]["date"] = "2027-01-03"
        rows[2]["quantity"] = "3"
        self.assertEqual(report.invalid_rows, (2, 3))

        complete = schema.validate_rows(rows)
        self.assertTrue(complete.ok)
        self.assertEqual(complete.row_count, 3)
        self.assertEqual(complete.invalid_rows, ())
        self.assertEqual(complete.issues, ())
        self.assertEqual(complete.values, (
            {"quantity": 2, "date": "2027-01-01"},
            {"quantity": 1, "date": "2027-01-03"},
            {"quantity": 3, "date": "2027-01-02"},
        ))
        self.assertTrue(all(tuple(value) == ("quantity", "date") for value in complete.values))
        detached = complete.values
        detached[0]["quantity"] = 99
        rows.clear()
        self.assertEqual(complete.values[0]["quantity"], 2)
        self.assertEqual(len(complete.values), 3)

    def test_full_per_row_parity_and_order(self):
        schema = self.schema()
        examples = (
            {"date": "2027-01-01", "quantity": "2"},
            {"unknown B": "x", "quantity": None, "unknown A": "y"},
            {"quantity": "0", "date": "2027-02-30"},
            {},
            {"date": "2027-02-28", "quantity": "۳"},
        )
        for rows in product(examples, repeat=3):
            reference = tuple(schema.validate(row) for row in rows)
            found = schema.validate_rows(rows)
            self.assertEqual(found.row_count, len(rows))
            self.assertEqual(found.invalid_rows, tuple(i for i, result in enumerate(reference, 1) if not result.ok))
            self.assertEqual(found.issues, tuple(bt.FormRowIssue(i, issue)
                                               for i, result in enumerate(reference, 1) for issue in result.issues))
            if all(result.ok for result in reference):
                self.assertTrue(found.ok)
                self.assertEqual(found.values, tuple(result.values for result in reference))
            else:
                self.assertFalse(found.ok)
                self.assertIsNone(found._values)
                with self.assertRaises(ValueError):
                    _ = found.values

    def test_bounds_and_structural_errors_match_native_rules(self):
        schema = self.schema()
        row = {"quantity": "1", "date": "2027-01-01"}
        self.assertTrue(schema.validate_rows([row] * 32).ok)
        for rows in ([], [row] * 33):
            with self.assertRaises(ValueError):
                schema.validate_rows(rows)
        for rows in (row, [row, []], [row, None]):
            with self.assertRaises(TypeError):
                schema.validate_rows(rows)
        for malformed in ({1: "x"}, {f"field{i}": "x" for i in range(65)}):
            with self.assertRaises((TypeError, ValueError)) as native:
                schema.validate(malformed)
            with self.assertRaises(type(native.exception)) as batch:
                schema.validate_rows((row, malformed))
            self.assertEqual(str(batch.exception), str(native.exception))

        large_schema = bt.FormSchema({f"k{i}": bt.FormField.text(max_length=4096)
                                     for i in range(32)})
        large_row = {f"k{i}": "😀" * 1024 for i in range(32)}
        with self.assertRaises(ValueError) as native:
            large_schema.validate(large_row)
        with self.assertRaises(ValueError) as batch:
            large_schema.validate_rows(({}, large_row))
        self.assertEqual(str(batch.exception), str(native.exception))

    def test_immutable_report_repr_and_single_row_unchanged(self):
        schema = bt.FormSchema({"synthetic name": bt.FormField.text(max_length=4)})
        report = schema.validate_rows([{"synthetic name": "data"}, {"synthetic name": "synthetic long"}])
        self.assertNotIn("synthetic", repr(report))
        self.assertNotIn("synthetic", repr(report.issues[0]))
        self.assertIs(copy.copy(report), report)
        self.assertIs(copy.deepcopy(report), report)
        with self.assertRaises(FrozenInstanceError):
            report.row_count = 99
        with self.assertRaises(FrozenInstanceError):
            report.issues[0].row_index = 7
        with self.assertRaises(TypeError):
            report.__init__()
        self.assertTrue(schema.validate({"synthetic name": "data"}).ok)
        self.assertFalse(schema.validate({}).ok)
        self.assertTrue(schema.validate_partial({}).ok)
        self.assertTrue(schema.validate_with_defaults({}, defaults={"synthetic name": "data"}).ok)


if __name__ == "__main__":
    unittest.main()
