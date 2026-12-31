"""Optional command position defaults, with exact legacy arity and no fallback on error."""

from collections import UserDict
from dataclasses import FrozenInstanceError
import itertools
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt
from test_offline_network import block_external_network


class CommandArgumentDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def fields(self):
        return {
            "query": bt.FormField.text(trim=True),
            "page": bt.FormField.integer(minimum=1, maximum=9),
            "format": bt.FormField.choice(("full", "brief")),
        }

    def test_actual_two_provider_tokens_and_named_option_leftovers(self):
        parser = bt.CommandArguments(self.fields(), defaults={"format": "brief", "page": 1})
        options = bt.CommandOptions({"mode": bt.FormField.choice(("easy", "fast"))})
        examples = (
            ('"کتاب پایتون"', {"query": "کتاب پایتون", "page": 1, "format": "brief"}),
            ('"کتاب پایتون" ۲', {"query": "کتاب پایتون", "page": 2, "format": "brief"}),
            ('"کتاب پایتون" ۳ full', {"query": "کتاب پایتون", "page": 3, "format": "full"}),
            ('"کتاب \\"Python\\""', {"query": 'کتاب "Python"', "page": 1, "format": "brief"}),
        )
        for platform in ("bale", "telegram"):
            bot = AsyncMock(spec=bt.Bot)
            bot._platform = platform
            for args, expected in examples:
                for raw in ("/search " + args, "/search --mode easy " + args):
                    msg = bt.Message.from_dict(bot, {"message_id": 1, "chat": {"id": 7, "type": "private"}, "text": raw})
                    tokens = msg.command_tokens()
                    source = options.parse(tokens) if "--mode" in raw else tokens
                    result = parser.parse(source)
                    self.assertTrue(result.ok)
                    self.assertEqual(list(result.values), ["query", "page", "format"])
                    self.assertEqual(result.values, expected)
            self.assertFalse(bot.mock_calls)

    def test_detachment_and_default_values_are_parsed_once_at_construction(self):
        fields, defaults = self.fields(), {"page": 1, "format": "brief"}
        native_parse = bt.FormField.parse
        calls = []
        def record_parse(rule, value):
            calls.append(value)
            return native_parse(rule, value)
        with patch.object(bt.FormField, "parse", new=record_parse):
            parser = bt.CommandArguments(fields, defaults=defaults)
            self.assertEqual(calls, ["1", "brief"])
            fields.clear()
            defaults["page"] = 99
            defaults.clear()
            for _ in range(3):
                result = parser.parse(bt.CommandTokens(("book",), None))
                self.assertEqual(result.values, {"query": "book", "page": 1, "format": "brief"})
                result.values["page"] = 9
            self.assertEqual(calls, ["1", "brief", "book", "book", "book"])
        self.assertNotIn("brief", repr(parser))
        with self.assertRaises(FrozenInstanceError):
            parser._defaults = ()

    def test_all_default_fields_and_exact_errors_for_explicit_invalid_values(self):
        all_default = bt.CommandArguments(self.fields(), defaults={"query": "book", "page": 1, "format": "brief"})
        self.assertEqual(all_default.parse(bt.CommandTokens((), None)).values,
                         {"query": "book", "page": 1, "format": "brief"})
        parser = bt.CommandArguments(self.fields(), defaults={"page": 1, "format": "brief"})
        cases = (
            (bt.CommandTokens((), None), "wrong_count", None),
            (bt.CommandTokens(("x", "2", "brief", "extra"), None), "wrong_count", None),
            (bt.CommandTokens(("x", "", "brief"), None), "invalid_value", "page"),
            (bt.CommandTokens(("private-query", "۰", "full"), None), "invalid_value", "page"),
            (bt.CommandTokens(("x", "1", "unexpected"), None), "invalid_value", "format"),
            (bt.CommandTokens(None, "malformed_quote"), "invalid_tokens", None),
            (object.__new__(bt.CommandOptionsResult), "invalid_tokens", None),
        )
        for tokens, reason, key in cases:
            result = parser.parse(tokens)
            self.assertEqual((result.values, result.reason, result.key), (None, reason, key))
            self.assertNotIn("private-query", repr(result))
            if key:
                self.assertIsNotNone(result.field_reason)

    def test_construction_rejects_noncanonical_nontrailing_and_non_native_defaults(self):
        class Hostile(str):
            def __str__(self):
                raise AssertionError("must not coerce subclass")
        class IntSubclass(int):
            def __str__(self):
                raise AssertionError("must not coerce subclass")
        cases = (
            ({"page": 1}, ValueError), ({"query": "book", "format": "brief"}, ValueError),
            ({"unknown": 1}, ValueError), ({"query": "book", "page": 1, "format": "Full"}, ValueError),
            ({"page": "۱", "format": "brief"}, ValueError), ({"page": 0, "format": "brief"}, ValueError),
            ({"page": True, "format": "brief"}, TypeError), ({"page": IntSubclass(1), "format": "brief"}, TypeError),
            ({"format": Hostile("brief")}, TypeError), ({"format": None}, TypeError),
            ({Hostile("format"): "brief"}, TypeError), ({1: "brief"}, TypeError),
            ({"format": "\ud800"}, ValueError), ({"format": "private-input"}, ValueError),
            (UserDict({"format": "brief"}), TypeError), ({"page": 10**4000, "format": "brief"}, ValueError),
            ({"query": " padded ", "page": 1, "format": "brief"}, ValueError),
        )
        for defaults, exception in cases:
            with self.subTest(exception=exception):
                with self.assertRaises(exception) as caught:
                    bt.CommandArguments(self.fields(), defaults=defaults)
                self.assertNotIn("private-input", str(caught.exception))
        huge = {"a": bt.FormField.text(), "b": bt.FormField.text()}
        with self.assertRaises(ValueError):
            bt.CommandArguments(huge, defaults={"a": "a" * 4096, "b": "b"})
        valid = bt.CommandArguments(huge, defaults={"a": "a" * 4095, "b": "b"})
        self.assertEqual(len(valid.parse(bt.CommandTokens((), None)).values["a"]), 4095)

    def test_no_defaults_and_empty_defaults_preserve_exact_arity_and_canonical_values(self):
        choices = self.fields()
        original = bt.CommandArguments(choices)
        empty = bt.CommandArguments(choices, defaults={})
        options = bt.CommandOptions({"mode": bt.FormField.choice(("easy", "fast"))})
        domain = ("", "book", "نسخه‌ی ۲", "۳", "brief", "full", " ", "bad")
        for count in range(5):
            samples = itertools.product(domain, repeat=count)
            for args in samples:
                direct = bt.CommandTokens(args, None)
                named = options.parse(bt.CommandTokens(("--mode=easy", "--", *args), None))
                expected = None
                bad_key = None
                bad_reason = None
                if len(args) != len(choices):
                    reason = "wrong_count"
                else:
                    candidate = {}
                    reason = None
                    for (key, rule), raw in zip(choices.items(), args, strict=True):
                        result = rule.parse(raw)
                        if not result.ok:
                            reason, bad_key, bad_reason = "invalid_value", key, result.reason
                            break
                        candidate[key] = result.value
                    if reason is None:
                        expected = candidate
                for tokens in (direct, named):
                    for parser in (original, empty):
                        outcome = parser.parse(tokens)
                        self.assertEqual(
                            (outcome.values, outcome.reason, outcome.key, outcome.field_reason),
                            (expected, reason, bad_key, bad_reason),
                        )
