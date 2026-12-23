"""Deferred, offline fixtures for callback registration and route preview."""
import unittest
from enum import StrEnum
from unittest.mock import AsyncMock

import batoon as bt


def event(index, data):
    return {"update_id": index, "callback_query": {"id": f"fixture-{index}", "data": data}}


class CallbackRouteRegistrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def test_registration_enforces_utf8_byte_boundaries_and_never_echoes_bad_keys(self):
        app = bt.App(self.bot)
        handler = AsyncMock()
        exact_at_limit, group_at_limit = "ش" * 32, "ش" * 31
        app.callback(exact_at_limit)(handler)
        app.callback_group(group_at_limit)(handler)
        marker = "SYNTHETIC_PRIVATE_KEY"
        for value, error in (
            (True, TypeError), (None, TypeError), (marker + "\ud800", ValueError),
            (marker * 4, ValueError), ("ش" * 33, ValueError),
        ):
            with self.subTest(error=error), self.assertRaises(error) as caught:
                app.callback(value)
            self.assertNotIn(marker, str(caught.exception))
        for value in (marker + "\ud800", "ش" * 32, "x" * 63, marker + ":suffix"):
            with self.assertRaises(ValueError) as caught:
                app.callback_group(value)
            self.assertNotIn(marker, str(caught.exception))
        self.assertEqual(app.callback_route_for(exact_at_limit), "exact")
        self.assertEqual(app.callback_route_for(f"{group_at_limit}:1"), "group")
        self.assertIsNone(app.callback_route_for(f"{group_at_limit}:ش"))  # 65 bytes
        self.assertEqual(app.describe_routes().callbacks, bt.CallbackLane(1, False, group_count=1))
        handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_preview_and_dispatch_preserve_exact_group_fallback_priority(self):
        app = bt.App(self.bot)
        exact, group, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.callback("item:1")(exact)
        app.callback_group("item")(group)
        app.on_callback(fallback)
        cases = (
            ("item:1", "exact"),
            ("item:2", "group"),
            ("item:3:details", "group"),
            ("item: ", "group"),
            ("item:", "fallback"),
            ("Item:2", "fallback"),
            ("item:" + "ش" * 30, "fallback"),  # 65 bytes
            ("item:\ud800", "fallback"),
            ("", "fallback"),
            (None, "fallback"),
        )
        for data, route in cases:
            self.assertEqual(app.callback_route_for(data), route)
        for handler in (exact, group, fallback):
            handler.assert_not_called()
        for index, (data, _) in enumerate(cases, 1):
            await app.dispatch(event(index, data))
        exact.assert_awaited_once()
        self.assertEqual([call.args[1] for call in group.await_args_list], ["2", "3:details", " "])
        self.assertEqual([call.args[0].data for call in fallback.await_args_list],
                         [data for data, route in cases if route == "fallback"])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_legacy_empty_exact_key_is_distinct_from_missing_data(self):
        router = bt.Router()
        handler = AsyncMock()
        router.callback("")(handler)
        self.assertEqual(router.callback_route_for(""), "exact")
        self.assertIsNone(router.callback_route_for(None))
        await router.dispatch(self.bot, event(1, None))
        await router.dispatch(self.bot, event(2, ""))
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].data, "")
        with self.assertRaises(ValueError):
            bt.InlineButton.callback("عنوان", "")

    async def test_exact_string_enums_still_work_with_both_raw_and_enum_values(self):
        class Keys(StrEnum):
            ITEM = "item:1"

        app = bt.App(self.bot)
        handler = AsyncMock()
        app.callback(Keys.ITEM)(handler)
        self.assertEqual(app.callback_route_for("item:1"), "exact")
        self.assertEqual(app.callback_route_for(Keys.ITEM), "exact")
        await app.dispatch(event(1, Keys.ITEM))
        await app.dispatch(event(2, "item:1"))
        self.assertEqual(handler.await_count, 2)

    def test_invalid_handler_cannot_replace_existing_route(self):
        app = bt.App(self.bot)
        handler = AsyncMock()
        app.callback("item:1")(handler)
        app.callback_group("item")(handler)
        app.on_callback(handler)
        for register in (app.callback("item:1"), app.callback_group("item"), app.on_callback):
            with self.assertRaises(TypeError):
                register(None)
        with self.assertRaises(TypeError):
            app.callback_route_for(["item:1"])
        self.assertEqual(app.callback_route_for("item:1"), "exact")
        self.assertEqual(app.callback_route_for("item:2"), "group")
        self.assertEqual(app.callback_route_for(None), "fallback")
        handler.assert_not_called()
