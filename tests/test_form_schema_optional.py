"""Explicit developer-owned mixed required/optional validation."""
import itertools
import unittest
import batoon as bt


def details(result):
    return (result.ok, result.is_partial, result.results, result.missing_keys,
            result.invalid_keys, result.unknown_keys, result.issues,
            result.values if result.ok else None)


class FormSchemaOptionalTests(unittest.TestCase):
    def setUp(self):
        self.schema = bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=1, maximum=5),
            "date": bt.FormField.iso_date(),
            "note": bt.FormField.text(max_length=10),
        })

    def test_required_and_optional_example(self):
        values = {"date": "2027-01-01", "quantity": "۲"}
        result = self.schema.validate_with_optional(values, optional=("note",))
        self.assertTrue(result.ok)
        self.assertTrue(result.is_partial)
        self.assertEqual(result.values, {"quantity": 2, "date": "2027-01-01"})
        self.assertEqual(list(result.values), ["quantity", "date"])
        self.assertEqual(result.missing_keys, ())
        result.values["note"] = "extra"
        self.assertNotIn("note", result.values)
        self.assertEqual(values, {"date": "2027-01-01", "quantity": "۲"})
        all_supplied = self.schema.validate_with_optional(dict(values, note="درس"), optional=("note",))
        self.assertTrue(all_supplied.ok)
        self.assertTrue(all_supplied.is_partial)
        self.assertEqual(all_supplied.values["note"], "درس")
        rejected = self.schema.validate_with_optional({"date": "2027-01-01"}, optional=("note",))
        self.assertFalse(rejected.ok)
        self.assertEqual(rejected.missing_keys, ("quantity",))
        with self.assertRaisesRegex(ValueError, "required and supplied"):
            _ = rejected.values

    def test_mixed_issues_and_explicit_invalid_optional(self):
        values = {"note": None, "unknown": "test", "date": "2027-02-30", "extra": 1}
        result = self.schema.validate_with_optional(values, optional=("note",))
        self.assertFalse(result.ok)
        self.assertEqual(result.missing_keys, ("quantity",))
        self.assertEqual(result.invalid_keys, ("date", "note"))
        self.assertEqual(result.unknown_keys, ("unknown", "extra"))
        self.assertEqual([(x.key, x.kind, x.reason) for x in result.issues], [
            ("quantity", "missing", None),
            ("date", "invalid", "invalid_date"),
            ("note", "invalid", "missing"),
            ("unknown", "unknown", None),
            ("extra", "unknown", None),
        ])
        for optional in (None, "", "over ten characters"):
            result = self.schema.validate_with_optional(
                {"quantity": "1", "date": "2027-01-01", "note": optional}, optional=("note",))
            self.assertFalse(result.ok)
            self.assertEqual(result.invalid_keys, ("note",))
            self.assertEqual(result.missing_keys, ())
            with self.assertRaises(ValueError):
                _ = result.values

    def test_full_partial_and_mixed_parity(self):
        absent = object()
        keys = ("quantity", "date", "note")
        options = (
            (absent, "2", "0", None),
            (absent, "2027-01-01", "bad", None),
            (absent, "sample", "too long text", None),
        )
        for combination in itertools.product(*options):
            for has_unknown in (False, True):
                values = {k: v for k, v in zip(keys, combination) if v is not absent}
                if has_unknown:
                    values["other"] = "synthetic"
                full, partial = self.schema.validate(values), self.schema.validate_partial(values)
                self.assertEqual(details(self.schema.validate_with_optional(values, optional=())), details(full))
                self.assertEqual(details(self.schema.validate_with_optional(values, optional=keys)), details(partial))
                for optional in (("note",), ("date", "quantity")):
                    result = self.schema.validate_with_optional(values, optional=optional)
                    expected_issues = tuple(i for i in full.issues if not (i.kind == "missing" and i.key in optional))
                    self.assertEqual(result.issues, expected_issues)
                    self.assertEqual(result.results, full.results)
                    self.assertEqual(result.invalid_keys, full.invalid_keys)
                    self.assertEqual(result.unknown_keys, full.unknown_keys)
                    self.assertEqual(result.missing_keys, tuple(k for k in full.missing_keys if k not in optional))
                    self.assertEqual(result.ok, not expected_issues)
                    if result.ok:
                        self.assertEqual(result.values, partial.values)
                    else:
                        with self.assertRaises(ValueError):
                            _ = result.values

    def test_optional_configuration_checked_before_values_and_schema_unchanged(self):
        snapshot = self.schema.to_dict()
        cases = [(None, TypeError), ("note", TypeError), (["note"], TypeError),
                 ((3,), TypeError), (("note", "note"), ValueError),
                 (("unknown",), ValueError), (("note", "date", "quantity", "extra"), ValueError),
                 (("",), ValueError)]
        for invalid, error in cases:
            with self.subTest(invalid=invalid), self.assertRaises(error):
                self.schema.validate_with_optional(None, optional=invalid)
        self.assertEqual(self.schema.to_dict(), snapshot)
        self.assertFalse(self.schema.validate({"quantity": "1", "date": "2027-01-01"}).ok)
        self.assertTrue(self.schema.validate_partial({}).ok)
        full = self.schema.validate_with_defaults({"quantity": "1", "date": "2027-01-01"},
                                                 defaults={"note": "default"})
        self.assertTrue(full.ok)
        self.assertFalse(full.is_partial)
        self.assertFalse(self.schema.validate_rows([{"quantity": "1", "date": "2027-01-01"}]).ok)

    def test_input_limits_with_optional(self):
        for values in ({"other" + str(i): "x" for i in range(65)}, []):
            error = TypeError if type(values) is list else ValueError
            for optional in ((), ("note",), ("date", "quantity", "note")):
                with self.assertRaises(error):
                    self.schema.validate_with_optional(values, optional=optional)
        fields = {"f" + str(i): bt.FormField.text() for i in range(32)}
        schema = bt.FormSchema(fields)
        values = {key: "ا" * 2048 for key in fields}
        with self.assertRaises(ValueError):
            schema.validate_with_optional(values, optional=("f31",))
