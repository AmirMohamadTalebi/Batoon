"""Deferred offline fixtures for grouped callback button payloads."""
import unittest
from enum import StrEnum
from unittest.mock import AsyncMock

import batoon as bt
from batoon.keyboard import callback_int, callback_value


class GroupedCallbackPayloadTests(unittest.IsolatedAsyncioTestCase):
    def test_numeric_and_literal_values_keep_the_established_wire_format(self):
        class Options(StrEnum):
            BLUE = "17:blue"

        for value, expected in ((17, "17"), (0, "0"), (-1, "-1"), ("01", "01"),
                                (" 17:blue ", " 17:blue "), (Options.BLUE, "17:blue")):
            with self.subTest(value=value):
                button = bt.InlineButton.callback_group("دفتر", "catalog", value, style="primary")
                self.assertEqual(button.to_dict(), {
                    "text": "دفتر", "callback_data": f"catalog:{expected}", "style": "primary",
                })
                self.assertEqual(callback_value(button.callback_data, namespace="catalog"), expected)
        button = bt.InlineButton.callback_group("دفتر", " catalog ", ":")
        self.assertEqual(callback_value(button.callback_data, namespace=" catalog "), ":")

    def test_malformed_data_never_produces_a_group_value(self):
        for data in (
            None, 17, True, [], b"catalog:17", "", "catalog", "catalog:", "Catalog:17",
            "other:17", "catalog:\ud800", "catalog:" + "ش" * 29,
        ):
            with self.subTest(data=data):
                self.assertIsNone(callback_value(data, namespace="catalog"))
        self.assertEqual(callback_value("catalog: ", namespace="catalog"), " ")
        self.assertEqual(callback_value("catalog::second", namespace="catalog"), ":second")

    def test_callback_int_decodes_real_generated_ids_with_inclusive_bounds(self):
        for number in (-17, 0, 17, 10**55):
            button = bt.InlineButton.callback_group("کالا", "catalog", number)
            self.assertEqual(callback_int(button.callback_data, namespace="catalog",
                                          minimum=number, maximum=number), number)
            self.assertIsNone(callback_int(button.callback_data, namespace="catalog",
                                           minimum=number + 1, maximum=number + 2))
        button = bt.InlineButton.callback_group("کالا", "ش" * 31, 1)
        self.assertEqual(callback_int(button.callback_data, namespace="ش" * 31,
                                      minimum=1, maximum=1), 1)

    def test_callback_int_rejects_noncanonical_untrusted_numbers_without_changing_text_helper(self):
        for data in (
            None, 17, True, b"catalog:1", "other:1", "catalog:", "catalog:01", "catalog:-0",
            "catalog:-01", "catalog:+1", "catalog: 1", "catalog:1 ", "catalog:1:2",
            "catalog:1.0", "catalog:١", "catalog:۱", "catalog:1_0", "catalog:1\n",
            "catalog:\ud800", "catalog:" + "9" * 57, "catalog:101", "catalog:-101",
        ):
            with self.subTest(data=data):
                self.assertIsNone(callback_int(data, namespace="catalog", minimum=-100, maximum=100))
        self.assertEqual(callback_value("catalog:01", namespace="catalog"), "01")

    def test_callback_int_invalid_bounds_are_explicit_programmer_errors(self):
        class Deceptive(int):
            pass

        for minimum, maximum, error in (
            (True, 1, TypeError), (0, False, TypeError), (None, 1, TypeError),
            (0, 1.5, TypeError), (Deceptive(0), 1, TypeError), (2, 1, ValueError),
        ):
            with self.subTest(minimum=minimum, maximum=maximum), self.assertRaises(error):
                callback_int("catalog:1", namespace="catalog", minimum=minimum, maximum=maximum)
        with self.assertRaisesRegex(ValueError, "namespace"):
            callback_int("catalog:1", namespace="bad:scope", minimum=1, maximum=10)

    async def test_real_catalog_navigation_reads_current_page_without_network(self):
        buttons = [bt.InlineButton.callback_group("کالا", "catalog-item", n) for n in range(1, 6)]
        menu = bt.InlineKeyboard.paginate(buttons, namespace="catalog-page", page=2, page_size=2)
        arrows = menu.to_dict()["inline_keyboard"][-1]
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        pages = []

        @app.callback_group("catalog-page")
        async def change_page(callback, value):
            # Real applications must still check sender/chat/message ownership.
            pages.append(callback_int(callback.data, namespace="catalog-page", minimum=1, maximum=3))

        for update_id, data in enumerate(
            [arrows[0]["callback_data"], arrows[1]["callback_data"], "catalog-page:4", "catalog-page:02"], 1,
        ):
            await app.dispatch({"update_id": update_id, "callback_query": {"id": "test", "data": data}})
        self.assertEqual(pages, [1, 3, None, None])
        self.assertFalse(bot.mock_calls)

    def test_valid_utf8_boundary_uses_bytes_and_bad_values_do_not_echo_data(self):
        namespace = "ش" * 31
        at_limit = bt.InlineButton.callback_group("نمونه", namespace, 1)
        self.assertEqual(callback_value(at_limit.callback_data, namespace=namespace), "1")
        marker = "SYNTHETIC_PRIVATE_PAYLOAD"
        for args in (
            (namespace, "ش"), ("ش" * 32, 1), ("catalog", marker * 4),
            ("catalog", marker + "\ud800"), ("catalog", 1 << 10_000), (marker + "\ud800", 1),
        ):
            with self.assertRaises(ValueError) as raised:
                bt.InlineButton.callback_group("نمونه", *args)
            self.assertNotIn(marker, str(raised.exception))

    def test_rejects_bad_namespaces_and_value_types_before_button_creation(self):
        for namespace, error in ((None, TypeError), (False, TypeError), ("", ValueError),
                                 ("  ", ValueError), ("catalog:page", ValueError)):
            with self.subTest(namespace=namespace), self.assertRaises(error):
                bt.InlineButton.callback_group("دفتر", namespace, 1)
            with self.assertRaises(error):
                callback_value("catalog:1", namespace=namespace)
        for value, error in ((False, TypeError), (True, TypeError), (None, TypeError),
                             (b"bytes", TypeError), (1.5, TypeError), ("", ValueError)):
            with self.subTest(value=value), self.assertRaises(error):
                bt.InlineButton.callback_group("دفتر", "catalog", value)

    async def test_real_router_group_reads_the_same_value_without_extra_calls(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handler = AsyncMock()
        button = bt.InlineButton.callback_group("دفتر", "catalog", "17:blue")
        self.assertIsNone(app.callback_route_for(button.callback_data))
        app.callback_group("catalog")(handler)
        await app.dispatch({"update_id": 1, "callback_query": {"id": "test", "data": button.callback_data}})
        handler.assert_awaited_once()
        callback, value = handler.await_args.args
        self.assertEqual(value, "17:blue")
        self.assertEqual(callback_value(callback.data, namespace="catalog"), value)
        self.assertEqual(bot.mock_calls, [])
