"""Deferred offline fixtures for actual message route selection diagnostics."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt
from batoon.router import MessageRoute


class MessageRoutePreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def msg(self, text, *, chat_id=7):
        return bt.Message(9, bt.Chat(chat_id, "group"), text, {}, self.bot)

    async def test_preview_and_dispatch_pick_targeted_alias_and_skip_general_filters(self):
        app = bt.App(self.bot)
        command, regular = AsyncMock(), AsyncMock()
        command_condition, regular_condition = Mock(return_value=True), Mock(return_value=True)
        app.command("Help", aliases="Guide", filter=bt.filters.MessageFilter(command_condition))(command)
        app.on_message(bt.filters.MessageFilter(regular_condition))(regular)
        msg = self.msg("/GuIdE@MYBOT")
        route = bt.CommandRoute("guide", "help", True)
        self.assertEqual(app.command_route_for(msg, username="mybot"), route)
        command_condition.assert_not_called()
        self.assertEqual(app.message_route_for(msg, username="mybot"), MessageRoute("command", command=route))
        command_condition.assert_called_once_with(msg)
        regular_condition.assert_not_called()
        command.assert_not_called()
        regular.assert_not_called()
        command_condition.reset_mock()
        await app.dispatch(bt.Update(1, msg, {}), username="mybot")
        command_condition.assert_called_once_with(msg)
        regular_condition.assert_not_called()
        command.assert_awaited_once_with(msg)
        regular.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_declined_command_uses_first_successful_filter_at_one_based_position(self):
        app = bt.App(self.bot)
        command_condition, first, second, skipped = (Mock(return_value=matches)
                                                      for matches in (False, False, True, True))
        command, first_handler, second_handler, skipped_handler, fallback = (AsyncMock() for _ in range(5))
        app.command("help", filter=bt.filters.MessageFilter(command_condition))(command)
        for condition, handler in ((first, first_handler), (second, second_handler), (skipped, skipped_handler)):
            app.on_message(bt.filters.MessageFilter(condition))(handler)
        app.on_message(fallback)
        msg = self.msg("/help")
        self.assertEqual(app.message_route_for(msg), MessageRoute("filtered", filter_position=2))
        for predicate in (command_condition, first, second):
            predicate.assert_called_once_with(msg)
            predicate.reset_mock()
        skipped.assert_not_called()
        await app.dispatch(bt.Update(1, msg, {}))
        for predicate in (command_condition, first, second):
            predicate.assert_called_once_with(msg)
        skipped.assert_not_called()
        second_handler.assert_awaited_once_with(msg)
        for handler in (command, first_handler, skipped_handler, fallback):
            handler.assert_not_called()

    async def test_edited_message_lane_never_considers_command_or_normal_filters(self):
        app = bt.App(self.bot)
        msg = self.msg("/help")
        command_filter, normal_filter = Mock(return_value=True), Mock(return_value=True)
        app.command("help", filter=bt.filters.MessageFilter(command_filter))(AsyncMock())
        app.on_message(bt.filters.MessageFilter(normal_filter))(AsyncMock())
        self.assertIsNone(app.message_route_for(msg, edited=True))
        app.on_edited_message(AsyncMock())
        self.assertEqual(app.message_route_for(msg, edited=True), MessageRoute("fallback"))
        predicate = Mock(return_value=True)
        edited_handler = AsyncMock()
        app.on_edited_message(bt.filters.MessageFilter(predicate))(edited_handler)
        self.assertEqual(app.message_route_for(msg, edited=True), MessageRoute("filtered", filter_position=1))
        edited_handler.assert_not_called()
        predicate.assert_called_once_with(msg)
        predicate.reset_mock()
        await app.dispatch(bt.Update(1, None, {}, edited_message=msg))
        predicate.assert_called_once_with(msg)
        edited_handler.assert_awaited_once_with(msg)
        command_filter.assert_not_called()
        normal_filter.assert_not_called()

    async def test_stock_and_custom_filters_never_treat_awaitables_as_matches(self):
        body, command, fallback = Mock(), AsyncMock(), AsyncMock()
        calls = Mock()

        async def delayed(message):
            body(message)
            return False

        class Overridden(bt.filters.MessageFilter):
            def matches(self, message):
                calls(message)
                return delayed(message)

        message = self.msg("/help")
        stock = bt.filters.MessageFilter(delayed)
        custom = Overridden(lambda message: False)
        for condition in (stock, custom):
            app = bt.App(self.bot)
            app.command("help", filter=condition)(command)
            app.on_message(fallback)
            for check in (bt.filters.any_of(condition).matches, bt.filters.all_of(condition).matches,
                          (condition & bt.filters.text).matches, (condition | bt.filters.text).matches,
                          (~condition).matches, app.message_route_for):
                with self.assertRaisesRegex(TypeError, "synchronous result"):
                    check(message)
            with self.assertRaisesRegex(TypeError, "synchronous result"):
                await app.dispatch(bt.Update(1, message, {}))
        with self.assertRaisesRegex(TypeError, "synchronous result"):
            stock.matches(message)
        self.assertEqual(calls.call_count, 7)
        body.assert_not_called()
        command.assert_not_awaited()
        fallback.assert_not_awaited()
        self.assertEqual(self.bot.mock_calls, [])
        legacy = object()
        self.assertIs(bt.filters.MessageFilter(lambda message: legacy).matches(message), legacy)

    async def test_async_generator_filter_is_not_treated_as_a_match(self):
        body, command, normal, fallback = Mock(), AsyncMock(), AsyncMock(), AsyncMock()

        async def values(message):
            body(message)
            yield False

        class StructuralCondition:
            def matches(self, message):
                return values(message)

        stock = bt.filters.MessageFilter(values)
        app = bt.App(self.bot)
        app.command("help", filter=StructuralCondition())(command)
        app.on_message(stock)(normal)
        app.on_message(fallback)
        with self.assertRaisesRegex(TypeError, "synchronous result"):
            stock.matches(self.msg("plain"))
        for message in (self.msg("/help"), self.msg("plain")):
            with self.assertRaisesRegex(TypeError, "synchronous result"):
                app.message_route_for(message)
            with self.assertRaisesRegex(TypeError, "synchronous result"):
                await app.dispatch(bt.Update(1, message, {}))
        body.assert_not_called()
        for handler in (command, normal, fallback):
            handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_plain_generator_predicate_does_not_match_or_execute_its_body(self):
        body, command, normal, fallback = Mock(), AsyncMock(), AsyncMock(), AsyncMock()

        def values(message):
            body(message)
            yield False

        class StructuralCondition:
            def matches(self, message):
                return values(message)

        stock = bt.filters.MessageFilter(values)
        app = bt.App(self.bot)
        app.command("help", filter=StructuralCondition())(command)
        app.on_message(bt.filters.any_of(stock))(normal)
        app.on_message(fallback)
        with self.assertRaisesRegex(TypeError, "not a generator.*return instead of yield"):
            stock.matches(self.msg("plain"))
        for message in (self.msg("/help"), self.msg("plain")):
            with self.assertRaisesRegex(TypeError, "not a generator"):
                app.message_route_for(message)
            with self.assertRaisesRegex(TypeError, "not a generator"):
                await app.dispatch(bt.Update(1, message, {}))
        body.assert_not_called()
        for handler in (command, normal, fallback):
            handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_overridden_filter_is_checked_in_normal_edited_and_reply_routes(self):
        app = bt.App(self.bot)
        f = bt.filters
        normal, edited, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        probe, running = Mock(), Mock()

        async def result():
            running()
            return False

        class Override(f.MessageFilter):
            def matches(self, event):
                probe(event.message_id)
                return result()

        custom = Override(lambda event: False)
        app.on_message(custom)(normal)
        app.on_edited_message(custom)(edited)
        app.on_message(fallback)
        app.on_edited_message(fallback)
        plain = self.msg("plain")
        reply = bt.Message(9, bt.Chat(7), "plain", {
            "reply_to_message": {"message_id": 31, "chat": {"id": 7}},
        }, self.bot)
        self.assertTrue((f.text | custom).matches(plain))
        self.assertFalse((f.caption & custom).matches(plain))
        self.assertFalse(f.reply_to(custom).matches(plain))
        probe.assert_not_called()
        with self.assertRaisesRegex(TypeError, "synchronous result"):
            f.reply_to(custom).matches(reply)
        for is_edited in (False, True):
            with self.assertRaisesRegex(TypeError, "synchronous result"):
                app.message_route_for(plain, edited=is_edited)
            update = (bt.Update(1, None, {}, edited_message=plain) if is_edited
                      else bt.Update(1, plain, {}))
            with self.assertRaisesRegex(TypeError, "synchronous result"):
                await app.dispatch(update)
        self.assertEqual([call.args for call in probe.call_args_list], [(31,), (9,), (9,), (9,), (9,)])
        running.assert_not_called()
        for handler in (normal, edited, fallback):
            handler.assert_not_awaited()

    async def test_predicates_cannot_return_another_filter_as_a_decision(self):
        f = bt.filters
        inner_body = Mock(return_value=False)
        inner = f.MessageFilter(inner_body)

        class Override(f.MessageFilter):
            def matches(self, event):
                return inner

        msg = self.msg("/help")
        for condition in (f.MessageFilter(lambda event: f.chat_type("private")), f.MessageFilter(lambda event: inner),
                          Override(lambda event: False)):
            app = bt.App(self.bot)
            command, fallback = AsyncMock(), AsyncMock()
            app.command("help", filter=condition)(command)
            app.on_message(fallback)
            for check in (f.any_of(condition).matches, app.message_route_for):
                with self.assertRaisesRegex(TypeError, "not another filter"):
                    check(msg)
            with self.assertRaisesRegex(TypeError, "not another filter"):
                await app.dispatch(bt.Update(1, msg, {}))
            command.assert_not_awaited()
            fallback.assert_not_awaited()
        inner_body.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_preview_propagates_predicate_error_without_handler_or_request(self):
        app = bt.App(self.bot)
        original = RuntimeError("synthetic failing filter")
        handler = AsyncMock()
        app.on_message(bt.filters.MessageFilter(Mock(side_effect=original)))(handler)
        with self.assertRaises(RuntimeError) as caught:
            app.message_route_for(self.msg("plain"))
        self.assertIs(caught.exception, original)
        handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_preview_rejects_bad_inputs_before_running_filters(self):
        app = bt.App(self.bot)
        predicate = Mock(return_value=True)
        app.on_message(bt.filters.MessageFilter(predicate))(AsyncMock())
        with self.assertRaises(TypeError):
            app.message_route_for("not a Message")
        with self.assertRaises(TypeError):
            app.message_route_for(self.msg("plain"), edited=1)
        with self.assertRaises(ValueError):
            app.message_route_for(self.msg("plain", chat_id=True))
        foreign = bt.Message(1, bt.Chat(2), "plain", {}, AsyncMock(spec=bt.Bot))
        with self.assertRaisesRegex(ValueError, "different Bot"):
            app.message_route_for(foreign)
        predicate.assert_not_called()

    async def test_filter_changes_do_not_replace_fallback_for_the_message_already_in_dispatch(self):
        app = bt.App(self.bot)
        earlier, later = AsyncMock(), AsyncMock()
        app.on_message(earlier)

        def decline(message):
            app.on_message(later)
            return False

        app.on_message(bt.filters.MessageFilter(decline))(AsyncMock())
        msg = self.msg("plain")
        await app.dispatch(bt.Update(1, msg, {}))
        earlier.assert_awaited_once_with(msg)
        later.assert_not_called()
        await app.dispatch(bt.Update(2, msg, {}))
        later.assert_awaited_once_with(msg)
