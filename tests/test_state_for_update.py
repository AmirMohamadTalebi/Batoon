import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import batoon as bt


class StateForUpdateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.store = AsyncMock(spec=bt.StateStore)
        self.app = bt.App(self.bot, state_store=self.store)

    def update(self, kind="message", *, bot=None, user=71, chat=82, thread=3, **fields):
        if bot is None:
            bot = self.bot
        body = {"message_id": 1, "chat": {"id": chat}, "from": {"id": user},
                "message_thread_id": thread, **fields}
        if kind == "callback_query":
            body = {"id": "click", "data": "choice", "from": {"id": user},
                    "message": {"message_id": 1, "chat": {"id": chat}, "from": {"id": 999},
                                "message_thread_id": thread}, **fields}
        return bt.Update.from_dict(bot, {"update_id": 5, kind: body})

    async def test_native_lanes_share_existing_state_and_bind_without_io(self):
        for kind in ("message", "edited_message", "callback_query"):
            bound = self.app.state_for_update(self.update(kind, thread=7))
            self.assertIsInstance(bound, bt.BoundState)
            self.assertEqual(bound._key, (82, 71))
            self.assertIs(bound._store, self.store)
        self.assertEqual(self.app.state_for_update(self.update(thread=9))._key, (82, 71))
        self.assertEqual(self.app.state_for_update(self.update("callback_query", user=72))._key, (82, 72))
        self.assertFalse(self.store.mock_calls)
        self.assertFalse(self.bot.mock_calls)
        self.store.get.return_value = None
        await bound.get()
        self.store.get.assert_awaited_once_with(82, 71)

    async def test_unsupported_inconsistent_and_foreign_events_fail_without_io(self):
        foreign = AsyncMock(spec=bt.Bot)
        body = {"message_id": 1, "chat": {"id": 82}, "from": {"id": 71}}
        message = bt.Message.from_dict(self.bot, body)
        pre = {"id": "payment", "from": {"id": 71}, "currency": "IRR", "total_amount": 10,
               "invoice_payload": "synthetic"}
        for update in (
            bt.Update(5, None, {}), bt.Update(5, None, {"message": body}),
            bt.Update(5, message, {"update_id": 6}), bt.Update(5, replace(message, update_id=6), {}),
            bt.Update.from_dict(self.bot, {"update_id": 5, "pre_checkout_query": pre}),
            self.update(bot=foreign), self.update("edited_message", bot=foreign), self.update("callback_query", bot=foreign),
            self.update(user=True), self.update(sender_chat={"id": 71}),
            self.update("callback_query", message={}),
        ):
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
        with self.assertRaises(TypeError):
            self.app.state_for_update(message)
        self.assertFalse(self.store.mock_calls)
        self.assertFalse(self.bot.mock_calls)
        self.assertFalse(foreign.mock_calls)

    async def test_native_attachment_accessor_and_existing_bound_owner_rechecked(self):
        update = self.update("callback_query")
        def unexpected(_):
            raise AssertionError("replaced property must not run")
        with patch.object(bt.CallbackQuery, "message", property(unexpected)):
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
        # Native accessor calls the usual factory; existing binding still checks ownership.
        foreign = AsyncMock(spec=bt.Bot)
        attached = bt.Message.from_dict(foreign, {
            "message_id": 1, "chat": {"id": 82}, "from": {"id": 999}
        })
        with patch.object(bt.Message, "_from_optional_dict", return_value=attached):
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
        self.assertFalse(self.store.mock_calls)
        self.assertFalse(self.bot.mock_calls)
        self.assertFalse(foreign.mock_calls)

    async def test_builtin_binding_detects_context_key_disagreement(self):
        update = self.update()
        context = update.context()
        false_context = bt.UpdateContext._create("message", sender_id=99, chat_id=82, message_id=1)
        with patch.object(bt.Update, "context", return_value=false_context):
            with self.assertRaises(ValueError):
                self.app.state_for_update(update)
        self.assertEqual(self.app.state_for_update(update)._key, (context.chat_id, context.sender_id))
        self.assertFalse(self.store.mock_calls)
