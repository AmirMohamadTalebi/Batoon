"""Pure configuration roundtrip for supported command option rules."""
import json
import unittest
from copy import deepcopy

import batoon as bt
from test_offline_network import block_external_network


def tokens(*parts):
    return bt.CommandTokens(parts, None)


def parser():
    return bt.CommandOptions(
        {"category": bt.FormField.choice(("کتاب", "مداد"), persian_letters=True),
         "limit": bt.FormField.integer(minimum=1, maximum=10),
         "query": bt.FormField.text(min_length=0, max_length=32, trim=True),
         "day": bt.FormField.iso_date(minimum="2020-01-01", maximum="2030-12-31"),
         "clock": bt.FormField.clock_time(minimum="09:00", maximum="17:00"),
         "price": bt.FormField.fixed_decimal(scale=2, minimum="0.00", maximum="9.99"),
         "phone": bt.FormField.phone_number(min_digits=6, max_digits=16),
         "email": bt.FormField.email_address()},
        required=("category",), defaults={"limit": 3, "query": "همه"},
        flags=("brief", "summary"),
    )


class CommandOptionsSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_supported_rules_flags_defaults_and_rejections_roundtrip(self):
        original = parser()
        saved = json.loads(json.dumps(original.to_dict(), ensure_ascii=False))
        restored = bt.CommandOptions.from_dict(saved)
        self.assertEqual(restored.to_dict(), saved)
        cases = (
            ("--category=كتاب", "--brief", "--summary", "extra"),
            ("--category=کتاب", "--limit=۲", "--query=عکس", "--day=۲۰۲۷-۰۱-۰۱",
             "--clock=۱۲:۳۰", "--price=۲.۵۰", "--phone=1234567", "--email=test@example.invalid"),
            ("--category=مداد", "--summary", "--brief", "--", "--literal"),
            ("--category=مداد", "--query=", "--limit=4"),
            ("--category=مداد", "--limit=0"),
            ("--category=مداد", "--brief=true"),
            ("--category=مداد", "--unknown=x"),
            ("--limit=4",),
            ("--category=مداد", "--category=کتاب"),
            ("--category=مداد", "--clock=20:00"),
        )
        for case in cases:
            with self.subTest(count=len(case)):
                expected, actual = original.parse(tokens(*case)), restored.parse(tokens(*case))
                self.assertEqual(actual, expected)
                self.assertEqual((actual.option, actual.field_reason), (expected.option, expected.field_reason))
                if actual.ok:
                    self.assertEqual(list(actual.values), list(expected.values))
        defaulted = restored.parse(tokens("--category=كتاب", "--summary", "--brief"))
        self.assertEqual(defaulted.values, {"category": "کتاب", "limit": 3, "query": "همه"})
        self.assertEqual(defaulted.flags, ("brief", "summary"))

    def test_flag_only_and_detached_output(self):
        original = bt.CommandOptions({}, flags=("one", "two"))
        snapshot = original.to_dict()
        self.assertIsNone(snapshot["schema"])
        restored = bt.CommandOptions.from_dict(snapshot)
        self.assertEqual(restored.parse(tokens("--two", "--one")).flags, ("one", "two"))
        snapshot["flags"].reverse()
        self.assertEqual(original.to_dict()["flags"], ["one", "two"])
        self.assertEqual(restored.to_dict()["flags"], ["one", "two"])
        full = parser()
        saved = full.to_dict()
        rebuilt = bt.CommandOptions.from_dict(saved)
        saved["schema"]["fields"][0]["choices"].clear()
        saved["defaults"]["limit"] = 9
        saved["required"].clear()
        self.assertEqual(rebuilt.to_dict(), full.to_dict())

    def test_strict_snapshot_shape_and_existing_configuration_rules(self):
        good = parser().to_dict()
        cases = []
        for key, value in (
            ("schema_version", 2), ("schema_version", True), ("required", ("category",)),
            ("required", ["missing"]), ("required", ["category", "category"]),
            ("flags", ["category"]), ("flags", ["brief", "brief"]), ("flags", ["x"] * 33),
            ("defaults", {"category": "کتاب"}), ("defaults", {"limit": "3"}),
            ("defaults", {"limit": 0}), ("defaults", {"unknown": "x"}),
            ("defaults", {"limit": True}), ("defaults", []), ("schema", None),
        ):
            bad = deepcopy(good)
            bad[key] = value
            cases.append(bad)
        bad = deepcopy(good)
        bad["extra"] = 1
        cases.append(bad)
        bad = deepcopy(good)
        bad["schema"]["fields"][0]["kind"] = "unsupported"
        cases.append(bad)
        bad = deepcopy(good)
        bad["schema"]["fields"][0]["key"] = "not a command option"
        cases.append(bad)
        for case in cases:
            with self.subTest(keys=tuple(case)), self.assertRaises((ValueError, TypeError)):
                bt.CommandOptions.from_dict(case)
        for raw in (None, [], "text"):
            with self.assertRaises(TypeError):
                bt.CommandOptions.from_dict(raw)
        with self.assertRaises(ValueError):
            bt.CommandOptions.from_dict({"schema_version": 1, "schema": None, "required": [],
                                         "flags": [], "defaults": {}})
