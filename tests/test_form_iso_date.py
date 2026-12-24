"""Deferred offline regression coverage for explicit Gregorian date input."""

from datetime import date
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class FormIsoDateTests(unittest.TestCase):
    def assert_valid(self, result, value):
        self.assertIsInstance(result, bt.FormResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertIs(type(result.value), str)
        self.assertEqual(result.value, value)

    def assert_invalid(self, result, reason):
        self.assertIsInstance(result, bt.FormResult)
        self.assertFalse(result.ok)
        self.assertIsNone(result.value)
        self.assertEqual(result.reason, reason)

    def test_exact_unicode_decimal_grammar_and_canonical_gregorian_dates(self):
        field = bt.FormField.iso_date()
        for text, value in (
            ("0001-01-01", "0001-01-01"),
            ("9999-12-31", "9999-12-31"),
            ("2000-02-29", "2000-02-29"),
            ("2024-02-29", "2024-02-29"),
            ("۲۰۲۴-۰۲-۲۹", "2024-02-29"),
            ("2۰٢4-०२-٢۹", "2024-02-29"),
            ("١٩٩٩-١٢-٣١", "1999-12-31"),
            ("1582-10-10", "1582-10-10"),  # Proleptic Gregorian, no historical calendar cutover.
            ("۱۴۰۳-۰۱-۰۱", "1403-01-01"),  # Not converted from Jalali.
        ):
            with self.subTest(text=text):
                self.assert_valid(field.parse(text), value)
        for text in (
            "0000-01-01", "10000-01-01", "1900-02-29", "2023-02-29", "2100-02-29",
            "1403-02-29", "2024-00-01", "2024-13-01", "2024-01-00",
            "2024-04-31", "2024-02-30", "2024-12-32",
        ):
            with self.subTest(text=text):
                self.assert_invalid(field.parse(text), "invalid_date")

    def test_strict_width_ascii_hyphens_and_no_implicit_normalization(self):
        field = bt.FormField.iso_date()
        for text in (
            "", "2024-2-29", "024-02-29", "2024-02-9", "02024-02-29",
            "20240229", "2024/02/29", "2024−02−29", "2024–02–29",
            "2024－02－29", "+2024-02-29", "-024-02-29",
            "2024- 2-29", "2024-02-29 ", " 2024-02-29", "2024-02-29\n",
            "２０２４－０２－２９", "²024-02-29", "2024-02-29T00:00:00",
            "2024-02-29Z", "2024-02-29+03:30", "۲۰۲۴-۰۲-۲۹\u200c",
        ):
            with self.subTest(text=text):
                self.assert_invalid(field.parse(text), "invalid_date")
        # Fullwidth Unicode decimal digits are valid; the hyphen still must
        # be the exact ASCII delimiter.
        self.assert_valid(field.parse("２０２４-０２-２９"), "2024-02-29")
        trimmed = bt.FormField.iso_date(trim=True)
        self.assert_valid(trimmed.parse("\u2003\t۲۰۲۴-۰۲-۲۹\n"), "2024-02-29")
        self.assert_invalid(trimmed.parse("2024 -02-29"), "invalid_date")
        self.assert_invalid(trimmed.parse(" \t "), "invalid_date")

    def test_inclusive_bounds_are_dates_not_text_order_and_config_is_not_trimmed(self):
        bounded = bt.FormField.iso_date(minimum="۲۰۲۴-۰۲-۲۹", maximum="2024-03-01", trim=True)
        self.assert_valid(bounded.parse(" 2024-02-29 "), "2024-02-29")
        self.assert_valid(bounded.parse("۲۰۲۴-۰۳-۰۱"), "2024-03-01")
        self.assert_invalid(bounded.parse("2024-02-28"), "out_of_range")
        self.assert_invalid(bounded.parse("2024-03-02"), "out_of_range")
        self.assert_invalid(bounded.parse("2024-02-30"), "invalid_date")
        lower = bt.FormField.iso_date(minimum="2024-01-01")
        upper = bt.FormField.iso_date(maximum="2024-01-01")
        self.assert_valid(lower.parse("9999-12-31"), "9999-12-31")
        self.assert_invalid(lower.parse("2023-12-31"), "out_of_range")
        self.assert_valid(upper.parse("0001-01-01"), "0001-01-01")
        self.assert_invalid(upper.parse("2024-01-02"), "out_of_range")
        singleton = bt.FormField.iso_date(minimum="۲۰۲۴-۰۲-۲۹", maximum="2024-02-29")
        self.assert_valid(singleton.parse("2024-02-29"), "2024-02-29")
        self.assert_invalid(singleton.parse("2024-03-01"), "out_of_range")

    def test_invalid_configuration_raises_neutral_errors_before_user_parse(self):
        marker = "synthetic-private-date"

        class TextSubclass(str):
            def strip(self):
                raise AssertionError("Nonplain bound must not invoke hooks")

        for options in (
            {"minimum": True}, {"maximum": 3}, {"minimum": date(2024, 1, 1)},
            {"minimum": TextSubclass("2024-01-01")}, {"trim": None}, {"trim": 1},
            {"trim": marker}, {"minimum": marker}, {"maximum": marker + "\ud800"},
            {"minimum": "0000-01-01"}, {"maximum": "2023-02-29"},
            {"minimum": "2024-02-30"}, {"maximum": "2024/01/01"},
            {"minimum": " 2024-01-01", "trim": True},
            {"maximum": "2024-01-01\n", "trim": True},
            {"minimum": "2024-03-01", "maximum": "2024-02-29"},
            {"minimum": "۲۰۲۴-۰۳-۰۱", "maximum": "2024-02-29"},
            {"minimum": "x" * 4097},
        ):
            with self.subTest(options=tuple(options)):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    bt.FormField.iso_date(**options)
                self.assertNotIn(marker, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(TypeError):
            bt.FormField.iso_date("2024-01-01")

    def test_existing_input_caps_reasons_and_result_privacy(self):
        marker = "synthetic-private-date"
        field = bt.FormField.iso_date(trim=True)

        class TextSubclass(str):
            def strip(self):
                raise AssertionError("Nonplain text must not invoke hooks")

        self.assert_invalid(field.parse(None), "missing")
        for value in (False, 3, b"2024-02-29", [], {}, TextSubclass("2024-02-29"), date(2024, 2, 29)):
            self.assert_invalid(field.parse(value), "not_text")
        for text in (marker + "\ud800", "\udfff"):
            result = field.parse(text)
            self.assert_invalid(result, "invalid_unicode")
            self.assertNotIn(marker, repr(result))
        result = field.parse(marker)
        self.assert_invalid(result, "invalid_date")
        self.assertNotIn(marker, repr(result))
        self.assert_valid(field.parse(" " * 4086 + "2024-02-29"), "2024-02-29")
        self.assert_invalid(field.parse(" " * 4087 + "2024-02-29"), "input_too_large")
        self.assert_invalid(field.parse("😀" * 4096), "invalid_date")
        self.assert_invalid(field.parse("😀" * 4097), "input_too_large")
        self.assertNotIn("2024-02-29", repr(field.parse("2024-02-29")))

    def test_form_schema_detaches_date_rule_uses_canonical_values_and_rejects_bad_internal_bounds(self):
        original = bt.FormField.iso_date(minimum="2024-02-29", maximum="2024-03-01", trim=True)
        configured = {
            "day": original,
            "quantity": bt.FormField.integer(minimum=1, maximum=9),
            "note": bt.FormField.text(min_length=0),
            "confirm": bt.FormField.choice(("yes", "no")),
        }
        schema = bt.FormSchema(configured)
        raw = {"confirm": "yes", "quantity": "۲", "note": "", "day": " ۲۰۲۴-۰۲-۲۹ "}
        # Replacing caller config or even modifying the private original
        # ordinal does not affect the detached schema validation rule.
        configured["day"] = bt.FormField.text()
        object.__setattr__(original, "_minimum", date.max.toordinal())
        result = schema.validate(raw)
        self.assertTrue(result.ok)
        self.assertEqual(list(result.values), ["day", "quantity", "note", "confirm"])
        self.assertEqual(result.values, {"day": "2024-02-29", "quantity": 2, "note": "", "confirm": "yes"})
        self.assert_valid(result.results["day"], "2024-02-29")
        for bad, reason in (("2024-02-30", "invalid_date"), ("2024-03-02", "out_of_range"),
                            (None, "missing")):
            invalid = schema.validate({**raw, "day": bad})
            self.assertFalse(invalid.ok)
            self.assertEqual(invalid.invalid_keys, ("day",))
            self.assert_invalid(invalid.results["day"], reason)
            with self.assertRaises(ValueError):
                invalid.values
        for attribute, bad in (
            ("_minimum", 0), ("_maximum", date.max.toordinal() + 1),
            ("_minimum", True), ("_maximum", False), ("_choices", ("x",)),
            ("_minimum", date.max.toordinal()),  # Above configured maximum.
        ):
            forged = bt.FormField.iso_date(minimum="2024-02-29", maximum="2024-03-01")
            object.__setattr__(forged, attribute, bad)
            with self.assertRaises((TypeError, ValueError)):
                bt.FormSchema({"day": forged})

    def test_old_field_semantics_remain_distinct(self):
        text = bt.FormField.text()
        self.assert_valid(text.parse("۲۰۲۴-۰۲-۲۹"), "۲۰۲۴-۰۲-۲۹")
        choice = bt.FormField.choice(("۱۴۰۳-۰۱-۰۱",))
        self.assert_valid(choice.parse("۱۴۰۳-۰۱-۰۱"), "۱۴۰۳-۰۱-۰۱")
        self.assert_invalid(choice.parse("1403-01-01"), "not_a_choice")
        integer = bt.FormField.integer(minimum=0, maximum=9999)
        self.assertEqual(integer.parse("۲۰۲۴").value, 2024)
        self.assert_invalid(integer.parse("2024-02-29"), "invalid_integer")


class FormIsoDateIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_caller_controls_state_transition_only_after_valid_date(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        day = bt.FormField.iso_date(minimum="2024-01-01", maximum="2024-12-31")
        state = app.state_for_ids(42, 7)
        await state.set("awaiting_date", data={"item": 1})
        outcomes = []

        @app.on_message(bt.filters.text)
        async def handler(message):
            result = day.parse(message.text)
            if not result.ok:
                outcomes.append(result.reason)
                return
            changed = await app.state_for(message).transition_merge(
                "awaiting_date", "review", data={"day": result.value},
            )
            outcomes.append(changed)

        def update(index, text):
            return {"update_id": index, "message": {
                "message_id": index, "chat": {"id": 42, "type": "private"},
                "from": {"id": 7, "first_name": "Synthetic", "is_bot": False},
                "text": text,
            }}

        await app.dispatch(update(1, "2024-02-30"))
        await app.dispatch(update(2, "2025-01-01"))
        self.assertEqual(await state.get(), bt.ConversationState("awaiting_date", {"item": 1}))
        await app.dispatch(update(3, "۲۰۲۴-۰۲-۲۹"))
        self.assertEqual(await state.get(), bt.ConversationState("review", {"item": 1, "day": "2024-02-29"}))
        await app.dispatch(update(4, "2024-03-01"))
        self.assertEqual(await state.get(), bt.ConversationState("review", {"item": 1, "day": "2024-02-29"}))
        self.assertEqual(outcomes, ["invalid_date", "out_of_range", True, False])
        self.assertFalse(bot.mock_calls)
