"""Opt-in literal command routing; offline real Router and App dispatch."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


def event(index, text, *, edited=False, chat_type="private"):
    key = "edited_message" if edited else "message"
    message = {"message_id": index, "chat": {"id": 42, "type": chat_type}}
    if text is not None:
        message["text"] = text
    return {"update_id": index, key: message}


class ExactCommandRegistrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, text):
        return bt.Message(7, bt.Chat(42, "private"), text, {}, self.bot)

    async def test_complete_raw_spelling_and_filter_precedence(self):
        app = bt.App(self.bot)
        exact, ordinary, fallback, edited, default = (AsyncMock() for _ in range(5))
        predicate = Mock(side_effect=lambda msg: msg.chat.type == "private")
        app.command("start", aliases=("Go", "go"), exact=True, filter=bt.filters.MessageFilter(predicate))(exact)
        app.command("legacy")(default)
        app.on_message(bt.filters.text("/Start"))(ordinary)
        app.on_message(fallback)
        app.on_edited_message(edited)
        for i, text in enumerate(("/start", "/Go", "/go"), 1):
            await app.dispatch(event(i, text), username="KnownBot")
        self.assertEqual(exact.await_count, 3)
        self.assertEqual(predicate.call_count, 3)
        for i, text in enumerate(("/start ", "/start arg", "/start\n", "/GO", "/start@KnownBot",
                                  "/start@OtherBot", " /start", "/start\t", "/start\u00a0"), 10):
            await app.dispatch(event(i, text), username="KnownBot")
        await app.dispatch(event(30, "/Start"))
        await app.dispatch(event(31, "/start", chat_type="group"))
        await app.dispatch(event(32, "/start", edited=True))
        await app.dispatch(event(33, "/LEGACY@KnownBot argument"), username="KnownBot")
        self.assertEqual(exact.await_count, 3)
        self.assertEqual(predicate.call_count, 4)
        ordinary.assert_awaited_once()
        self.assertEqual(fallback.await_count, 10)
        default.assert_awaited_once()
        edited.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    def test_preview_manifest_and_casefold_ownership(self):
        router = bt.Router()
        handler = AsyncMock()
        condition = Mock(side_effect=AssertionError("preview must not run filter"))
        router.command("Straße", aliases=("STRASSE", "Guide"), exact=True,
                       filter=bt.filters.MessageFilter(condition))(handler)
        for text, key in (("/Straße", "strasse"), ("/STRASSE", "strasse"), ("/Guide", "guide")):
            msg = self.message(text)
            route = router.command_route_for(msg)
            self.assertEqual(route.name, key)
            self.assertTrue(route.exact)
            self.assertEqual(router.explain_command_route(msg).command, route)
        for text in ("/strasse", "/guide", "/Guide suffix", "/Guide@Known"):
            msg = self.message(text)
            self.assertIsNone(router.command_route_for(msg, username="Known"))
            report = router.explain_command_route(msg, username="Known", include_handler_name=True)
            self.assertEqual(report.reason, "exact_mismatch")
            self.assertIsNone(report.command)
            self.assertIsNone(report.handler_name)
        condition.assert_not_called()
        handler.assert_not_called()
        manifest = router.describe_routes()
        self.assertEqual(manifest.commands, (
            bt.CommandRoute("strasse", None, True, exact=True),
            bt.CommandRoute("guide", "strasse", True, exact=True),
        ))
        self.assertEqual(manifest.to_dict()["commands"][0],
                         {"name": "strasse", "alias_of": None, "has_filter": True, "exact": True})
        router.command("other")(handler)
        self.assertEqual(router.describe_routes().to_dict()["commands"][-1],
                         {"name": "other", "alias_of": None, "has_filter": False})

    async def test_include_snapshot_replacements_and_alias_owner(self):
        source, combined = bt.Router(), bt.Router()
        original, replacement, promoted, fallback = (AsyncMock() for _ in range(4))
        source.command("main", aliases=("Help", "old"), exact=True)(original)
        combined.include_router(source)
        combined.on_message(fallback)
        # Re-register the source only; included literal policy is detached.
        source.command("main", aliases="Help")(replacement)
        await combined.dispatch(self.bot, event(1, "/Help"))
        await combined.dispatch(self.bot, event(2, "/HELP"))
        original.assert_awaited_once()
        fallback.assert_awaited_once()
        replacement.assert_not_called()
        combined.command("MAIN")(replacement)
        await combined.dispatch(self.bot, event(3, "/MAIN arg"))
        await combined.dispatch(self.bot, event(4, "/old"))
        self.assertEqual(original.await_count, 2)
        replacement.assert_awaited_once()
        combined.command("Help")(promoted)
        combined.command("main", aliases="New", exact=True, replace_aliases=True)(replacement)
        self.assertIsNone(combined.command_route_for(self.message("/old")))
        self.assertFalse(combined.command_route_for(self.message("/HELP arg")).exact)
        self.assertTrue(combined.command_route_for(self.message("/New")).exact)
        await combined.dispatch(self.bot, event(5, "/HELP arg"))
        promoted.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_registration_is_atomic_and_menu_spelling_valid(self):
        router = bt.Router()
        old, replacement = AsyncMock(), AsyncMock()
        router.command("main", aliases="Old", exact=True, description="Current")(old)
        before, menu = router.describe_routes(), router.command_menu()
        for bad in (1, None, "true"):
            with self.assertRaises(TypeError):
                router.command("main", exact=bad)
        with self.assertRaises(ValueError):
            router.command("main", aliases=("new", "bad alias"), exact=True, replace_aliases=True)(replacement)
        with self.assertRaises(TypeError):
            router.command("main", exact=True, filter=object(), replace_aliases=True)(replacement)
        with self.assertRaises(ValueError):
            router.command("MAIN", exact=True, description="Can't be clicked", replace_aliases=True)(replacement)
        self.assertEqual(router.describe_routes(), before)
        self.assertEqual(router.command_menu(), menu)
        await router.dispatch(self.bot, event(1, "/Old"))
        old.assert_awaited_once()
        replacement.assert_not_called()
        router.command("MAIN", aliases="main", exact=True, description="Clickable")(replacement)
        self.assertTrue(router.command_route_for(self.message("/main")).exact)
        self.assertEqual(router.command_menu(), [bt.BotCommand("main", "Clickable")])

    async def test_app_custom_router_forwarding(self):
        class LegacyRouter(bt.Router):
            def command(self, name, *, aliases=(), filter=None, description=None):
                return super().command(name, aliases=aliases, filter=filter, description=description)

        handler = AsyncMock()
        app = bt.App(self.bot, router=LegacyRouter())
        app.command("hello", exact=False)(handler)
        with self.assertRaises(TypeError):
            app.command("hello", exact=True)(handler)
        await app.dispatch(event(1, "/HELLO args"))
        handler.assert_awaited_once()
        class RecordingRouter(bt.Router):
            def __init__(self):
                super().__init__()
                self.requests = []
            def command(self, name, **kwargs):
                self.requests.append(dict(kwargs))
                return super().command(name, **kwargs)
        router = RecordingRouter()
        recording = bt.App(self.bot, router=router)
        recording.command("hello")(handler)
        recording.command("hello", exact=True, replace_aliases=True, description="Hello")(handler)
        self.assertNotIn("exact", router.requests[0])
        self.assertEqual(router.requests[1]["exact"], True)
        self.assertEqual(router.requests[1]["replace_aliases"], True)
        self.assertEqual(router.requests[1]["description"], "Hello")

    async def test_predicate_replacement_does_not_change_selected_receipt(self):
        router = bt.Router()
        old, new = AsyncMock(), AsyncMock()
        def re_register(_):
            router.command("help")(new)
            return True
        router.command("help", exact=True, filter=bt.filters.MessageFilter(re_register))(old)
        route = router.message_route_for(self.message("/help"))
        self.assertTrue(route.command.exact)
        self.assertFalse(router.command_route_for(self.message("/HELP arg")).exact)
        await router.dispatch(self.bot, event(1, "/HELP arg"))
        new.assert_awaited_once()
        old.assert_not_called()
