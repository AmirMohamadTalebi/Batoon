"""Deferred offline regression coverage for typed state-binding input validation."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import batoon as bt


class StateBindingInputBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, *, chat_id=-50, user_id=8, thread=1, **raw):
        return bt.Message.from_dict(self.bot, {
            "message_id": 7, "chat": {"id": chat_id, "type": "group"},
            "from": {"id": user_id}, "message_thread_id": thread, **raw,
        })

    def test_invalid_typed_message_chat_sender_or_identifier_never_gets_a_state_key(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        raw = {"from": {"id": 8}}

        class InvalidSender(bt.Message):
            @property
            def sender(self):
                return SimpleNamespace(id=8)

        cases = (
            (bt.Message(1, None, "plain", raw, self.bot), "chat and user"),
            (bt.Message(1, SimpleNamespace(id=-50), "plain", raw, self.bot), "chat and user"),
            (bt.Message(1, bt.Chat(True), "plain", raw, self.bot), "chat and user"),
            (bt.Message(True, bt.Chat(-50), "plain", raw, self.bot), "valid Message ID"),
            (bt.Message(1, bt.Chat(-50), "plain", None, self.bot), "valid Message data"),
            (InvalidSender(1, bt.Chat(-50), "plain", raw, self.bot), "chat and user"),
        )
        for event, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                app.state_for(event)
        self.assertEqual(store.mock_calls, [])
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_direct_callback_shape_is_redacted_before_any_lookup(self):
        store = AsyncMock(spec=bt.MemoryStateStore)
        app = bt.App(self.bot, state_store=store)
        raw = {"from": {"id": 8}, "message": self.message().raw}
        marker = "SYNTHETIC_PRIVATE_METADATA"
        for event in (
            bt.CallbackQuery({marker: 7}, None, raw, self.bot),
            bt.CallbackQuery("fixture", [marker], raw, self.bot),
            bt.CallbackQuery("fixture", "menu", marker, self.bot),
        ):
            with self.assertRaisesRegex(ValueError, "valid CallbackQuery data") as raised:
                app.state_for(event)
            self.assertNotIn(marker, str(raised.exception))
        self.assertEqual(store.mock_calls, [])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_forwarded_message_keys_use_current_sender_and_topics_share_chat_scope(self):
        app = bt.App(self.bot)
        button_message = self.message(user_id=99, thread=1, forward_from={"id": 77},
                                      forward_from_chat={"id": -66})
        click = bt.CallbackQuery.from_dict(self.bot, {
            "id": "fixture", "data": None, "from": {"id": 8}, "message": button_message.raw,
        })
        await app.state_for(click).set("same-chat")
        inbound = self.message(user_id=8, thread=2, forward_from={"id": 77}, forward_from_chat={"id": -66})
        self.assertEqual(await app.state_for(inbound).get(), bt.ConversationState("same-chat", {}))
        self.assertIsNone(await app.state_for(self.message(chat_id=-51, user_id=8)).get())
        self.assertIsNone(await app.state_for(self.message(user_id=99)).get())
        self.assertIsNone(await app.state.get(-66, 77))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_typed_current_bot_id_does_not_replace_anonymous_or_forwarded_identity(self):
        app = bt.App(self.bot)
        known = self.message(**{"from": {"id": 9, "is_bot": True}})
        await app.state_for(known).set("reported-id")
        self.assertEqual(await app.state.get(-50, 9), bt.ConversationState("reported-id", {}))
        anonymous = self.message(sender_chat={"id": -40}, forward_from={"id": 9})
        with self.assertRaisesRegex(ValueError, "not sender_chat"):
            app.state_for(anonymous)
        self.assertIsNone(await app.state.get(-40, 9))
        self.assertEqual(self.bot.mock_calls, [])
