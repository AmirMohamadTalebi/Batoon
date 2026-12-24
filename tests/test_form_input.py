"""Deferred offline regression coverage for explicit ordinary input validation."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def event(index, text):
    return {"update_id": index, "message": {
        "message_id": index, "chat": {"id": 42, "type": "private"},
        "from": {"id": 7, "first_name": "Synthetic", "is_bot": False},
        "text": text,
    }}


class FormInputTests(unittest.TestCase):
    def assert_valid(self, result, value):
        self.assertIsInstance(result, bt.FormResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.value, value)
        self.assertIs(type(result.value), type(value))

    def assert_invalid(self, result, reason):
        self.assertIsInstance(result, bt.FormResult)
        self.assertFalse(result.ok)
        self.assertIsNone(result.value)
        self.assertEqual(result.reason, reason)

    def test_integer_accepts_human_decimal_grammar_and_inclusive_bounds(self):
        field = bt.FormField.integer(minimum=-1000, maximum=1000)
        for text, value in (("0", 0), ("-۰", 0), ("+۰۰۷", 7), ("-٤٢", -42), ("۱٢3", 123),
                            ("-1000", -1000), ("+1000", 1000), ("0001", 1)):
            with self.subTest(text=text):
                self.assert_valid(field.parse(text), value)
        for text in ("1001", "-1001", "۹۹۹۹"):
            self.assert_invalid(field.parse(text), "out_of_range")
        for text in (" 12", "12 ", "", "+", "-", "1 2", "+ 1", "1.5", "1_000", "1,000",
                     "1e2", "−1", "²", "Ⅳ", "9" * 65, "۱۲۳\u200b",
                     "/item 2", "item:2"):
            with self.subTest(text=text):
                self.assert_invalid(field.parse(text), "invalid_integer")

        trimmed = bt.FormField.integer(minimum=0, maximum=10, trim=True)
        self.assert_valid(trimmed.parse(" \t۰\n"), 0)
        self.assert_invalid(trimmed.parse(" -1 "), "out_of_range")
        self.assert_invalid(trimmed.parse("1 2"), "invalid_integer")
        largest = 10**64 - 1
        wide = bt.FormField.integer(minimum=-largest, maximum=largest)
        self.assert_valid(wide.parse("9" * 64), largest)
        self.assert_valid(wide.parse("-" + "9" * 64), -largest)

    def test_hard_input_bounds_and_neutral_invalid_results_precede_trim(self):
        class UnexpectedString(str):
            def strip(self):
                raise AssertionError("Should not invoke caller-supplied text methods")

        marker = "synthetic-private-input"
        fields = (
            bt.FormField.integer(minimum=0, maximum=10, trim=True),
            bt.FormField.text(min_length=0, trim=True),
            bt.FormField.choice(("", "sample"), trim=True),
        )
        for field in fields:
            self.assert_invalid(field.parse(None), "missing")
            for value in (False, 7, [], {"x": marker}, b"sample", UnexpectedString("sample")):
                with self.subTest(value_type=type(value)):
                    result = field.parse(value)
                    self.assert_invalid(result, "not_text")
                    self.assertNotIn(marker, repr(result))
            for value in (marker + "\ud800", "\udfff"):
                result = field.parse(value)
                self.assert_invalid(result, "invalid_unicode")
                self.assertNotIn(marker, repr(result))
            self.assert_invalid(field.parse(" " * 4097), "input_too_large")
            self.assert_invalid(field.parse("x" * 4097), "input_too_large")

    def test_text_length_is_codepoints_preserves_exact_input_unless_trimmed(self):
        plain = bt.FormField.text(min_length=0, max_length=4)
        self.assert_valid(plain.parse(""), "")
        self.assert_valid(plain.parse("  x "), "  x ")
        self.assert_valid(plain.parse("آب😊"), "آب😊")
        self.assert_invalid(plain.parse("12345"), "too_long")

        trim = bt.FormField.text(min_length=1, max_length=4, trim=True)
        self.assert_valid(trim.parse(" \tآب😊\n"), "آب😊")
        self.assert_invalid(trim.parse(" \t\n"), "too_short")
        self.assert_valid(bt.FormField.text(min_length=0, trim=True).parse(" "), "")
        self.assert_valid(bt.FormField.text().parse("😊" * 4096), "😊" * 4096)
        self.assert_invalid(bt.FormField.text().parse("😊" * 4097), "input_too_large")
        self.assert_invalid(bt.FormField.text().parse(""), "too_short")

    def test_exact_choice_detaches_configuration_and_preserves_empty(self):
        values = ["yes", "Yes", "بله", "", " spaced "]
        field = bt.FormField.choice(values)
        values[0] = "changed"
        values.append("new")
        for value in ("yes", "Yes", "بله", "", " spaced "):
            self.assert_valid(field.parse(value), value)
        for value in ("YES", "بله ", "changed", "new", "spaced", "synthetic-private-choice"):
            result = field.parse(value)
            self.assert_invalid(result, "not_a_choice")
            self.assertNotIn("synthetic-private-choice", repr(result))
        field_trim = bt.FormField.choice(("", "yes"), trim=True)
        self.assert_valid(field_trim.parse(" \t "), "")
        self.assert_valid(field_trim.parse(" yes\n"), "yes")

    def test_config_errors_are_neutral_and_distinct_from_user_invalid_result(self):
        class CustomChoices(list):
            pass

        private = "synthetic-private-config"
        invalid = (
            lambda: bt.FormField.integer(minimum=False, maximum=1),
            lambda: bt.FormField.integer(minimum=0, maximum=True),
            lambda: bt.FormField.integer(minimum="0", maximum=1),
            lambda: bt.FormField.integer(minimum=2, maximum=1),
            lambda: bt.FormField.integer(minimum=0, maximum=10**64),
            lambda: bt.FormField.integer(minimum=-(10**64), maximum=0),
            lambda: bt.FormField.integer(minimum=0, maximum=1, trim=private),
            lambda: bt.FormField.text(min_length=True),
            lambda: bt.FormField.text(max_length=False),
            lambda: bt.FormField.text(min_length=-1),
            lambda: bt.FormField.text(min_length=3, max_length=2),
            lambda: bt.FormField.text(max_length=4097),
            lambda: bt.FormField.text(trim=1),
            lambda: bt.FormField.choice([]),
            lambda: bt.FormField.choice("yes"),
            lambda: bt.FormField.choice({"yes", "no"}),
            lambda: bt.FormField.choice(CustomChoices(["yes"])),
            lambda: bt.FormField.choice([private, private]),
            lambda: bt.FormField.choice([private, False]),
            lambda: bt.FormField.choice([private + "\ud800"]),
            lambda: bt.FormField.choice([" " + private], trim=True),
            lambda: bt.FormField.choice(["yes"], trim=1),
            lambda: bt.FormField.choice(["x" * 4097]),
            lambda: bt.FormField.choice([str(n) for n in range(129)]),
            lambda: bt.FormField.choice([chr(0x1F600 + n) + "😊" * 4095 for n in range(33)]),
        )
        for index, make in enumerate(invalid):
            with self.subTest(case=index):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    make()
                self.assertNotIn(private, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

    def test_result_is_frozen_and_success_value_not_in_repr(self):
        private = "synthetic-private-input"
        field = bt.FormField.text()
        result = field.parse(private)
        self.assert_valid(result, private)
        self.assertNotIn(private, repr(result))
        with self.assertRaises(FrozenInstanceError):
            result.value = "changed"
        with self.assertRaises(FrozenInstanceError):
            result.reason = "not_text"
        choice = bt.FormField.choice([private])
        self.assertNotIn(private, repr(choice))
        with self.assertRaises(FrozenInstanceError):
            choice._choices = ("new",)
        with self.assertRaises(TypeError):
            bt.FormField()
        for value, reason in ((None, None), (True, None), (private, "not_text"),
                              (None, private)):
            with self.assertRaises(ValueError) as caught:
                bt.FormResult(value=value, reason=reason)
            self.assertNotIn(private, str(caught.exception))


class FormInputIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_message_handler_leaves_invalid_and_stale_state_unchanged(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        quantity = bt.FormField.integer(minimum=0, maximum=10, trim=True)
        state = app.state_for_ids(42, 7)
        await state.set("quantity", data={"item": 3})
        outcomes = []

        @app.on_message(bt.filters.text)
        async def handler(message):
            bound = app.state_for(message)
            result = quantity.parse(message.text)
            if not result.ok:
                outcomes.append(result.reason)
                return
            # The caller, not the parser, decides whether the current stage
            # still permits this input to change stored conversation data.
            changed = await bound.transition_merge("quantity", "confirmed", data={"quantity": result.value})
            outcomes.append(changed)

        await app.dispatch(event(1, "invalid"))
        self.assertEqual(await state.get(), bt.ConversationState("quantity", {"item": 3}))
        await app.dispatch(event(2, " ۰ "))
        self.assertEqual(await state.get(), bt.ConversationState("confirmed", {"item": 3, "quantity": 0}))
        await app.dispatch(event(3, "9"))
        self.assertEqual(await state.get(), bt.ConversationState("confirmed", {"item": 3, "quantity": 0}))
        self.assertEqual(outcomes, ["invalid_integer", True, False])
        self.assertFalse(bot.mock_calls)
