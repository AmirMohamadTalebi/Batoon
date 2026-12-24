"""Deferred offline regression coverage for aggregate ordinary form validation."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def fields():
    return {
        "quantity": bt.FormField.integer(minimum=0, maximum=9, trim=True),
        "description": bt.FormField.text(min_length=0, max_length=50),
        "choice": bt.FormField.choice(("yes", "no", "")),
    }


class FormSchemaTests(unittest.TestCase):
    def test_all_valid_returns_typed_values_in_configured_order_and_detaches(self):
        configured = fields()
        original_quantity = configured["quantity"]
        schema = bt.FormSchema(configured)
        values = {"choice": "", "description": "", "quantity": " ۰ "}
        result = schema.validate(values)
        self.assertIsInstance(result, bt.FormSchemaResult)
        self.assertTrue(result.ok)
        self.assertEqual(list(result.results), ["quantity", "description", "choice"])
        self.assertEqual(list(result.values), ["quantity", "description", "choice"])
        self.assertEqual(result.values, {"quantity": 0, "description": "", "choice": ""})
        self.assertEqual(result.missing_keys, ())
        self.assertEqual(result.invalid_keys, ())
        self.assertEqual(result.unknown_keys, ())
        self.assertTrue(all(item.ok for item in result.results.values()))

        # Even bypassing the original frozen field's guard cannot alter the
        # detached schema rules.
        object.__setattr__(original_quantity, "_minimum", 8)
        configured["quantity"] = bt.FormField.text()
        configured.pop("description")
        configured["new"] = bt.FormField.text()
        values["quantity"] = "2"
        self.assertEqual(result.values["quantity"], 0)
        self.assertEqual(schema.validate(values).values,
                         {"quantity": 2, "description": "", "choice": ""})
        returned_values = result.values
        returned_values["quantity"] = 99
        returned_results = result.results
        returned_results.clear()
        self.assertEqual(result.values["quantity"], 0)
        self.assertEqual(list(result.results), ["quantity", "description", "choice"])
        with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
            result.missing_keys = ("new",)

    def test_required_absence_supplied_invalid_and_unknown_are_distinct(self):
        schema = bt.FormSchema({
            "missing_first": bt.FormField.text(),
            "present_bad": bt.FormField.integer(minimum=0, maximum=9),
            "missing_last": bt.FormField.choice(("yes", "no")),
            "valid": bt.FormField.text(min_length=0),
            "present_none": bt.FormField.text(),
        })
        result = schema.validate({
            "unknown_second": object(),
            "valid": "",
            "present_none": None,
            "present_bad": "10",
            "unknown_first": 10**10000,
        })
        self.assertFalse(result.ok)
        self.assertEqual(result.missing_keys, ("missing_first", "missing_last"))
        self.assertEqual(result.invalid_keys, ("present_bad", "present_none"))
        self.assertEqual(result.unknown_keys, ("unknown_second", "unknown_first"))
        self.assertEqual(list(result.results), ["present_bad", "valid", "present_none"])
        self.assertEqual(result.results["present_bad"].reason, "out_of_range")
        self.assertEqual(result.results["present_none"].reason, "missing")
        self.assertTrue(result.results["valid"].ok)
        self.assertEqual(result.results["valid"].value, "")
        with self.assertRaises(ValueError):
            result.values

    def test_unknown_values_not_interpreted_and_invalid_does_not_skip_known_fields(self):
        private = "synthetic-private-value"

        class ExplosiveValue:
            def __repr__(self):
                raise AssertionError("Raw unknown value need not be represented")

            def __str__(self):
                raise AssertionError("Raw unknown value need not be converted")

            def __iter__(self):
                raise AssertionError("Raw unknown value need not be iterated")

            def __bool__(self):
                raise AssertionError("Raw unknown value need not be tested")

        schema = bt.FormSchema({
            "first": bt.FormField.integer(minimum=0, maximum=10),
            "second": bt.FormField.text(min_length=0),
            "third": bt.FormField.choice(("yes", "no")),
        })
        result = schema.validate({
            "synthetic-private-unknown-key": ExplosiveValue(),
            "third": ExplosiveValue(),
            "second": private,
            "first": "bad",
        })
        self.assertFalse(result.ok)
        self.assertEqual(result.invalid_keys, ("first", "third"))
        self.assertEqual(result.unknown_keys, ("synthetic-private-unknown-key",))
        self.assertEqual(result.results["first"].reason, "invalid_integer")
        self.assertEqual(result.results["third"].reason, "not_text")
        self.assertEqual(result.results["second"].value, private)
        for marker in (private, "synthetic-private-unknown-key", "second", "third"):
            self.assertNotIn(marker, repr(result))
        with self.assertRaises(ValueError) as caught:
            result.values
        self.assertNotIn(private, str(caught.exception))
        self.assertNotIn("synthetic-private-unknown-key", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_config_keys_exact_case_sensitive_and_utf8_bounded(self):
        field = bt.FormField.text(min_length=0)
        schema = bt.FormSchema({"Key": field, "key": field, "آ" * 64: field})
        result = schema.validate({"key": "yes", "Key": "upper", "آ" * 64: ""})
        self.assertTrue(result.ok)
        self.assertEqual(result.values, {"Key": "upper", "key": "yes", "آ" * 64: ""})
        extra = schema.validate({"KEY": "yes"})
        self.assertFalse(extra.ok)
        self.assertEqual(extra.missing_keys, ("Key", "key", "آ" * 64))
        self.assertEqual(extra.unknown_keys, ("KEY",))

    def test_invalid_config_and_bounds_raise_neutral_programmer_errors(self):
        class CustomDict(dict):
            pass

        private = "synthetic-private-config"
        field = bt.FormField.text()
        large_choice = bt.FormField.choice([chr(0x1F600 + i) + "😊" * 4095 for i in range(32)])
        invalid = (
            lambda: bt.FormSchema({}),
            lambda: bt.FormSchema(CustomDict({"field": field})),
            lambda: bt.FormSchema({"field": bt.FormField}),
            lambda: bt.FormSchema({"field": object.__new__(bt.FormField)}),
            lambda: bt.FormSchema({"field": None}),
            lambda: bt.FormSchema({"field": private}),
            lambda: bt.FormSchema({True: field}),
            lambda: bt.FormSchema({" ": field}),
            lambda: bt.FormSchema({private + "\ud800": field}),
            lambda: bt.FormSchema({private + "\n": field}),
            lambda: bt.FormSchema({private + "\x7f": field}),
            lambda: bt.FormSchema({"آ" * 65: field}),
            lambda: bt.FormSchema({str(i): field for i in range(33)}),
            # One field's choices fit their own separate budget but including
            # the field name exceeds the entire schema's config budget.
            lambda: bt.FormSchema({"large": large_choice}),
        )
        for index, make in enumerate(invalid):
            with self.subTest(case=index):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    make()
                self.assertNotIn(private, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)

        maximum = bt.FormSchema({str(i): field for i in range(32)})
        self.assertTrue(maximum.validate({str(i): "x" for i in range(32)}).ok)

    def test_aggregate_raw_utf8_limit_before_any_field_parse(self):
        field = bt.FormField.text()
        schema = bt.FormSchema({str(i): field for i in range(9)})
        values = {str(i): "😊" * 4096 for i in range(9)}
        with patch.object(bt.FormField, "parse", side_effect=AssertionError(
            "Must preflight aggregate before parsing",
        )) as parse:
            with self.assertRaises(ValueError) as caught:
                schema.validate(values)
            parse.assert_not_called()
        self.assertNotIn("😊", str(caught.exception))
        near_boundary = bt.FormSchema({str(i): field for i in range(8)})
        self.assertTrue(near_boundary.validate({str(i): "😊" * 4095 for i in range(8)}).ok)
        with self.assertRaises(ValueError):
            near_boundary.validate({str(i): "😊" * 4096 for i in range(8)})

        schema = bt.FormSchema({"a": field, "b": field, "c": field})
        result = schema.validate({"a": "x" * 4097, "b": "private\ud800", "c": "valid",
                                  "unknown": "y" * (1024 * 1024)})
        self.assertFalse(result.ok)
        self.assertEqual(result.invalid_keys, ("a", "b"))
        self.assertEqual(result.results["a"].reason, "input_too_large")
        self.assertEqual(result.results["b"].reason, "invalid_unicode")
        self.assertEqual(result.results["c"].value, "valid")
        self.assertEqual(result.unknown_keys, ("unknown",))

    def test_colliding_untrusted_dict_key_never_runs_custom_equality_during_validation(self):
        class Collision:
            enabled = False
            calls = 0

            def __hash__(self):
                return hash("known")

            def __eq__(self, other):
                self.calls += 1
                if self.enabled:
                    raise AssertionError("Untrusted dictionary key equality must not be evaluated")
                return False

        schema = bt.FormSchema({"known": bt.FormField.text()})
        first = Collision()
        supplied_first = {first: "synthetic-private-value", "known": "valid"}
        # Also leave a deleted collision's earlier lookup slot available for
        # the later-inserted malformed key. The valid key is now visited first
        # in insertion order, but a fresh dictionary lookup could still
        # encounter the malformed colliding key during hash-table probing.
        filler, later = Collision(), Collision()
        supplied_later = {filler: "removed", "known": "valid"}
        del supplied_later[filler]
        supplied_later[later] = "synthetic-private-value"
        for collision, supplied in ((first, supplied_first), (later, supplied_later)):
            collision.calls = 0
            collision.enabled = True
            with self.assertRaises(TypeError) as caught:
                schema.validate(supplied)
            self.assertEqual(collision.calls, 0)
            self.assertNotIn("synthetic-private-value", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)

    def test_malformed_input_mapping_or_keys_fail_neutrally_before_schema_use(self):
        class CustomDict(dict):
            pass

        private = "synthetic-private-input"
        schema = bt.FormSchema({"a": bt.FormField.text()})
        cases = (
            None, [],
            CustomDict({"a": "x"}),
            {"a": "x", private + "\ud800": "x"},
            {"a": "x", private + "\n": "x"},
            {"a": "x", " ": "x"},
            {"a": "x", 7: "x"},
            {"a": "x", "آ" * 65: "x"},
            {str(i): "x" for i in range(65)},
        )
        for index, supplied in enumerate(cases):
            with self.subTest(case=index):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    schema.validate(supplied)
                self.assertNotIn(private, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        maximum = schema.validate({str(i): "x" for i in range(64)})
        self.assertFalse(maximum.ok)
        self.assertEqual(len(maximum.unknown_keys), 64)


class FormSchemaIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_caller_requires_all_valid_then_guarded_state_transition(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        state = app.state_for_ids(42, 7)
        await state.set("confirm", data={"item": 3})
        schema = bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=0, maximum=10),
            "note": bt.FormField.text(min_length=0),
        })

        async def submit(raw_values):
            result = schema.validate(raw_values)
            if not result.ok:
                return False
            # Persistence and stage checking belong to the caller.
            return await state.transition_merge("confirm", "complete", data={**result.values})

        self.assertFalse(await submit({"quantity": "bad", "note": ""}))
        self.assertFalse(await submit({"quantity": "0"}))
        self.assertFalse(await submit({"quantity": "0", "note": "", "extra": object()}))
        self.assertEqual(await state.get(), bt.ConversationState("confirm", {"item": 3}))
        self.assertTrue(await submit({"quantity": "۰", "note": ""}))
        self.assertEqual(await state.get(), bt.ConversationState("complete", {"item": 3, "quantity": 0, "note": ""}))
        self.assertFalse(await submit({"quantity": "9", "note": "new"}))
        self.assertEqual(await state.get(), bt.ConversationState("complete", {"item": 3, "quantity": 0, "note": ""}))
        self.assertFalse(bot.mock_calls)
