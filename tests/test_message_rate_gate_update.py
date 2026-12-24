import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt

NS = 1_000_000_000


class MessageRateGateUpdateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.now = 0
        clock = patch("batoon.message_rate_gate.monotonic_ns", side_effect=lambda: self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def update(self, kind="message", *, user=71, chat=82, **fields):
        body = {"message_id": 1, "chat": {"id": chat}, "from": {"id": user}, **fields}
        if kind == "callback_query":
            body = {"id": "click", "data": "choice", "from": {"id": user},
                    "message": {"message_id": 1, "chat": {"id": chat}, "from": {"id": 999}}, **fields}
        return bt.Update.from_dict(self.bot, {"update_id": 5, kind: body})

    async def test_same_budget_ordinary_edited_callback_and_direct(self):
        gate = bt.MessageRateGate(max_events=2, window_seconds=10)
        ordinary = self.update()
        self.assertEqual(gate.admit(ordinary.message).status, "permitted")
        self.assertEqual(gate.admit_update(self.update("edited_message")).status, "permitted")
        callback = self.update("callback_query")
        limited = gate.admit_update(callback)
        self.assertEqual((limited.status, limited.retry_after_seconds), ("limited", 10))
        self.assertEqual(gate.admit_callback(callback.callback_query).status, "limited")
        self.assertEqual(gate.admit_update(self.update(user=999)).status, "permitted")
        self.assertEqual(gate.admit_update(self.update(chat=83)).status, "permitted")
        self.now = 10*NS
        self.assertEqual(gate.admit_update(callback).status, "permitted")
        self.assertFalse(self.bot.mock_calls)

    async def test_reject_unsupported_invalid_before_clock_or_budget(self):
        class CustomDict(dict):
            pass

        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        body = {"message_id": 9, "chat": {"id": 42}, "from": {"id": 7}}
        message = bt.Message.from_dict(self.bot, body)
        pre = {"id": "invoice", "from": {"id": 71}, "currency": "IRR", "total_amount": 10,
               "invoice_payload": "synthetic"}
        for update in (
            bt.Update(5, None, {}), bt.Update(True, message, {}), bt.Update(5, None, {"message": body}),
            bt.Update(5, message, {"update_id": 7}),
            bt.Update.from_dict(self.bot, {"update_id": 5, "pre_checkout_query": pre}),
            self.update(sender_chat={"id": 88}), self.update(user=True), self.update(user=2**63),
            self.update(chat=2**63), self.update(**{"from": CustomDict(id=71)}),
            self.update("callback_query", message=None),
            self.update("callback_query", **{"from": CustomDict(id=71)}),
            self.update("callback_query", message=CustomDict(message_id=1, chat={"id": 82})),
        ):
            self.assertEqual(gate.admit_update(update).status, "no_current_actor")
        with self.assertRaises(TypeError):
            gate.admit_update(message)
        self.clock.assert_not_called()
        self.assertEqual(gate.admit_update(self.update()).status, "permitted")
        self.clock.assert_called_once()

    async def test_only_one_context_and_attachment_read(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        context_calls, attachment_calls = [], []
        original_context = bt.Update.context
        original_message = bt.CallbackQuery.message.fget

        def context(update):
            context_calls.append(1)
            return original_context(update)

        def attachment(callback):
            attachment_calls.append(1)
            return original_message(callback)

        update = self.update("callback_query")
        with patch.object(bt.Update, "context", context), patch.object(bt.CallbackQuery, "message", property(attachment)):
            self.assertEqual(gate.admit_update(update).status, "permitted")
        self.assertEqual(context_calls, [1])
        self.assertEqual(attachment_calls, [1])
        self.clock.assert_called_once()

    async def test_explicit_host_admission_before_dispatch(self):
        gate = bt.MessageRateGate(max_events=1, window_seconds=10)
        app = bt.App(self.bot)
        calls = []

        @app.on_message()
        async def message(event):
            calls.append("message")

        @app.on_callback()
        async def callback(event):
            calls.append("callback")

        for update in (self.update(), self.update("callback_query"), self.update(user=72)):
            decision = gate.admit_update(update)
            if decision.status == "permitted":
                await app.dispatch(update)
        self.assertEqual(calls, ["message", "message"])
        self.assertEqual(self.clock.call_count, 3)
        self.assertFalse(self.bot.mock_calls)
