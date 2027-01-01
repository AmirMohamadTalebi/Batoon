"""Explicit one-shot optional fields for synthetic whole-row validation."""
import itertools
import unittest
from unittest.mock import patch
import batoon as bt


class FormRowsOptionalTests(unittest.TestCase):
    def setUp(self):
        self.schema = bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=1, maximum=5),
            "date": bt.FormField.iso_date(),
            "note": bt.FormField.text(max_length=10),
        })

    def test_practical_rows_and_detachment(self):
        first = {"date": "2027-01-01", "quantity": "۲"}
        second = {"note": "درس", "quantity": "3", "date": "2027-01-02"}
        before = self.schema.to_dict()
        batch = self.schema.validate_rows([first, second], optional=("note",))
        self.assertTrue(batch.ok)
        self.assertEqual(batch.row_count, 2)
        self.assertEqual(batch.invalid_rows, ())
        self.assertEqual(batch.issues, ())
        self.assertEqual(batch.values, (
            {"quantity": 2, "date": "2027-01-01"},
            {"quantity": 3, "date": "2027-01-02", "note": "درس"},
        ))
        self.assertEqual(list(batch.values[0]), ["quantity", "date"])
        first["quantity"] = "5"
        batch.values[1]["note"] = "changed"
        self.assertEqual(batch.values[0]["quantity"], 2)
        self.assertEqual(batch.values[1]["note"], "درس")
        self.assertEqual(self.schema.to_dict(), before)

    def test_all_or_nothing_mixed_indexed_errors(self):
        rows = [
            {"quantity": "1", "date": "2027-01-01"},
            {"date": "2027-02-30", "note": None, "other": "synthetic"},
            {"quantity": "3", "date": "2027-01-01", "note": "good"},
            {"quantity": "0", "date": "2027-01-01", "note": "too long note"},
        ]
        report = self.schema.validate_rows(rows, optional=("note",))
        self.assertFalse(report.ok)
        self.assertEqual(report.invalid_rows, (2, 4))
        self.assertEqual(report.row_count, 4)
        expected = [
            (i, issue)
            for i, row in enumerate(rows, 1)
            for issue in self.schema.validate_with_optional(row, optional=("note",)).issues
        ]
        self.assertEqual([(i.row_index, i.issue) for i in report.issues], expected)
        self.assertEqual([(x.row_index, x.issue.key, x.issue.kind, x.issue.reason)
                          for x in report.issues], [
            (2, "quantity", "missing", None), (2, "date", "invalid", "invalid_date"),
            (2, "note", "invalid", "missing"), (2, "other", "unknown", None),
            (4, "quantity", "invalid", "out_of_range"), (4, "note", "invalid", "too_long"),
        ])
        self.assertIsNone(report._values)
        with self.assertRaises(ValueError):
            _ = report.values

    def test_single_row_parity_full_mixed_all_optional_and_snapshot(self):
        absent = object()
        keys = ("quantity", "date", "note")
        choices = [(absent, "2", "0", None), (absent, "2027-01-01", "bad", None),
                   (absent, "ok", "too long note", None)]
        for combo in itertools.product(*choices):
            for unknown in (False, True):
                row = {key: value for key, value in zip(keys, combo) if value is not absent}
                if unknown:
                    row["other"] = "synthetic"
                original = self.schema.validate_rows([row])
                explicit = self.schema.validate_rows([row], optional=())
                self.assertEqual(original, explicit)
                self.assertEqual(repr(original), repr(explicit))
                for optional in ((), ("note",), ("quantity", "date"), keys):
                    single = self.schema.validate_with_optional(row, optional=optional)
                    batch = self.schema.validate_rows([row], optional=optional)
                    self.assertEqual(batch.ok, single.ok)
                    self.assertEqual(batch.invalid_rows, () if single.ok else (1,))
                    self.assertEqual(tuple(x.issue for x in batch.issues), single.issues)
                    if single.ok:
                        self.assertEqual(batch.values, (single.values,))
                    else:
                        self.assertIsNone(batch._values)
        restored = bt.FormSchema.from_dict(self.schema.to_dict())
        rows = [{"quantity": "2"}, {}]
        report = restored.validate_rows(rows, optional=keys)
        self.assertTrue(report.ok)
        self.assertEqual(report.values, ({"quantity": 2}, {}))
        self.assertFalse(restored.validate_rows(rows).ok)
        self.assertTrue(restored.validate_partial({}).ok)
        self.assertFalse(restored.validate({}).ok)

    def test_configuration_checked_once_and_before_input(self):
        original = bt.FormSchema._optional_validation_mode
        calls = []
        def record(schema, optional):
            calls.append(optional)
            return original(schema, optional)
        with patch.object(bt.FormSchema, "_optional_validation_mode", new=record):
            batch = self.schema.validate_rows(
                [{"quantity": "1", "date": "2027-01-01"}] * 32, optional=("note",))
        self.assertTrue(batch.ok)
        self.assertEqual(calls, [("note",)])
        cases = [(None, TypeError), (["note"], TypeError), (("unknown",), ValueError),
                 (("note", "note"), ValueError), ((1,), TypeError)]
        for invalid, error in cases:
            with self.subTest(invalid=invalid), self.assertRaises(error):
                self.schema.validate_rows(None, optional=invalid)

    def test_row_entry_and_byte_bounds_in_optional_mode(self):
        for optional in ((), ("note",), ("quantity", "date", "note")):
            for rows, error in [([], ValueError), ([{}] * 33, ValueError),
                                (None, TypeError), ([[]], TypeError),
                                ([{"unknown" + str(i): "x" for i in range(65)}], ValueError)]:
                with self.assertRaises(error):
                    self.schema.validate_rows(rows, optional=optional)
        schema = bt.FormSchema({f"v{i}": bt.FormField.text() for i in range(32)})
        rows = [{key: "ا" * 2048 for key in (f"v{i}" for i in range(32))}]
        with self.assertRaises(ValueError):
            schema.validate_rows(rows, optional=("v31",))
