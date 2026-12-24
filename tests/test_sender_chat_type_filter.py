"""Deferred offline regressions for reported sender chat type filtering."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def event(**fields):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": -82, "type": "group"}, **fields}}


class SenderChatTypeFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_exact_current_sender_chat_type_not_destination_or_forwarded_origin(self):
        f = bt.filters
        current = {"id": -9, "type": "channel"}
        message = self.message(sender_chat=current, **{"from": {"id": 82}},
                               forward_from_chat={"id": -5, "type": "group"})
        self.assertTrue(f.group.matches(message))
        self.assertFalse(f.channel.matches(message))
        self.assertTrue(f.sender_chat_type("channel").matches(message))
        self.assertFalse(f.sender_chat_type("group").matches(message))
        self.assertTrue(f.sender_chat_id(-9).matches(message))
        self.assertIsNone(message.sender)
        self.assertIs(message.raw["sender_chat"], current)
        self.assertFalse(f.sender_chat_type("channel").matches(
            self.message(forward_from_chat=current, **{"from": {"id": 82}}),
        ))
        self.assertFalse(f.sender_chat_type("channel").matches(
            self.message(chat={"id": -82, "type": "channel"}),
        ))
        self.assertEqual(self.bot.mock_calls, [])

    def test_exact_future_and_unicode_labels_without_implicit_normalization(self):
        f = bt.filters
        for label in ("channel", "future-type", "نوع آینده", " channel ", "😀" * 128):
            message = self.message(sender_chat={"id": 0, "type": label})
            self.assertTrue(f.sender_chat_type(label).matches(message))
            if len(label) < 128:
                self.assertFalse(f.sender_chat_type(label + " ").matches(message))
        self.assertFalse(f.sender_chat_type("channel").matches(
            self.message(sender_chat={"id": -9, "type": "CHANNEL"}),
        ))
        self.assertFalse(f.sender_chat_type("channel").matches(
            self.message(sender_chat={"id": -9, "type": " channel "}),
        ))

    def test_missing_and_malformed_sender_chat_never_infer(self):
        f = bt.filters
        for raw in (None, {}, [], False, {"id": True, "type": "channel"},
                    {"id": "7", "type": "channel"}, {"id": 7}, {"id": 7, "type": 3},
                    {"id": 7, "type": ""}, {"id": 7, "type": " "},
                    {"id": 7, "type": "PRIVATE-MARKER\ud800"}, {"id": 7, "type": "x" * 129}):
            message = self.message(sender_chat=raw, **{"from": {"id": 82}},
                                   forward_from_chat={"id": -9, "type": "channel"})
            self.assertFalse(f.sender_chat_type("channel").matches(message))
        self.assertFalse(f.sender_chat_type("channel").matches(self.message()))
        self.assertEqual(self.bot.mock_calls, [])

    def test_custom_accessor_read_once_and_exact_typed_checks(self):
        accesses = []
        values = (
            bt.Chat(-9, "channel"), bt.Chat(True, "channel"), bt.Chat(-9, "PRIVATE-MARKER\ud800"),
            bt.Chat(-9, 7), object(), None,
        )

        class CustomMessage(bt.Message):
            @property
            def sender_chat(self):
                index = len(accesses)
                accesses.append(index)
                return values[index]

        message = CustomMessage(41, bt.Chat(-82), None, {}, self.bot)
        rule = bt.filters.sender_chat_type("channel")
        self.assertEqual([rule.matches(message) for _ in values], [True, False, False, False, False, False])
        self.assertEqual(accesses, list(range(len(values))))

    def test_neutral_config_and_uncalled_factory_guard(self):
        class StrSubclass(str):
            pass
        f = bt.filters
        for invalid in (None, True, 1, [], StrSubclass("channel")):
            with self.assertRaises(TypeError):
                f.sender_chat_type(invalid)
        for invalid in ("", " ", "PRIVATE-MARKER\ud800", "x" * 129, "😀" * 129):
            with self.assertRaises(ValueError) as caught:
                f.sender_chat_type(invalid)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            self.app.on_message(f.sender_chat_type)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(f.sender_chat_type)

    async def test_real_group_route_and_fallback_for_other_sender_shapes(self):
        f = bt.filters
        handler, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(f.group & f.sender_chat_type("channel"))(handler)
        self.app.on_message(fallback)
        for raw in (
            event(**{"from": {"id": 82}},
                  forward_from_chat={"id": -9, "type": "channel"}),
            event(sender_chat={"id": -9, "type": "group"}),
            event(sender_chat={"id": True, "type": "channel"}),
            event(chat={"id": 7, "type": "private"}, sender_chat={"id": -9, "type": "channel"}),
        ):
            await self.app.dispatch(raw)
        handler.assert_not_called()
        self.assertEqual(fallback.await_count, 4)
        await self.app.dispatch(event(sender_chat={"id": -9, "type": "channel"}))
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].sender_chat.type, "channel")
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
