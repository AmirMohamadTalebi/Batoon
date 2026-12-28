"""Deferred native typed callback dispatch identity/data fixtures."""
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TypedCallbackReportedFieldsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        def forbidden(request):
            self.fail("Dispatch fixture must not call a live service.")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (bt.Bot("synthetic", http_client=self.http),
                     bt.Bot("1:synthetic", platform="telegram", http_client=self.http))

    def app(self, bot, router=None):
        app = bt.App(bot, router=router)
        exact, group, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("topic:exact")(exact)
        app.callback_group("topic")(group)
        app.on_callback(fallback)
        return app, (exact, group, fallback)

    async def test_native_mismatch_both_sources_and_route_kinds(self):
        for bot in self.bots:
            app, handlers = self.app(bot)
            for typed_data in ("topic:exact", "topic:group", "unmatched", None):
                event = app.parse_update({"update_id": 1,
                    "callback_query": {"id": "fixture", "data": "original"}})
                changed = replace(event, callback_query=replace(event.callback_query, data=typed_data))
                # Both raw sources share the original reported mapping here.
                with self.assertRaisesRegex(ValueError, "inconsistent reported fields"):
                    await app.dispatch(changed)
                # Isolate each source; neither can silently override the other.
                for raw, outer in (({"data": "original"}, {}),
                                   ({"id": "fixture", "data": typed_data},
                                    {"callback_query": {"id": "fixture", "data": "original"}}),
                                   ({"id": "other", "data": typed_data}, {}),
                                   ({"id": "fixture", "data": typed_data},
                                    {"callback_query": {"id": "other", "data": typed_data}})):
                    callback = bt.CallbackQuery("fixture", typed_data, raw, bot)
                    with self.assertRaisesRegex(ValueError, "inconsistent reported fields"):
                        await app.dispatch(bt.Update(1, None, outer, callback))
                self.assertEqual(event.raw["callback_query"], {"id": "fixture", "data": "original"})
            for h in handlers:
                h.assert_not_awaited()

    async def test_valid_copies_omissions_null_and_raw_dispatch(self):
        for bot in self.bots:
            app, (exact, group, fallback) = self.app(bot)
            for data, handler in (("topic:exact", exact), ("topic:group", group), (None, fallback)):
                for raw, outer in (({}, {}), ({"data": data}, {"callback_query": None}),
                                   ({"id": "fixture", "data": data},
                                    {"callback_query": {"id": "fixture", "data": data}})):
                    callback = bt.CallbackQuery("fixture", data, raw, bot)
                    await app.dispatch(bt.Update(1, None, outer, callback))
                    if handler is group:
                        handler.assert_awaited_once_with(callback, "group")
                    else:
                        handler.assert_awaited_once_with(callback)
                    for h in (exact, group, fallback):
                        h.reset_mock()
                raw_update = {"update_id": 2, "callback_query": {"id": "fixture", "data": data}}
                before = {"update_id": 2, "callback_query": dict(raw_update["callback_query"])}
                await app.dispatch(raw_update)
                handler.assert_awaited_once()
                self.assertEqual(raw_update, before)
                for h in (exact, group, fallback):
                    h.reset_mock()
            # Preserve the historical manual empty typed ID with no raw ID.
            callback = bt.CallbackQuery("", "topic:exact", {}, bot)
            await app.dispatch(bt.Update(3, None, {}, callback))
            exact.assert_awaited_once_with(callback)

    async def test_explicit_malformed_metadata_and_shape_precedence(self):
        class Poison:
            def __eq__(self, _): raise AssertionError("not a built-in value")
            def __ne__(self, _): raise AssertionError("not a built-in value")
        class Text(str):
            def __eq__(self, _): raise AssertionError("not a built-in value")
            def __ne__(self, _): raise AssertionError("not a built-in value")
        for bot in self.bots:
            app, handlers = self.app(bot)
            for field, malformed in (("id", None), ("id", True), ("id", Text("fixture")),
                                     ("data", None), ("data", 4), ("data", Poison()),
                                     ("data", Text("topic:exact"))):
                callback = bt.CallbackQuery("fixture", "topic:exact", {field: malformed}, bot)
                with self.assertRaisesRegex(ValueError, "inconsistent reported fields"):
                    await app.dispatch(bt.Update(1, None, {}, callback))
            callback = bt.CallbackQuery("fixture", "topic:exact", {"data": "original"}, bot)
            with self.assertRaisesRegex(ValueError, "^Cannot dispatch an invalid callback query"):
                await app.dispatch(bt.Update(1, None, {"callback_query": {}}, callback))
            for h in handlers:
                h.assert_not_awaited()

    async def test_custom_boundaries_keep_legacy_behavior(self):
        class CustomRouter(bt.Router): pass
        class CustomBot(bt.Bot): pass
        class CustomUpdate(bt.Update): pass
        class CustomCallback(bt.CallbackQuery): pass
        class CustomRaw(dict): pass
        class CustomText(str): pass
        native = self.bots[0]
        custom_bot = CustomBot("synthetic", http_client=self.http)
        mock_bot = AsyncMock(spec=bt.Bot)
        for bot, router, update_type, callback_type, raw_type, outer_type, data_type in (
            (native, CustomRouter(), bt.Update, bt.CallbackQuery, dict, dict, str),
            (custom_bot, None, bt.Update, bt.CallbackQuery, dict, dict, str),
            (mock_bot, None, bt.Update, bt.CallbackQuery, dict, dict, str),
            (native, None, CustomUpdate, bt.CallbackQuery, dict, dict, str),
            (native, None, bt.Update, CustomCallback, dict, dict, str),
            (native, None, bt.Update, bt.CallbackQuery, CustomRaw, dict, str),
            (native, None, bt.Update, bt.CallbackQuery, dict, CustomRaw, str),
            (native, None, bt.Update, bt.CallbackQuery, dict, dict, CustomText),
        ):
            app, (exact, group, fallback) = self.app(bot, router=router)
            callback = callback_type("fixture", data_type("topic:exact"), raw_type(data="original"), bot)
            await app.dispatch(update_type(1, None, outer_type(), callback))
            exact.assert_awaited_once_with(callback)
            group.assert_not_awaited()
            fallback.assert_not_awaited()
        self.assertFalse(mock_bot.mock_calls)
