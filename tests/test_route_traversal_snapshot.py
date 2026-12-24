"""Deferred offline regressions for stable route traversal under registration."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt


class RouteTraversalSnapshotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def event(self, edited, *, update_id=17, text="synthetic"):
        return {"update_id": update_id, "edited_message" if edited else "message": {
            "message_id": 41, "chat": {"id": 82}, "text": text,
        }}

    def parsed_message(self, edited=False, text="synthetic"):
        update = bt.Update.from_dict(self.bot, self.event(edited, text=text))
        return update.edited_message if edited else update.message

    async def test_dispatch_new_route_waits_for_next_traversal_both_lanes(self):
        for edited in (False, True):
            with self.subTest(edited=edited):
                app = bt.App(self.bot)
                register = app.on_edited_message if edited else app.on_message
                old_fallback, new_fallback, appended, initial = (AsyncMock() for _ in range(4))
                added = False
                late_predicate = Mock(return_value=True)

                def add_route(message):
                    nonlocal added
                    if not added:
                        added = True
                        register(bt.filters.MessageFilter(late_predicate))(appended)
                        register(new_fallback)
                    return False

                register(bt.filters.MessageFilter(add_route))(initial)
                register(old_fallback)
                await app.dispatch(self.event(edited))
                old_fallback.assert_awaited_once()
                late_predicate.assert_not_called()
                appended.assert_not_called()
                new_fallback.assert_not_called()
                initial.assert_not_called()
                await app.dispatch(self.event(edited, update_id=18))
                late_predicate.assert_called_once()
                appended.assert_awaited_once()
                self.assertEqual(old_fallback.await_count, 1)
                new_fallback.assert_not_called()
                initial.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_preview_registration_takes_effect_only_on_following_traversal(self):
        for edited in (False, True):
            app = bt.App(self.bot)
            register = app.on_edited_message if edited else app.on_message
            fallback, appended, initial = AsyncMock(), AsyncMock(), AsyncMock()
            added = False
            late = Mock(return_value=True)

            def add(message):
                nonlocal added
                if not added:
                    added = True
                    register(bt.filters.MessageFilter(late))(appended)
                return False

            register(bt.filters.MessageFilter(add))(initial)
            register(fallback)
            message = self.parsed_message(edited)
            self.assertEqual(app.message_route_for(message, edited=edited), bt.MessageRoute("fallback"))
            late.assert_not_called()
            self.assertEqual(app.message_route_for(message, edited=edited),
                             bt.MessageRoute("filtered", filter_position=2))
            late.assert_called_once_with(message)
            for handler in (initial, appended, fallback):
                handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_self_appending_declined_predicate_does_not_extend_current_scan(self):
        for edited in (False, True):
            app = bt.App(self.bot)
            register = app.on_edited_message if edited else app.on_message
            handler, fallback = AsyncMock(), AsyncMock()
            calls = 0

            def append_self(message):
                nonlocal calls
                calls += 1
                if calls > 4:
                    self.fail("Predicate registration repeatedly extended the current traversal")
                register(condition)(handler)
                return False

            condition = bt.filters.MessageFilter(append_self)
            register(condition)(handler)
            register(fallback)
            await app.dispatch(self.event(edited))
            self.assertEqual(calls, 1)
            fallback.assert_awaited_once()
            # Changes persist; only their participation in the in-flight scan
            # is deferred. At the second traversal two registrations are present.
            await app.dispatch(self.event(edited, update_id=18))
            self.assertEqual(calls, 3)
            self.assertEqual(fallback.await_count, 2)
            handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_existing_later_match_keeps_its_position_and_precedence(self):
        app = bt.App(self.bot)
        first_handler, existing_handler, late_handler = AsyncMock(), AsyncMock(), AsyncMock()
        late = Mock(return_value=True)
        existing = Mock(return_value=True)

        def append(message):
            app.on_message(bt.filters.MessageFilter(late))(late_handler)
            return False

        app.on_message(bt.filters.MessageFilter(append))(first_handler)
        app.on_message(bt.filters.MessageFilter(existing))(existing_handler)
        msg = self.parsed_message()
        self.assertEqual(app.message_route_for(msg), bt.MessageRoute("filtered", filter_position=2))
        await app.dispatch(self.event(False))
        existing_handler.assert_awaited_once()
        first_handler.assert_not_called()
        late_handler.assert_not_called()
        late.assert_not_called()

    async def test_declined_command_mutation_remains_visible_at_lane_entry(self):
        app = bt.App(self.bot)
        command, late, old_fallback = AsyncMock(), AsyncMock(), AsyncMock()
        condition = Mock(return_value=True)

        def register_during_command(message):
            app.on_message(bt.filters.MessageFilter(condition))(late)
            return False

        app.command("help", filter=bt.filters.MessageFilter(register_during_command))(command)
        app.on_message(old_fallback)
        # Snapshot is taken after a conditional command declines: the newly
        # registered ordinary filter is already present at traversal entry.
        await app.dispatch(self.event(False, text="/help"))
        late.assert_awaited_once()
        condition.assert_called_once()
        old_fallback.assert_not_called()
        command.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
