"""Developer-owned typed positional configuration round trips."""
import copy
import json
import unittest
import batoon as bt


class CommandArgumentsSnapshotTests(unittest.TestCase):
    def test_exact_shape_and_field_default_order(self):
        parser = bt.CommandArguments(
            {"موضوع": bt.FormField.text(trim=True),
             "duration": bt.FormField.duration_minutes(minimum=0, maximum=3000),
             "count": bt.FormField.integer(minimum=1, maximum=5)},
            defaults={"count": 1, "duration": 90})
        snapshot = parser.to_dict()
        self.assertEqual(snapshot, {
            "schema_version": 1,
            "schema": bt.FormSchema({
                "موضوع": bt.FormField.text(trim=True),
                "duration": bt.FormField.duration_minutes(minimum=0, maximum=3000),
                "count": bt.FormField.integer(minimum=1, maximum=5),
            }).to_dict(),
            "defaults": {"duration": 90, "count": 1},
        })
        self.assertEqual(list(snapshot["defaults"]), ["duration", "count"])
        restored = bt.CommandArguments.from_dict(json.loads(json.dumps(snapshot, ensure_ascii=False)))
        self.assertEqual(restored.to_dict(), snapshot)
        for parts, expected in [
            ((" درس ",), {"موضوع": "درس", "duration": 90, "count": 1}),
            (("درس", "۲۵:۳۰"), {"موضوع": "درس", "duration": 1530, "count": 1}),
            (("درس", "1530", "۳"), {"موضوع": "درس", "duration": 1530, "count": 3}),
        ]:
            tokens = bt.CommandTokens(parts, None)
            result = restored.parse(tokens)
            self.assertEqual(result.values, expected)
            self.assertEqual(list(result.values), list(expected))
            self.assertEqual(result, parser.parse(tokens))

    def test_all_native_kinds_default_and_explicit_parity(self):
        fields = {
            "integer": bt.FormField.integer(minimum=-5, maximum=10),
            "text": bt.FormField.text(trim=True),
            "choice": bt.FormField.choice(("کوچک", "بزرگ")),
            "date": bt.FormField.iso_date(),
            "decimal": bt.FormField.fixed_decimal(scale=2, minimum="0", maximum="2"),
            "phone": bt.FormField.phone_number(),
            "clock": bt.FormField.clock_time(),
            "email": bt.FormField.email_address(),
            "duration": bt.FormField.duration_minutes(minimum=0, maximum=3000),
        }
        defaults = {
            "integer": 2, "text": "نمونه", "choice": "کوچک", "date": "2027-01-01",
            "decimal": "1.25", "phone": "01234", "clock": "09:30",
            "email": "sample@example.com", "duration": 90,
        }
        parser = bt.CommandArguments(fields, defaults=defaults)
        restored = bt.CommandArguments.from_dict(parser.to_dict())
        self.assertEqual(restored.to_dict(), parser.to_dict())
        parts = ("۳", " عنوان ", "بزرگ", "2027-01-02", "1.5", "۰۱۲۳۴۵", "12:30",
                 "test@example.com", "۲۵:۳۰")
        for count in range(len(parts) + 1):
            tokens = bt.CommandTokens(parts[:count], None)
            self.assertEqual(restored.parse(tokens), parser.parse(tokens))
            self.assertTrue(restored.parse(tokens).ok)
        self.assertEqual(restored.parse(bt.CommandTokens((), None)).values, defaults)
        invalid = ("11", " ", "other", "2027-02-30", "1.255", "abc",
                   "24:00", "not-an-email", "25:61")
        for i, value in enumerate(invalid):
            tokens = bt.CommandTokens(parts[:i] + (value,), None)
            got = restored.parse(tokens)
            original = parser.parse(tokens)
            self.assertEqual((got.reason, got.key, got.field_reason, got.values),
                             (original.reason, original.key, original.field_reason, original.values))
            self.assertEqual(got.reason, "invalid_value")

    def test_detached_snapshots_and_default_free_legacy_parse(self):
        parser = bt.CommandArguments({"q": bt.FormField.text(),
                                      "format": bt.FormField.choice(["full", "brief"])})
        snapshot = parser.to_dict()
        self.assertEqual(snapshot["defaults"], {})
        restored = bt.CommandArguments.from_dict(snapshot)
        options = bt.CommandOptions({}, flags=("brief",))
        sources = [bt.CommandTokens(parts, None) for parts in ((), ("q",), ("q", "brief"),
                                                              ("q", "missing"), ("x", "full", "extra"))]
        sources.append(options.parse(bt.CommandTokens(("--brief", "q", "full"), None)))
        for source in sources:
            out = restored.parse(source)
            original = parser.parse(source)
            self.assertEqual((out.values, out.reason, out.key, out.field_reason),
                             (original.values, original.reason, original.key, original.field_reason))
        snapshot["schema"]["fields"][1]["choices"][0] = "changed"
        snapshot["defaults"]["format"] = "changed"
        self.assertEqual(restored.to_dict(), parser.to_dict())
        self.assertEqual(restored.parse(bt.CommandTokens(("q", "full"), None)).values,
                         {"q": "q", "format": "full"})

    def test_malformed_configuration_rejected_by_existing_rules(self):
        parser = bt.CommandArguments({"q": bt.FormField.text(),
                                      "n": bt.FormField.integer(minimum=1, maximum=3)},
                                     defaults={"n": 1})
        good = parser.to_dict()
        cases = [
            (None, TypeError), ({}, ValueError),
            (dict(good, schema_version=True), TypeError),
            (dict(good, schema_version=2), ValueError),
            (dict(good, extra=1), ValueError),
            (dict(good, schema=None), TypeError),
            (dict(good, defaults=[]), TypeError),
            (dict(good, defaults={"n": True}), TypeError),
            (dict(good, defaults={"q": "x"}), ValueError),
            (dict(good, defaults={"missing": "x"}), ValueError),
            (dict(good, defaults={"n": "۱"}), ValueError),
            (dict(good, defaults={"n": 5}), ValueError),
        ]
        for bad, error in cases:
            with self.subTest(bad=bad), self.assertRaises(error):
                bt.CommandArguments.from_dict(bad)
        unsupported = copy.deepcopy(good)
        unsupported["schema"]["fields"][0]["kind"] = "arbitrary"
        with self.assertRaises(ValueError):
            bt.CommandArguments.from_dict(unsupported)

    def test_maximum_fields_and_entire_default_suffix(self):
        fields = {f"p{i}": bt.FormField.integer(minimum=0, maximum=32) for i in range(32)}
        defaults = {name: index for index, name in enumerate(fields)}
        parser = bt.CommandArguments(fields, defaults=defaults)
        restored = bt.CommandArguments.from_dict(parser.to_dict())
        self.assertEqual(restored.to_dict(), parser.to_dict())
        self.assertEqual(restored.parse(bt.CommandTokens((), None)).values, defaults)
        too_many = parser.to_dict()
        too_many["defaults"]["extra"] = 0
        with self.assertRaises(ValueError):
            bt.CommandArguments.from_dict(too_many)
