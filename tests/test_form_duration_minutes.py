"""Nominal duration input validation and existing typed command integration."""
import json
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


class FormDurationMinutesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_practical_elapsed_duration_and_explicit_formats(self):
        rule = bt.FormField.duration_minutes(minimum=0, maximum=599999)
        for text, value in (("۲۵:۳۰", 1530), ("1530", 1530), ("1:30", 90), ("۹۰", 90),
                            ("۰0:۰۵", 5), ("000005", 5), ("0", 0), ("0:00", 0),
                            ("9999:59", 599999), ("599999", 599999)):
            result = rule.parse(text)
            self.assertTrue(result.ok, text)
            self.assertEqual(result.value, value)
            self.assertIs(type(result.value), int)

        clock = bt.FormField.clock_time()
        self.assertEqual(clock.parse("۲۳:۵۹").value, "23:59")
        self.assertEqual(clock.parse("۲۵:۳۰").reason, "invalid_time")
        self.assertEqual(bt.FormField.integer(minimum=0, maximum=599999).parse("25:30").reason,
                         "invalid_integer")

    def test_explicit_bounds_malformed_and_trim(self):
        rule = bt.FormField.duration_minutes(minimum=90, maximum=180)
        for raw in ("89", "1:29", "181", "3:01", "999999", "0:00"):
            self.assertEqual(rule.parse(raw).reason, "out_of_range", raw)
        self.assertEqual(rule.parse("1:30").value, 90)
        self.assertEqual(rule.parse("180").value, 180)
        for raw in ("", " ", "+90", "-90", "1:3", "1:60", "1:00:00", ":30", "1:",
                    "10000:00", "1234567", "１：３０", "1.5", "1h30m", "1:30 PM", " 1:30 ", "²"):
            self.assertEqual(rule.parse(raw).reason, "invalid_duration", raw)
        self.assertEqual(rule.parse(None).reason, "missing")
        self.assertEqual(rule.parse(90).reason, "not_text")
        self.assertEqual(rule.parse("\ud800").reason, "invalid_unicode")
        self.assertEqual(rule.parse("0" * 4097).reason, "input_too_large")
        trimmed = bt.FormField.duration_minutes(minimum=90, maximum=180, trim=True)
        self.assertEqual(trimmed.parse(" \t۱:۳۰ ").value, 90)
        for minimum, maximum in ((-1, 0), (0, 600000), (2, 1)):
            with self.assertRaises(ValueError):
                bt.FormField.duration_minutes(minimum=minimum, maximum=maximum)
        for minimum, maximum in ((True, 5), (0, 2.0), ("0", 5)):
            with self.assertRaises(TypeError):
                bt.FormField.duration_minutes(minimum=minimum, maximum=maximum)

    def test_independent_hour_minute_reference(self):
        rule = bt.FormField.duration_minutes(minimum=0, maximum=599999)
        for hours, minutes in product((0, 1, 23, 24, 25, 100, 9999), range(60)):
            expected = hours * 60 + minutes
            clock = f"{hours}:{minutes:02d}"
            persian = clock.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            self.assertEqual(rule.parse(clock).value, expected)
            self.assertEqual(rule.parse(persian).value, expected)
            self.assertEqual(rule.parse(str(expected)).value, expected)

    def test_form_snapshot_round_trip_and_legacy_exact_shape(self):
        duration = bt.FormField.duration_minutes(minimum=0, maximum=3000, trim=True)
        schema = bt.FormSchema({"duration": duration, "clock": bt.FormField.clock_time(),
                                "count": bt.FormField.integer(minimum=1, maximum=10)})
        snapshot = schema.to_dict()
        self.assertEqual(snapshot["fields"][0], {"key": "duration", "kind": "duration_minutes",
                                                "minimum": 0, "maximum": 3000, "trim": True})
        revived = bt.FormSchema.from_dict(json.loads(json.dumps(snapshot)))
        self.assertEqual(revived.to_dict(), snapshot)
        self.assertEqual(revived.validate({"duration": "۲۵:۳۰", "clock": "09:15", "count": "2"}).values,
                         {"duration": 1530, "clock": "09:15", "count": 2})
        invalid = revived.validate({"duration": "1:60", "clock": "25:30", "count": "0"})
        self.assertEqual(tuple((i.key, i.reason) for i in invalid.issues),
                         (("duration", "invalid_duration"), ("clock", "invalid_time"), ("count", "out_of_range")))
        for changes in ({"maximum": 600000}, {"minimum": True}, {"minimum": "0"}, {"scale": 2}):
            bad = json.loads(json.dumps(snapshot))
            bad["fields"][0].update(changes)
            with self.assertRaises((TypeError, ValueError)):
                bt.FormSchema.from_dict(bad)
        old = bt.FormSchema({"count": bt.FormField.integer(minimum=1, maximum=10),
                             "clock": bt.FormField.clock_time()})
        self.assertEqual(old.to_dict(), {
            "schema_version": 1, "fields": [
                {"key": "count", "kind": "integer", "minimum": 1, "maximum": 10, "trim": False},
                {"key": "clock", "kind": "clock_time", "minimum": "00:00", "maximum": "23:59", "trim": False},
            ],
        })

    def test_typed_command_defaults_and_explicit_invalid_not_replaced(self):
        duration = bt.FormField.duration_minutes(minimum=1, maximum=3000)
        options = bt.CommandOptions({"duration": duration}, defaults={"duration": 90})
        revived = bt.CommandOptions.from_dict(json.loads(json.dumps(options.to_dict())))
        self.assertEqual(revived.to_dict(), options.to_dict())
        self.assertEqual(revived.parse(bt.CommandTokens((), None)).values, {"duration": 90})
        self.assertEqual(revived.parse(bt.CommandTokens(("--duration", "۲۵:۳۰"), None)).values,
                         {"duration": 1530})
        failed = revived.parse(bt.CommandTokens(("--duration=1:60",), None))
        self.assertEqual((failed.reason, failed.field_reason), ("invalid_value", "invalid_duration"))
        self.assertIsNone(failed.values)
        arguments = bt.CommandArguments({"duration": duration}, defaults={"duration": 90})
        self.assertEqual(arguments.parse(bt.CommandTokens((), None)).values, {"duration": 90})
        self.assertEqual(arguments.parse(bt.CommandTokens(("1:45",), None)).values, {"duration": 105})
        failed_args = arguments.parse(bt.CommandTokens(("1:60",), None))
        self.assertEqual((failed_args.reason, failed_args.field_reason), ("invalid_value", "invalid_duration"))
        self.assertIsNone(failed_args.values)
        with self.assertRaises((TypeError, ValueError)):
            bt.CommandOptions({"duration": duration}, defaults={"duration": "1:30"})
        with self.assertRaises((TypeError, ValueError)):
            bt.CommandArguments({"duration": duration}, defaults={"duration": -1})


if __name__ == "__main__":
    unittest.main()
