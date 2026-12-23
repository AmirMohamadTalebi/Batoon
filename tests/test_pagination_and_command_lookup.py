"""Deferred local fixtures for keyboard paging and read-only route resolution."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


class InlinePaginationTests(unittest.TestCase):
    def setUp(self):
        self.items = [bt.InlineButton.callback(str(number), f"item:{number}") for number in range(1, 11)]

    def test_partial_final_page_only_adds_previous_and_keeps_actions(self):
        result = bt.InlineKeyboard.paginate(self.items, namespace="pages", page=3, page_size=4)
        self.items.clear()
        self.assertEqual(result.to_dict(), {"inline_keyboard": [
            [{"text": "9", "callback_data": "item:9"}, {"text": "10", "callback_data": "item:10"}],
            [{"text": "‹", "callback_data": "pages:2"}],
        ]})

    def test_first_and_middle_pages_and_independent_navigation_row(self):
        first = bt.InlineKeyboard.paginate(self.items, namespace="pages", page_size=3)
        self.assertEqual(first.to_dict()["inline_keyboard"], [
            [item.to_dict() for item in self.items[:2]],
            [self.items[2].to_dict()],
            [{"text": "›", "callback_data": "pages:2"}],
        ])
        middle = bt.InlineKeyboard.paginate(self.items, namespace="pages", page=2, page_size=2, columns=1)
        self.assertEqual(middle.to_dict()["inline_keyboard"], [
            [self.items[2].to_dict()], [self.items[3].to_dict()],
            [{"text": "‹", "callback_data": "pages:1"}, {"text": "›", "callback_data": "pages:3"}],
        ])

    def test_empty_single_page_visible_types_and_pagination_bounds(self):
        self.assertEqual(bt.InlineKeyboard.paginate([], namespace="p").to_dict(),
                         {"inline_keyboard": []})
        link = bt.InlineButton.link("راهنما", "https://example.invalid/")
        self.assertEqual(bt.InlineKeyboard.paginate([link], namespace="p").to_dict(),
                         {"inline_keyboard": [[link.to_dict()]]})
        for kwargs, error in (
            ({"namespace": None}, TypeError), ({"namespace": " "}, ValueError),
            ({"namespace": "ns:other"}, ValueError), ({"page": True}, TypeError),
            ({"page_size": False}, TypeError), ({"columns": True}, TypeError),
            ({"page": 0}, ValueError), ({"page": 3}, ValueError),
            ({"page_size": 0}, ValueError), ({"columns": 5}, ValueError),
        ):
            options = {"namespace": "pages", **kwargs}
            with self.subTest(kwargs=kwargs), self.assertRaises(error):
                bt.InlineKeyboard.paginate(self.items, **options)
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.paginate([], namespace="p", page=2)
        for items in ("text", [bt.KeyboardButton("reply")]):
            with self.assertRaises(TypeError):
                bt.InlineKeyboard.paginate(items, namespace="p")

    def test_custom_navigation_labels_preserve_page_data_and_validate_configuration(self):
        middle = bt.InlineKeyboard.paginate(
            self.items, namespace="pages", page=2, page_size=3,
            previous_text="قبلی", next_text="بعدی",
        )
        self.assertEqual(middle.to_dict()["inline_keyboard"][-1], [
            {"text": "قبلی", "callback_data": "pages:1"},
            {"text": "بعدی", "callback_data": "pages:3"},
        ])
        for label in ("previous_text", "next_text"):
            for value, error in ((None, TypeError), (True, TypeError),
                                 (" ", ValueError), ("", ValueError), ("\ud800", ValueError)):
                with self.subTest(label=label, error=error), self.assertRaises(error):
                    bt.InlineKeyboard.paginate([], namespace="p", **{label: value})

    def test_namespace_reuses_utf8_limit_for_later_pages(self):
        boundary = "ش" * 31
        markup = bt.InlineKeyboard.paginate(self.items[:9], namespace=boundary, page_size=1)
        self.assertEqual(markup.to_dict()["inline_keyboard"][-1][0]["callback_data"],
                         f"{boundary}:2")
        # Nine one-digit page numbers fit; ten pages require room for a second digit.
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.paginate(self.items, namespace=boundary, page_size=1)
        with self.assertRaises(ValueError):
            bt.InlineKeyboard.paginate(self.items, namespace="\ud800")


class CommandRouteLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_dispatch_and_inspection_share_command_target_parsing(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        predicate = Mock(return_value=False)
        command, fallback = AsyncMock(), AsyncMock()
        app.command("Search", aliases=("Find", "Straße"),
                    filter=bt.filters.MessageFilter(predicate))(command)
        app.on_message(fallback)
        cases = (
            ("/SEARCH shoes", None, bt.CommandRoute("search", None, True)),
            ("/FiNd@MYBOT shoes", "mybot", bt.CommandRoute("find", "search", True)),
            ("/STRASSE", "mybot", bt.CommandRoute("strasse", "search", True)),
            ("/search@other", "mybot", None),
            ("/search@mybot", None, None),
            ("/search@", "mybot", None),
            ("/ unknown", "mybot", None),
            ("/unknown", "mybot", None),
            ("ordinary", "mybot", None),
            (None, "mybot", None),
        )
        for text, username, expected in cases:
            message = bt.Message(7, bt.Chat(5, "private"), text, {}, bot)
            self.assertEqual(app.command_route_for(message, username=username), expected)
        predicate.assert_not_called()
        command.assert_not_called()
        fallback.assert_not_called()
        self.assertEqual(bot.mock_calls, [])
        for index, (text, username, _) in enumerate(cases, 1):
            wire = {"message_id": index, "chat": {"id": 5, "type": "private"}}
            if text is not None:
                wire["text"] = text
            await app.dispatch({"update_id": index, "message": wire}, username=username)
        self.assertEqual([call.args[0].text for call in predicate.call_args_list],
                         [text for text, _, route in cases if route is not None])
        command.assert_not_called()
        self.assertEqual(fallback.await_count, len(cases))
        self.assertEqual(bot.mock_calls, [])

    def test_inspection_tracks_current_alias_mapping_after_composition_and_overrides(self):
        root, child = bt.Router(), bt.Router()
        handler = AsyncMock()
        child.command("main", aliases="old")(handler)
        root.include_router(child)
        child.command("old", filter=bt.filters.text)(handler)
        message = bt.Message(1, bt.Chat(2), "/Old", {}, AsyncMock(spec=bt.Bot))
        self.assertEqual(root.command_route_for(message), bt.CommandRoute("old", "main", False))
        self.assertEqual(child.command_route_for(message), bt.CommandRoute("old", None, True))
        root.command("new", aliases="old", filter=bt.filters.text)(handler)
        self.assertEqual(root.command_route_for(message), bt.CommandRoute("old", "new", True))
        handler.assert_not_called()
