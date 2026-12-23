"""Deferred offline regressions for contradictory typed send topic receipts."""
import json
import unittest
from unittest.mock import Mock, patch

import httpx

import batoon as bt


class TypedSendTopicReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.raw = {"message_id": 41, "chat": {"id": 42, "type": "private"}}

        def reply(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.raw})

        http = httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_reported_conflicting_topic_is_not_a_usable_typed_receipt(self):
        calls = (
            ("sendMessage", self.bot.send_text, (42, "نمونه"), {}),
            ("sendPhoto", self.bot.send_photo, (42, "fixture-id"), {}),
            ("sendVoice", self.bot.send_voice, ("@fixture", "fixture-id"), {}),
            ("sendInvoice", self.bot.send_invoice, (42,), {
                "title": "Sample", "description": "Fixture", "payload": "synthetic",
                "provider_token": "fixture-only", "prices": [bt.LabeledPrice("Sample", 1)],
            }),
        )
        for operation, send, args, kwargs in calls:
            for returned in (71, False, "private-fixture"):
                with self.subTest(operation=operation, returned_type=type(returned)):
                    self.raw["message_thread_id"] = returned
                    before = len(self.calls)
                    with self.assertRaisesRegex(bt.ResponseError, f"^{operation}.*requested topic") as error:
                        await send(*args, **kwargs, message_thread_id=7)
                    self.assertNotIn("private-fixture", str(error.exception))
                    self.assertIsNone(error.exception.__context__)
                    self.assertEqual(len(self.calls), before + 1)
                    self.assertEqual(self.calls[-1][0], operation)
                    self.assertEqual(self.calls[-1][1]["message_thread_id"], 7)

        self.assertEqual(await self.bot.send_message(42, "نمونه", message_thread_id=7), self.raw)

    async def test_no_contradiction_keeps_optional_topic_and_raw_result(self):
        for observed in ({}, {"message_thread_id": None}, {"message_thread_id": 7}):
            self.raw = {**{k: v for k, v in self.raw.items() if k != "message_thread_id"}, **observed}
            for send, value in ((self.bot.send_text, "نمونه"), (self.bot.send_photo, "fixture-id")):
                sent = await send(42, value, message_thread_id=7)
                self.assertEqual(sent.raw, self.raw)
        self.raw["message_thread_id"] = 19
        sent = await self.bot.send_photo(42, "fixture-id")
        self.assertEqual(sent.message_thread_id, 19)

    async def test_bound_receipts_from_custom_senders_use_actual_requested_topic(self):
        class DerivedMessage(bt.Message):
            pass

        incoming = DerivedMessage.from_dict(
            self.bot, {"message_id": 9, "chat": {"id": 42}, "message_thread_id": 7},
        )
        self.raw["message_thread_id"] = 22
        adapted = bt.Message.from_dict(self.bot, self.raw)
        with patch.object(self.bot, "send_text", return_value=adapted) as send:
            with self.assertRaisesRegex(bt.ResponseError, "requested topic"):
                await incoming.reply("نمونه")
            send.assert_awaited_once_with(42, "نمونه", reply_to_message_id=9, message_thread_id=7)

        with patch.object(self.bot, "send_photo", return_value=adapted) as send:
            with self.assertRaisesRegex(bt.ResponseError, "requested topic"):
                await incoming.reply_photo("fixture-id")
            send.assert_awaited_once_with(42, "fixture-id", reply_to_message_id=9, message_thread_id=7)
        with patch.object(self.bot, "send_photo", return_value=adapted) as send:
            self.assertIs(await incoming.reply_photo("fixture-id", message_thread_id=22), adapted)
            send.assert_awaited_once_with(42, "fixture-id", reply_to_message_id=9, message_thread_id=22)

        legacy = Mock(spec=bt.Message)
        with patch.object(self.bot, "send_photo", return_value=legacy) as send:
            self.assertIs(await incoming.answer_photo("fixture-id"), legacy)
            send.assert_awaited_once_with(42, "fixture-id", message_thread_id=7)
        self.assertEqual(self.calls, [])

    async def test_bound_text_subclass_cannot_hide_reported_topic_by_reconstructing(self):
        class MinimalMessage(bt.Message):
            @classmethod
            def from_dict(cls, bot, data, *, update_id=None):
                # A subtype can choose to retain only part of the received metadata.
                selected = {key: value for key, value in data.items() if key != "message_thread_id"}
                return super().from_dict(bot, selected, update_id=update_id)

        incoming = MinimalMessage(9, bt.Chat(42), None, {"message_thread_id": 7}, self.bot)
        reported = bt.Message.from_dict(self.bot, {**self.raw, "message_thread_id": 22})
        with patch.object(self.bot, "send_text", return_value=reported) as send:
            with self.assertRaisesRegex(bt.ResponseError, "requested topic"):
                await incoming.reply("نمونه")
            send.assert_awaited_once_with(42, "نمونه", reply_to_message_id=9, message_thread_id=7)
        self.assertEqual(self.calls, [])
