import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import AsyncMock, call, patch

import batoon as bt


class InlineKeyboardRouteReportTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def test_exact_group_fallback_and_noncallback_counts_without_payload(self):
        exact, group, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        self.app.callback("private:exact")(exact)
        self.app.callback_group("private")(group)
        self.app.on_callback(fallback)
        before = self.app.route_summary()
        keyboard = bt.InlineKeyboard(
            bt.InlineRow(bt.InlineButton.callback("private-label", "private:exact"),
                         bt.InlineButton.callback("duplicate", "private:exact"),
                         bt.InlineButton.callback("group", "private:group")),
            bt.InlineRow(bt.InlineButton.callback("unknown", "private-unknown"),
                         bt.InlineButton.link("link", "https://example.invalid/private")),
            bt.InlineRow(bt.InlineButton.copy_text("copy", "private-copy"),
                         bt.InlineButton.web_app("app", "https://example.invalid/app"),
                         bt.InlineButton.disabled("disabled")),
        )
        result = self.app.inspect_inline_keyboard(keyboard)
        self.assertEqual((result.exact, result.group, result.fallback, result.unhandled, result.noncallback, result.total),
                         (2, 1, 1, 0, 4, 8))
        issue, = result.issues
        self.assertEqual((issue.row, issue.column, issue.reason, issue.route), (2, 1, "unregistered", "fallback"))
        for private in ("private-label", "private-unknown", "private:exact", "private-copy", "example.invalid"):
            self.assertNotIn(private, repr(result))
        self.assertEqual(self.app.route_summary(), before)
        for handler in (exact, group, fallback):
            self.assertFalse(handler.mock_calls)
        self.assertFalse(self.bot.mock_calls)

    def test_unhandled_empty_and_report_detachment(self):
        keyboard = bt.InlineKeyboard(bt.InlineRow(bt.InlineButton.callback("a", "unknown")))
        old = self.app.inspect_inline_keyboard(keyboard)
        issue, = old.issues
        self.assertEqual((issue.row, issue.column, issue.reason, issue.route), (1, 1, "unregistered", None))
        self.assertEqual(old.unhandled, 1)
        self.app.callback("unknown")(AsyncMock())
        self.assertEqual(self.app.inspect_inline_keyboard(keyboard).exact, 1)
        keyboard.row(bt.InlineButton.callback("b", "unknown"))
        self.assertEqual(old.total, 1)
        self.assertEqual(old.unhandled, 1)
        self.assertEqual(self.app.inspect_inline_keyboard(bt.InlineKeyboard()).total, 0)
        with self.assertRaises(FrozenInstanceError):
            old.exact = 0
        with self.assertRaises(FrozenInstanceError):
            issue.row = 0
        for cls, result in ((bt.KeyboardRouteReport, old), (bt.KeyboardRouteIssue, issue)):
            with self.assertRaises(TypeError):
                cls()
            with self.assertRaises(TypeError):
                result.__init__()
            with self.assertRaises(TypeError):
                result.__setstate__([])

    def test_all_layout_validation_before_any_route_lookup(self):
        class CustomKeyboard(bt.InlineKeyboard):
            pass

        class CustomRow(bt.InlineRow):
            pass

        class CustomButton(bt.InlineButton):
            pass

        valid = bt.InlineButton.callback("button", "data")
        empty_row = object.__new__(bt.InlineRow)
        object.__setattr__(empty_row, "buttons", ())
        extra = bt.InlineButton.callback("button", "data")
        object.__setattr__(extra, "url", "https://example.invalid/private")
        invalid = bt.InlineButton.callback("button", "data")
        object.__setattr__(invalid, "callback_data", "PRIVATE\ud800")
        for keyboard in (CustomKeyboard(), bt.InlineKeyboard(CustomRow(valid)),
                         bt.InlineKeyboard(bt.InlineRow(CustomButton.callback("button", "data"))),
                         bt.InlineKeyboard(*[bt.InlineRow(valid)]*65), bt.InlineKeyboard(empty_row),
                         bt.InlineKeyboard(bt.InlineRow(valid, extra)),
                         bt.InlineKeyboard(bt.InlineRow(valid, invalid)),
                         bt.InlineKeyboard(bt.InlineRow(valid, object.__new__(bt.InlineButton)))):
            with patch.object(bt.Router, "explain_callback_route", side_effect=AssertionError("early lookup")):
                with self.assertRaises((ValueError, TypeError)) as caught:
                    self.app.inspect_inline_keyboard(keyboard)
                self.assertNotIn("PRIVATE", str(caught.exception))

    def test_class_level_explainer_override_and_issue_read_order(self):
        events = []

        class Explanation:
            @property
            def route(self):
                events.append("route")
                return "fallback"

            @property
            def reason(self):
                events.append("reason")
                return "invalid_data"

        keyboard = bt.InlineKeyboard(bt.InlineRow(bt.InlineButton.callback("a", "native")))
        with patch.object(bt.Router, "explain_callback_route", autospec=True, return_value=Explanation()) as explain:
            report = self.app.inspect_inline_keyboard(keyboard)
        explain.assert_called_once_with(self.app.router, "native")
        self.assertEqual(events, ["route", "route", "reason", "route"])
        self.assertEqual((report.fallback, report.issues[0].reason), (1, "invalid_data"))

    def test_native_fallback_captured_before_route_lookup(self):
        self.app.on_callback(AsyncMock())
        key = bt.InlineButton.callback("a", "missing")
        keyboard = bt.InlineKeyboard(bt.InlineRow(key, key))

        def lookup(router, data):
            self.assertEqual(data, "missing")
            router._callback = None
            return None, None

        with patch.object(bt.Router, "_callback_key_and_value", autospec=True, side_effect=lookup) as route_lookup:
            report = self.app.inspect_inline_keyboard(keyboard)
        self.assertEqual(route_lookup.call_args_list, [call(self.app.router, "missing")] * 2)
        self.assertEqual((report.fallback, report.unhandled), (1, 1))
        self.assertEqual([(issue.column, issue.route) for issue in report.issues],
                         [(1, "fallback"), (2, None)])

    def test_aggregate_bounds_and_custom_router_rejected(self):
        row = bt.InlineRow(bt.InlineButton.disabled("😀"*4096))
        self.assertEqual(self.app.inspect_inline_keyboard(bt.InlineKeyboard(*[row]*32)).total, 32)
        with self.assertRaises(ValueError):
            self.app.inspect_inline_keyboard(bt.InlineKeyboard(*[row]*33))
        small = bt.InlineRow(*[bt.InlineButton.disabled("x")]*4)
        self.assertEqual(self.app.inspect_inline_keyboard(bt.InlineKeyboard(*[small]*64)).total, 256)

        class CustomRouter(bt.Router):
            def explain_callback_route(self, data):
                raise AssertionError("custom route not invoked")

        with self.assertRaises(TypeError):
            CustomRouter().inspect_inline_keyboard(bt.InlineKeyboard())
