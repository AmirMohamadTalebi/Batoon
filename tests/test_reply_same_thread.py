"""Deferred offline regressions for optional same-thread reply filters."""
import unittest
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import batoon as bt


ABSENT = object()


def body(chat_id, thread, *, text="ticket"):
    raw = {"message_id": 41, "chat": {"id": chat_id}, "text": text}
    if thread is not ABSENT:
        raw["message_thread_id"] = thread
    return raw


def event(current_chat=-5, current_thread=7, reply_chat=-5, reply_thread=7):
    current = body(current_chat, current_thread, text="/close")
    current["reply_to_message"] = body(reply_chat, reply_thread)
    return {"update_id": 17, "message": current}


class ReplySameThreadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, *args):
        return bt.Message.from_dict(self.bot, event(*args)["message"])

    def test_exact_same_chat_and_integer_topic_before_predicate(self):
        predicate = Mock(return_value=True)
        rule = bt.filters.reply_to(bt.filters.MessageFilter(predicate), same_thread=True)
        for thread in (0, 7, -9, 2**40):
            msg = self.message(-5, thread, -5, thread)
            self.assertTrue(rule.matches(msg))
            attached = predicate.call_args.args[0]
            self.assertEqual((attached.chat_id, attached.message_thread_id), (-5, thread))
            self.assertEqual(attached.text, "ticket")
        self.assertEqual(predicate.call_count, 4)
        for args in ((-5, 7, -5, 8), (-5, 7, -6, 7),
                     (-5, 7, True, 7), (False, 7, -5, 7)):
            self.assertFalse(rule.matches(self.message(*args)))
        self.assertEqual(predicate.call_count, 4)
        self.assertEqual(self.bot.mock_calls, [])

    def test_absent_null_and_malformed_thread_values_never_match(self):
        predicate = Mock(side_effect=AssertionError("predicate must not be evaluated"))
        rule = bt.filters.reply_to(bt.filters.MessageFilter(predicate), same_thread=True)
        for invalid in (ABSENT, None, False, True, "7", 7.0, [], {}):
            for current, original in ((invalid, invalid), (invalid, 7), (7, invalid)):
                self.assertFalse(rule.matches(self.message(-5, current, -5, original)))
        predicate.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_defaults_and_same_chat_compatibility(self):
        f = bt.filters
        default = f.reply_to(f.text("ticket"))
        old = f.reply_to(f.text("ticket"), same_chat=True)
        explicit_false = f.reply_to(f.text("ticket"), same_chat=True, same_thread=False)
        strict = f.reply_to(f.text("ticket"), same_chat=True, same_thread=True)
        for args, expected_same_chat in (
            ((-5, ABSENT, -5, ABSENT), True),
            ((-5, 7, -5, 8), True),
            ((-5, True, -5, "7"), True),
            ((-5, 7, -6, 7), False),
        ):
            msg = self.message(*args)
            self.assertTrue(default.matches(msg))
            self.assertEqual(old.matches(msg), expected_same_chat)
            self.assertEqual(explicit_false.matches(msg), expected_same_chat)
            self.assertFalse(strict.matches(msg))
        self.assertTrue(strict.matches(self.message(-5, 7, -5, 7)))
        self.assertFalse(f.reply_to(f.text("other"), same_thread=True).matches(self.message()))
        self.assertEqual(self.bot.mock_calls, [])

    def test_no_reply_or_invalid_attached_shape_never_calls_predicate(self):
        predicate = Mock(side_effect=AssertionError("must not evaluate"))
        rule = bt.filters.reply_to(bt.filters.MessageFilter(predicate), same_thread=True)
        for raw in (None, {}, [], {"message_id": 9}, body("not-id", 7)):
            current = body(-5, 7, text="/close")
            current["reply_to_message"] = raw
            self.assertFalse(rule.matches(bt.Message.from_dict(self.bot, current)))
        predicate.assert_not_called()

    async def test_real_command_routing_same_thread_only(self):
        command, fallback = AsyncMock(), AsyncMock()
        condition = bt.filters.reply_to(bt.filters.text("ticket"), same_thread=True)
        self.app.command("close", filter=condition)(command)
        self.app.on_message(fallback)
        for args in ((-5, 7, -6, 7), (-5, 7, -5, 8), (-5, 7, -5, None)):
            await self.app.dispatch(event(*args))
        command.assert_not_called()
        self.assertEqual(fallback.await_count, 3)
        await self.app.dispatch(event())
        command.assert_awaited_once()
        self.assertEqual(command.await_args.args[0].reply_id, 41)
        self.assertEqual(fallback.await_count, 3)
        self.assertEqual(self.bot.mock_calls, [])

    def test_option_requires_exact_boolean(self):
        for invalid in (None, 0, 1, "", [], object()):
            with self.assertRaisesRegex(TypeError, r"^reply_to\(\) same_thread must be a boolean"):
                bt.filters.reply_to(bt.filters.text, same_thread=invalid)

    def test_strict_thread_rejects_nonexact_overridden_coordinates(self):
        predicate = Mock(side_effect=AssertionError("predicate must not be evaluated"))
        rule = bt.filters.reply_to(bt.filters.MessageFilter(predicate), same_thread=True)
        msg = self.message(1, 1, 1, 1)
        for field in ("chat_id", "message_thread_id"):
            for values in ((True, 1), (1, True), (1.0, 1), (1, 1.0)):
                with self.subTest(field=field, values=values):
                    with patch.object(bt.Message, field, new_callable=PropertyMock) as coordinate:
                        coordinate.side_effect = values
                        self.assertFalse(rule.matches(msg))
                        self.assertEqual(coordinate.call_count, 2)
        predicate.assert_not_called()
        legacy = bt.filters.reply_to(bt.filters.text("ticket"), same_chat=True)
        with patch.object(bt.Message, "chat_id", new_callable=PropertyMock) as coordinate:
            coordinate.side_effect = (True, 1)
            self.assertTrue(legacy.matches(msg))
            self.assertEqual(coordinate.call_count, 2)
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
