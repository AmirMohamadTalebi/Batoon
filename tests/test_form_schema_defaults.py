"""One-shot literal defaults on synthetic developer-owned form inputs."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


class FormSchemaDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def schema(self):
        return bt.FormSchema({
            "size": bt.FormField.choice(("small", "medium", "large")),
            "quantity": bt.FormField.integer(minimum=1, maximum=10),
            "label": bt.FormField.text(max_length=20, trim=True),
        })

    def test_practical_form_defaults_only_for_absent_keys(self):
        schema = self.schema()
        config = schema.to_dict()
        values = {"label": "  نمونه  ", "size": "medium"}
        defaults = {"quantity": "۱", "label": "default"}
        before_values = dict(values)
        before_defaults = dict(defaults)
        result = schema.validate_with_defaults(values, defaults=defaults)
        self.assertTrue(result.ok)
        self.assertFalse(result.is_partial)
        self.assertEqual(list(result.values.items()), [
            ("size", "medium"), ("quantity", 1), ("label", "نمونه")
        ])
        self.assertEqual(schema.to_dict(), config)
        self.assertEqual(values, before_values)
        self.assertEqual(defaults, before_defaults)
        self.assertFalse(schema.validate(values).ok)
        self.assertTrue(schema.validate_partial(values).ok)
        self.assertEqual(schema.validate_with_defaults(values, defaults={}), schema.validate(values))

    def test_explicit_invalid_none_unknown_and_missing_preserved(self):
        schema = self.schema()
        defaults = {"quantity": "1", "label": "fallback"}
        for bad in (None, "", "0", "eleven"):
            supplied = {"unknown": "ignored", "quantity": bad}
            result = schema.validate_with_defaults(supplied, defaults=defaults)
            effective = {"unknown": "ignored", "quantity": bad, "label": "fallback"}
            reference = schema.validate(effective)
            self.assertEqual(result, reference)
            self.assertEqual(result.issues, reference.issues)
            self.assertEqual(result.missing_keys, ("size",))
            self.assertEqual(result.invalid_keys, ("quantity",))
            self.assertEqual(result.unknown_keys, ("unknown",))
            self.assertFalse(result.ok)
            with self.assertRaises(ValueError):
                _ = result.values
        result = schema.validate_with_defaults({"quantity": "3", "size": "small", "label": "yes"},
                                                defaults=defaults)
        self.assertEqual(result.values, {"size": "small", "quantity": 3, "label": "yes"})

    def test_all_defaults_validated_before_supplied_values(self):
        schema = self.schema()
        valid = {"quantity": "2", "size": "large", "label": "good"}
        for invalid in ({"quantity": "0"}, {"size": "not-a-choice"}, {"label": "x" * 21},
                        {"unknown": "ok"}, {"label": "\ud800"}, {"quantity": "a" * 4097}):
            with self.assertRaises(ValueError):
                schema.validate_with_defaults(valid, defaults=invalid)
            with self.assertRaises(ValueError):
                schema.validate_with_defaults(None, defaults=invalid)
        for invalid in ({"quantity": 1}, {"label": None}, [("quantity", "1")]):
            with self.assertRaises(TypeError):
                schema.validate_with_defaults(valid, defaults=invalid)

    def test_effective_and_defaults_budgets(self):
        schema = bt.FormSchema({f"k{i}": bt.FormField.text(max_length=4096) for i in range(32)})
        large = "😀" * 1024  # 4096 UTF-8 bytes per field.
        defaults = {f"k{i}": large for i in range(32)}
        # Keys plus text exceed the 128 KiB processing budget.
        with self.assertRaises(ValueError):
            schema.validate_with_defaults({}, defaults=defaults)
        with self.assertRaises(ValueError):
            schema.validate_with_defaults({f"k{i}": large for i in range(16)},
                                          defaults={f"k{i}": large for i in range(16, 32)})
        small = schema.validate_with_defaults({}, defaults={f"k{i}": "x" for i in range(32)})
        self.assertTrue(small.ok)
        # Unknown inputs count toward the effective entry limit.
        unknown = {f"u{i}": "x" for i in range(64)}
        with self.assertRaises(ValueError):
            schema.validate_with_defaults(unknown, defaults={"k0": "x"})
        with self.assertRaises(ValueError):
            schema.validate_with_defaults({f"u{i}": "x" for i in range(65)}, defaults={})
        with self.assertRaises(TypeError):
            schema.validate_with_defaults([], defaults={})


if __name__ == "__main__":
    unittest.main()
