"""Deferred offline regressions for literal Mini App data routing."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def event(data_field=None, *, edited=False, **fields):
    body = {"message_id": 41, "chat": {"id": 82, "type": "private"},
            "web_app_data": data_field, **fields}
    return {"update_id": 17, "edited_message" if edited else "message": body}


class WebAppDataFilterPatternTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, field=None, **extra):
        return bt.Message.from_dict(self.bot, event(field, **extra)["message"])

    def test_exact_unicode_empty_and_presence_semantics(self):
        f = bt.filters
        for data in ("preview", "", "  ", "پیش‌نمایش 😀", "مرحله:۱", "مرحله:١"):
            raw = {"data": data}
            msg = self.message(raw)
            self.assertTrue(f.web_app_data.matches(msg))
            self.assertTrue(f.web_app_data().matches(msg))
            self.assertTrue(f.web_app_data(data).matches(msg))
            self.assertFalse(f.web_app_data(data + " ").matches(msg))
            self.assertEqual(msg.web_app_data.data, data)
            self.assertIs(msg.raw["web_app_data"], raw)
        self.assertFalse(f.web_app_data("مرحله:۱").matches(self.message({"data": "مرحله:١"})))
        self.assertFalse(f.web_app_data("preview").matches(self.message({"data": "Preview"})))
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_or_missing_data_never_guessed_from_message_text(self):
        f = bt.filters
        for malformed in (None, {}, [], "preview", {"data": None}, {"data": 3},
                          {"data": {"mode": "preview"}}, {"data": "PRIVATE-MARKER\ud800"}):
            msg = self.message(malformed, text="preview", caption="preview")
            self.assertFalse(f.web_app_data.matches(msg))
            self.assertFalse(f.web_app_data().matches(msg))
            self.assertFalse(f.web_app_data("preview").matches(msg))
        raw = {"data": '{"mode":"preview"}'}
        msg = self.message(raw)
        self.assertFalse(f.web_app_data("preview").matches(msg))
        self.assertTrue(f.web_app_data('{"mode":"preview"}').matches(msg))
        self.assertIs(msg.raw["web_app_data"], raw)

    def test_explicit_patterns_and_casefold_match_same_field(self):
        f = bt.filters
        msg = self.message({"data": "Straße:PREVIEW!"}, text="not relevant")
        self.assertTrue(f.web_app_data("STRASSE:preview!", ignore_case=True).matches(msg))
        self.assertTrue(f.web_app_data(starts_with="strasse:", contains="preview",
                                      ends_with="!", ignore_case=True).matches(msg))
        self.assertFalse(f.web_app_data(starts_with="strasse:", contains="Preview").matches(msg))
        self.assertFalse(f.web_app_data(starts_with="Straße:", ends_with="?").matches(msg))
        self.assertFalse(f.web_app_data(contains="not relevant").matches(msg))
        for kwarg, value in (("value", 1), ("contains", []), ("starts_with", True),
                             ("ends_with", object()), ("ignore_case", "true")):
            with self.assertRaises(TypeError):
                f.web_app_data(**{kwarg: value})

    def test_custom_accessor_presence_unchanged_and_configured_getter_once(self):
        counts = []

        class CustomMessage(bt.Message):
            @property
            def web_app_data(self):
                counts.append("access")
                return bt.WebAppData("preview")

        class OpaqueMessage(bt.Message):
            @property
            def web_app_data(self):
                counts.append("opaque")
                return object()  # legacy presence accessor contract only

        typed = CustomMessage(41, bt.Chat(82), None, {}, self.bot)
        self.assertTrue(bt.filters.web_app_data("preview", contains="view").matches(typed))
        self.assertEqual(counts, ["access"])
        opaque = OpaqueMessage(41, bt.Chat(82), None, {}, self.bot)
        self.assertTrue(bt.filters.web_app_data.matches(opaque))
        self.assertFalse(bt.filters.web_app_data("preview").matches(opaque))
        self.assertEqual(counts, ["access", "opaque", "opaque"])

    async def test_literal_choices_route_and_other_data_falls_back_edited_separate(self):
        f = bt.filters
        preview, submit, other, fallback, edited = (AsyncMock() for _ in range(5))
        self.app.on_message(f.private & f.web_app_data("preview"))(preview)
        self.app.on_message(f.web_app_data("submit"))(submit)
        self.app.on_message(f.web_app_data)(other)
        self.app.on_message(fallback)
        self.app.on_edited_message(f.web_app_data("preview"))(edited)
        for payload in (
            event({"data": "preview"}),
            event({"data": "submit"}),
            event({"data": "unknown"}),
            event(None, text="preview"),
            event({"data": "preview"}, edited=True),
        ):
            await self.app.dispatch(payload)
        for handler in (preview, submit, other, fallback, edited):
            handler.assert_awaited_once()
        self.assertEqual(preview.await_args.args[0].web_app_data.data, "preview")
        self.assertEqual(edited.await_args.args[0].web_app_data.data, "preview")
        self.assertEqual(self.bot.mock_calls, [])

    def test_callable_stock_filter_still_rejected_as_callback_handler(self):
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(bt.filters.web_app_data)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.callback("choice")(bt.filters.web_app_data)
        self.assertEqual(self.app.route_summary().route_count, 0)


if __name__ == "__main__":
    unittest.main()
