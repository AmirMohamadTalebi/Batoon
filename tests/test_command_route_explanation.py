"""Deferred offline acceptance fixtures for pure command-route explanations."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


class CommandRouteExplanationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def msg(self, text, *, chat_id=7):
        return bt.Message(9, bt.Chat(chat_id, "group"), text, {}, self.bot)

    def test_registered_alias_and_target_use_exact_dispatch_casefold_syntax(self):
        command = AsyncMock()
        condition = Mock(side_effect=AssertionError("explanation must not evaluate condition"))
        self.app.command("Straße", aliases=("Guide", "legacy/path"), filter=bt.filters.MessageFilter(condition))(command)
        ordinary_condition = Mock(side_effect=AssertionError("no ordinary predicates"))
        ordinary_handler, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.filters.MessageFilter(ordinary_condition))(ordinary_handler)
        self.app.on_message(fallback)

        for text, username, key, alias in (
            ("/STRASSE argument", None, "strasse", None),
            ("/GuIdE@MYBOT private argument", "mybot", "guide", "strasse"),
            ("/legacy/path", None, "legacy/path", "strasse"),
            ("/GUIDE", "@ignored-invalid-username", "guide", "strasse"),
        ):
            with self.subTest(text=text):
                msg = self.msg(text)
                explanation = self.app.explain_command_route(msg, username=username)
                self.assertIsInstance(explanation, bt.CommandRouteExplanation)
                self.assertEqual(explanation.reason, "registered")
                self.assertEqual(explanation.command, bt.CommandRoute(key, alias, True))
                self.assertEqual(explanation.command, self.app.command_route_for(msg, username=username))
                self.assertEqual(explanation.message_filter_count, 1)
                self.assertTrue(explanation.has_message_fallback)
                self.assertEqual(explanation, self.app.router.explain_command_route(msg, username=username))
        condition.assert_not_called()
        ordinary_condition.assert_not_called()
        for handler in (command, ordinary_handler, fallback):
            handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_distinguishes_ordinary_malformed_unknown_target_mismatch_and_unregistered(self):
        self.app.command("help")(AsyncMock())
        guard = Mock(side_effect=AssertionError("must not evaluate ordinary filter"))
        self.app.on_message(bt.filters.MessageFilter(guard))(AsyncMock())
        self.app.on_message(AsyncMock())
        cases = (
            (None, None, "not_command"),
            ("hello", None, "not_command"),
            (" /help", None, "not_command"),
            ("", None, "not_command"),
            ("/", None, "malformed_command"),
            ("/@Bot", "Bot", "malformed_command"),
            ("/help@", "Bot", "malformed_command"),
            ("/help@other@Bot", "Bot", "malformed_command"),
            ("/help@bot:name", "Bot", "malformed_command"),
            ("/help@bot/name", "Bot", "malformed_command"),
            ("/help@Bot", None, "target_unknown"),
            ("/help@Bot", "@Bot", "target_unknown"),
            ("/help@Bot", "bad username", "target_unknown"),
            ("/help@Bot", 5, "target_unknown"),
            ("/notregistered@Bot", None, "target_unknown"),
            ("/help@Bot", "OtherBot", "target_mismatch"),
            ("/notregistered@Bot", "OtherBot", "target_mismatch"),
            ("/unknown", None, "unregistered"),
            ("/unknown@BOT", "bot", "unregistered"),
            ("/unknown/path", None, "unregistered"),
        )
        for text, username, reason in cases:
            with self.subTest(text=text, username=username):
                msg = self.msg(text)
                explained = self.app.explain_command_route(msg, username=username)
                self.assertEqual(explained.reason, reason)
                self.assertIsNone(explained.command)
                self.assertIsNone(self.app.command_route_for(msg, username=username))
                self.assertEqual(explained.message_filter_count, 1)
                self.assertTrue(explained.has_message_fallback)
        guard.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_unconditional_command_bypasses_fallback_despite_configured_lane_counts(self):
        command, ordinary, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        guard = Mock(side_effect=AssertionError("unconditional command must bypass generic filter"))
        self.app.command("help")(command)
        self.app.on_message(bt.filters.MessageFilter(guard))(ordinary)
        self.app.on_message(fallback)
        msg = self.msg("/help")
        explanation = self.app.explain_command_route(msg)
        self.assertEqual(explanation.reason, "registered")
        self.assertEqual(explanation.command, bt.CommandRoute("help", None, False))
        self.assertEqual((explanation.message_filter_count, explanation.has_message_fallback), (1, True))
        command.assert_not_called()
        await self.app.dispatch(bt.Update(1, msg, {}))
        command.assert_awaited_once_with(msg)
        guard.assert_not_called()
        ordinary.assert_not_called()
        fallback.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_conditional_candidate_is_not_prediction_and_dispatch_keeps_ordered_fallthrough(self):
        command_guard, first_guard, second_guard, last_guard = (
            Mock(return_value=value) for value in (False, False, True, True)
        )
        command, first, second, last, fallback = (AsyncMock() for _ in range(5))
        self.app.command("help", filter=bt.filters.MessageFilter(command_guard))(command)
        for guard, handler in ((first_guard, first), (second_guard, second), (last_guard, last)):
            self.app.on_message(bt.filters.MessageFilter(guard))(handler)
        self.app.on_message(fallback)
        msg = self.msg("/help")
        explanation = self.app.explain_command_route(msg)
        self.assertEqual(explanation.command, bt.CommandRoute("help", None, True))
        self.assertEqual((explanation.message_filter_count, explanation.has_message_fallback), (3, True))
        for guard in (command_guard, first_guard, second_guard, last_guard):
            guard.assert_not_called()
        for handler in (command, first, second, last, fallback):
            handler.assert_not_called()
        route = self.app.message_route_for(msg)
        self.assertEqual((route.kind, route.filter_position), ("filtered", 2))
        for guard in (command_guard, first_guard, second_guard):
            guard.assert_called_once_with(msg)
            guard.reset_mock()
        last_guard.assert_not_called()
        await self.app.dispatch(bt.Update(1, msg, {}))
        second.assert_awaited_once_with(msg)
        for handler in (command, first, last, fallback):
            handler.assert_not_called()
        for guard in (command_guard, first_guard, second_guard):
            guard.assert_called_once_with(msg)
        last_guard.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_edited_messages_ignore_all_normal_command_metadata_use_only_edited_lane(self):
        guard = Mock(side_effect=AssertionError("must not evaluate edited or ordinary filters"))
        self.app.command("help", filter=bt.filters.MessageFilter(guard))(AsyncMock())
        self.app.on_message(bt.filters.MessageFilter(guard))(AsyncMock())
        self.app.on_message(AsyncMock())
        for _ in range(2):
            self.app.on_edited_message(bt.filters.MessageFilter(guard))(AsyncMock())
        for text in ("/help", "/help@OtherBot", "/", "ordinary", None):
            with self.subTest(text=text):
                explanation = self.app.explain_command_route(self.msg(text), edited=True, username="Bot")
                self.assertEqual(explanation.reason, "edited_message")
                self.assertIsNone(explanation.command)
                self.assertEqual((explanation.message_filter_count, explanation.has_message_fallback), (2, False))
        self.app.on_edited_message(AsyncMock())
        explanation = self.app.explain_command_route(self.msg("/help"), edited=True)
        self.assertEqual((explanation.message_filter_count, explanation.has_message_fallback), (2, True))
        guard.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_safe_immutable_snapshot_keeps_registered_metadata_explicit_only(self):
        self.app.command("synthetic-private-command", aliases="synthetic-private-alias")(AsyncMock())
        msg = self.msg("/synthetic-private-alias@SyntheticPrivateBot confidential-argument")
        explanation = self.app.explain_command_route(msg, username="SyntheticPrivateBot")
        command = explanation.command
        self.assertEqual(command.name, "synthetic-private-alias")
        self.assertEqual(command.alias_of, "synthetic-private-command")
        self.assertFalse(command.has_filter)
        self.assertEqual((explanation.message_filter_count, explanation.has_message_fallback), (0, False))
        for private in ("synthetic-private", "SyntheticPrivateBot", "confidential-argument"):
            self.assertNotIn(private, repr(explanation))
        for text in ("/synthetic-private-unknown", "/help@synthetic-private-unknown", "/@synthetic-private-unknown"):
            excluded = self.app.explain_command_route(self.msg(text))
            self.assertIsNone(excluded.command)
            self.assertNotIn("synthetic-private", repr(excluded))
        with self.assertRaises((AttributeError, FrozenInstanceError)):
            explanation.reason = "not_command"
        self.app.command("synthetic-private-alias", filter=bt.filters.text)(AsyncMock())
        self.app.on_message(AsyncMock())
        updated = self.app.explain_command_route(msg, username="SyntheticPrivateBot")
        self.assertEqual(updated.command, bt.CommandRoute("synthetic-private-alias", None, True))
        self.assertTrue(updated.has_message_fallback)
        self.assertEqual(explanation.command, command)
        self.assertFalse(explanation.has_message_fallback)

    def test_shape_validation_and_app_owner_check_precede_even_edited_short_circuit(self):
        guard = Mock(side_effect=AssertionError("must not evaluate any predicate"))
        self.app.command("help", filter=bt.filters.MessageFilter(guard))(AsyncMock())
        self.app.on_message(bt.filters.MessageFilter(guard))(AsyncMock())
        malformed = (
            self.msg("/help", chat_id="synthetic-private-id"),
            self.msg("/help", chat_id=True),
            self.msg(12),
            bt.Message(True, bt.Chat(7, "group"), "/help", {}, self.bot),
            bt.Message(9, bt.Chat(7, "group"), "/help", "synthetic-private-raw", self.bot),
        )
        for msg in malformed:
            for edited in (False, True):
                with self.subTest(edited=edited), self.assertRaises(ValueError) as caught:
                    self.app.explain_command_route(msg, edited=edited)
                self.assertNotIn("synthetic-private", str(caught.exception))
        with self.assertRaises(TypeError):
            self.app.explain_command_route({"text": "/help"})
        with self.assertRaises(TypeError):
            self.app.explain_command_route(self.msg("/help"), edited=1)
        other_bot = AsyncMock(spec=bt.Bot)
        foreign = bt.Message(9, bt.Chat(7, "group"), "/help", {}, other_bot)
        with self.assertRaisesRegex(ValueError, "different Bot"):
            self.app.explain_command_route(foreign, edited=True)
        # Router is not bound to a Bot; the existing App.command_route_for was
        # and remains an unbound candidate preview rather than owner validation.
        self.assertEqual(self.app.router.explain_command_route(foreign).reason, "registered")
        self.assertIsNotNone(self.app.command_route_for(foreign))
        guard.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])
        self.assertEqual(other_bot.mock_calls, [])

    def test_handler_name_is_opt_in_candidate_only_for_direct_and_alias(self):
        guard = Mock(side_effect=AssertionError("diagnosis ran command predicate"))

        async def PrivateCandidate(message):
            raise AssertionError("diagnosis executed handler")

        class Handler:
            async def NamedMethod(self, message):
                raise AssertionError("diagnosis executed bound method")

        self.app.command("help", aliases="guide", filter=bt.filters.MessageFilter(guard))(PrivateCandidate)
        self.app.command("direct")(Handler().NamedMethod)
        for text, candidate, filtered in (
            ("/help confidential-argument", "PrivateCandidate", True),
            ("/guide@PreviewBot confidential-argument", "PrivateCandidate", True),
            ("/direct", "NamedMethod", False),
        ):
            with self.subTest(candidate=candidate, filtered=filtered):
                msg = self.msg(text)
                self.assertIsNone(self.app.explain_command_route(msg, username="PreviewBot").handler_name)
                report = self.app.explain_command_route(msg, username="PreviewBot", include_handler_name=True)
                self.assertEqual(report.handler_name, candidate)
                self.assertEqual(report.reason, "registered")
                self.assertEqual(report.command.has_filter, filtered)
                self.assertNotIn(candidate, repr(report))
                self.assertNotIn("confidential-argument", repr(report))
                with self.assertRaises(FrozenInstanceError):
                    report.handler_name = "changed"
        guard.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_opt_in_handler_name_ignores_fallback_and_opaque_or_unusable_candidates(self):
        class Hostile:
            @property
            def __name__(self):
                raise AssertionError("read arbitrary callable name")

            async def __call__(self, message):
                raise AssertionError("diagnosis executed callable")

        async def bad_name(message):
            raise AssertionError("diagnosis executed unusual named function")

        async def named_fallback(message):
            raise AssertionError("diagnosis executed fallback")

        bad_name.__name__ = "not a simple name"
        self.app.command("opaque")(Hostile())
        self.app.command("bad")(bad_name)
        self.app.on_message(named_fallback)
        for text, edited in (("/opaque", False), ("/bad", False), ("/missing", False),
                             ("/", False), ("/opaque", True), ("message", False)):
            with self.subTest(text=text, edited=edited):
                report = self.app.explain_command_route(self.msg(text), edited=edited, include_handler_name=True)
                self.assertIsNone(report.handler_name)
        for flag in (0, 1, None, "true"):
            with self.assertRaises(TypeError):
                self.app.explain_command_route(self.msg("/opaque"), include_handler_name=flag)
        self.assertEqual(self.bot.mock_calls, [])

    def test_custom_router_default_still_calls_legacy_override_without_new_keyword(self):
        class LegacyRouter(bt.Router):
            def explain_command_route(self, message, *, username=None, edited=False):
                return bt.CommandRouteExplanation("not_command")

        router = LegacyRouter()
        custom = bt.App(self.bot, router=router)
        msg = self.msg("/custom")
        self.assertEqual(custom.explain_command_route(msg).reason, "not_command")
        with self.assertRaisesRegex(TypeError, "native Router"):
            custom.explain_command_route(msg, include_handler_name=True)
