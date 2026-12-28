"""Opt-in Persian label filters: strict schema, real predicates and preview parity."""
from dataclasses import replace
from functools import partial
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def document(op, **fields):
    return {"schema_version": 1, "filter": {"op": op, **fields}}


FACTORIES = (
    ("persian_text_exact", bt.FilterSpec.persian_text_exact, bt.filters.persian_text, "text"),
    ("persian_caption_exact", bt.FilterSpec.persian_caption_exact, bt.filters.persian_caption, "caption"),
)


class HostileString(str):
    def __len__(self):
        raise AssertionError("Do not evaluate custom length.")

    def encode(self, *args, **kwargs):
        raise AssertionError("Do not encode custom strings.")


class PersianLabelSpecTests(unittest.TestCase):
    def test_strict_schema_round_trip_preserves_configured_letters_and_original_json(self):
        for op, make, _, _ in FACTORIES:
            value = " كد پيگيري "
            raw = document(op, value=value)
            spec = bt.FilterSpec.from_dict(raw)
            self.assertEqual(make(value), spec)
            self.assertEqual(spec.to_dict(), document(op, value=value))
            self.assertEqual(bt.FilterSpec.from_json(spec.to_json()), spec)
            self.assertNotIn(value, repr(spec))
            raw["filter"]["value"] = "mutated"
            spec.to_dict()["filter"]["value"] = "modified"
            self.assertEqual(spec.to_dict(), document(op, value=value))
        for name in ("text_exact", "caption_exact"):
            old = ('{"schema_version":1,"filter":{"op":"' + name
                   + '","value":"كد","ignore_case":false}}')
            self.assertEqual(bt.FilterSpec.from_json(old).to_json(), old)

    def test_no_casefold_switch_blank_value_or_unknown_fields(self):
        for op, make, _, _ in FACTORIES:
            for bad in ("", "x" * 513, "SECRET\ud800", None, True, 12, HostileString("x")):
                with self.subTest(op=op, case=type(bad)), self.assertRaises(ValueError) as caught:
                    make(bad)
                self.assertNotIn("SECRET", str(caught.exception))
            self.assertEqual(make(" ").to_dict(), document(op, value=" "))
            self.assertEqual(make("😀" * 512).to_dict(), document(op, value="😀" * 512))
            for bad in (document(op), document(op, value="x", ignore_case=False),
                        document(op, value="x", ignore_case=True), document(op, value="x", extra="SECRET")):
                with self.assertRaises(ValueError) as caught:
                    bt.FilterSpec.from_dict(bad)
                self.assertNotIn("SECRET", str(caught.exception))
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_json(
                    '{"schema_version":1,"filter":{"op":"' + op + '","value":"x","value":"y"}}',
                )

    def test_native_and_serializable_filters_use_only_the_two_explicit_equivalences(self):
        alternatives = ("کتاب خوبی", "كتاب خوبي", "كتاب خوبی", "کتاب خوبي")
        for _, make, native, source in FACTORIES:
            other = "caption" if source == "text" else "text"
            for wanted in alternatives:
                compiled = make(wanted).compile()
                predicate = native(wanted)
                for actual in (*alternatives, "کتاب بدی", " کتاب خوبی", "کتاب خوبی ", "کتاب خوبى",
                               "کتاب خوبي\u200c", "", "پرچم كتاب خوبي", None, False, 4,
                               "SECRET\ud800", HostileString(wanted), "x" * 4097):
                    message = SimpleNamespace(**{source: actual, other: wanted})
                    with self.subTest(source=source, wanted=wanted, actual=type(actual)):
                        expected = type(actual) is str and actual in alternatives
                        self.assertEqual(compiled.matches(message), expected)
                        self.assertEqual(predicate.matches(message), expected)
                self.assertFalse(compiled.matches(SimpleNamespace(**{source: None, other: wanted})))

    def test_native_caption_inputs_and_other_unicode_distinctions(self):
        f = bt.filters
        for bad in (None, False, 4, HostileString("کد")):
            with self.assertRaises(TypeError):
                f.persian_caption(bad)
        for bad in ("SECRET\ud800", "x" * 4097):
            with self.assertRaises(ValueError) as caught:
                f.persian_caption(bad)
            self.assertNotIn("SECRET", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        comparisons = (
            ("کد۱۲", "كد12"), ("کد۱۲", "كد١٢"), ("Hello کد", "hello كد"),
            ("می‌روم", "ميروم"), ("كتابي", "کتابى"), ("کد!", "كد؟"), ("کد", "كَد"),
            ("Café", "Cafe\u0301"), ("کد", " كد"), ("کد", "كد "),
        )
        for first, second in comparisons:
            for wanted, actual in ((first, second), (second, first)):
                self.assertFalse(f.persian_caption(wanted).matches(SimpleNamespace(caption=actual)))
        self.assertTrue(f.persian_caption("").matches(SimpleNamespace(caption="")))
        self.assertFalse(f.persian_caption("").matches(SimpleNamespace(caption=None)))
        self.assertTrue(f.persian_caption("ک" * 4096).matches(SimpleNamespace(caption="ك" * 4096)))
        self.assertFalse(f.persian_caption("ک" * 4096).matches(SimpleNamespace(caption="ك" * 4097)))
        self.assertFalse(f.caption("کد").matches(SimpleNamespace(caption="كد")))
        self.assertFalse(f.text("کد").matches(SimpleNamespace(text="كد")))

    def test_typed_caption_and_text_overrides_respected_without_wire_reconstruction(self):
        class CustomMessage(bt.Message):
            @property
            def caption(self):
                return "كد"

        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 1, "chat": {"id": 2}, "text": "wire", "caption": "wire"}
        original = bt.Message.from_dict(bot, raw)
        custom = CustomMessage.from_dict(bot, raw)
        changed = replace(custom, text="پيگيري")
        self.assertTrue(bt.FilterSpec.persian_caption_exact("کد").compile().matches(custom))
        self.assertTrue(bt.filters.persian_caption("کد").matches(changed))
        self.assertFalse(bt.filters.persian_caption("کد").matches(original))
        self.assertTrue(bt.FilterSpec.persian_text_exact("پیگیری").compile().matches(changed))
        self.assertFalse(bt.FilterSpec.persian_text_exact("پیگیری").compile().matches(custom))
        self.assertEqual(changed.raw["caption"], "wire")
        self.assertEqual(changed.raw["text"], "wire")
        self.assertEqual(bot.mock_calls, [])

    def test_workflow_uses_independent_caption_and_text_fields_and_reports_positions(self):
        action1, action2 = bt.ActionSpec.reply_text("receipt"), bt.ActionSpec.reply_text("ordinary")
        spec = bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.persian_caption_exact("کد پیگیری"), action1),
            (bt.FilterSpec.persian_text_exact("کد پیگیری"), action2),
        )
        restored = bt.WorkflowSpec.from_json(spec.to_json())
        caption = {"text": None, "chat_type": "private", "caption": "كد پيگيري"}
        ordinary = {"text": "كد پيگيري", "chat_type": "private"}
        both = {**caption, "text": "كد پيگيري"}
        unmatched = {"text": "SECRET", "chat_type": "private", "caption": "wrong"}
        no_media_inference = {**caption, "media_types": []}
        for fixture, want in ((caption, (1,)), (ordinary, (2,)), (both, (1, 2)),
                              (unmatched, ()), (no_media_inference, (1,))):
            self.assertEqual(restored.matching_rules(fixture), want)
            self.assertEqual(restored.preview(fixture)["matched_rule"], want[0] if want else None)
        report = restored.check_cases((caption, 1, action1), (ordinary, 2, action2), (unmatched, None, None))
        self.assertTrue(report.ok)
        self.assertNotIn("SECRET", repr(report))


class PersianCaptionRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_route_composition_and_fallback_unchanged(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        exact, localized, normal = AsyncMock(), AsyncMock(), AsyncMock()
        app.on_message(bt.filters.caption("کد"))(exact)
        router = bt.Router()
        router.on_message(bt.filters.private & bt.FilterSpec.persian_caption_exact("کد").compile())(localized)
        app.include_router(router)
        app.on_message(normal)
        for index, (text, caption, kind) in enumerate((
            (None, "کد", "private"), (None, "كد", "private"),
            ("کد", None, "private"), (None, "كد", "group"), (None, "كَد", "private"),
        ), 1):
            raw = {"message_id": 7, "chat": {"id": 42, "type": kind}}
            if text is not None:
                raw["text"] = text
            if caption is not None:
                raw["caption"] = caption
            await app.dispatch({"update_id": index, "message": raw})
        exact.assert_awaited_once()
        localized.assert_awaited_once()
        self.assertEqual(normal.await_count, 3)
        self.assertEqual(bot.mock_calls, [])

    async def test_uncalled_native_factory_and_partial_do_not_replace_fallback(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        normal, edited = AsyncMock(), AsyncMock()
        app.on_message(normal)
        app.on_edited_message(edited)
        before = app.describe_routes()
        for factory in (bt.filters.persian_caption, partial(bt.filters.persian_caption, "کد")):
            for registration in (
                app.on_message, app.on_edited_message,
                app.on_message(bt.filters.text), app.command("help"),
            ):
                with self.assertRaisesRegex(TypeError, "Call it first"):
                    registration(factory)
        self.assertEqual(app.describe_routes(), before)
        event = bt.Message(7, bt.Chat(42, "private"), None, {"caption": "كد"}, bot)
        await app.dispatch(bt.Update(1, event, {}))
        await app.dispatch(bt.Update(2, None, {}, edited_message=event))
        normal.assert_awaited_once()
        edited.assert_awaited_once()
        self.assertEqual(bot.mock_calls, [])
