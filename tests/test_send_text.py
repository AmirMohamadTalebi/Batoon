"""Typed direct text sending; all exchanges use HTTPX MockTransport."""
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class ExampleMessage(bt.Message):
    """Keep checking the existing reply() subtype contract."""


class SendTextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.result = {
            "message_id": 24, "chat": {"id": 42, "type": "private"}, "text": "نمونه",
            "extra_wire_field": {"untouched": [1, None, "آ"]},
        }
        self.payload = {"ok": True, "result": self.result}

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            if request.url.path.endswith("/editMessageText"):
                return httpx.Response(200, json={"ok": True, "result": True})
            return httpx.Response(self.status, json=self.payload)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_typed_direct_call_and_kwargs_use_one_existing_send_message(self):
        menu = bt.ReplyKeyboardMarkup().row("راهنما")
        with patch.object(self.bot, "send_message", wraps=self.bot.send_message) as wrapped:
            sent = await self.bot.send_text(
                "@example", "نمونه", reply_to_message_id=11, message_thread_id=12, reply_markup=menu,
            )
        wrapped.assert_awaited_once_with(
            "@example", "نمونه", reply_to_message_id=11, message_thread_id=12, reply_markup=menu,
        )
        self.assertIsInstance(sent, bt.Message)
        self.assertEqual(sent.raw, self.result)
        self.assertEqual((sent.message_id, sent.chat.id, sent.update_id), (24, 42, None))
        self.assertEqual(self.calls, [("sendMessage", {
            "chat_id": "@example", "text": "نمونه", "reply_to_message_id": 11,
            "message_thread_id": 12, "reply_markup": {"keyboard": [["راهنما"]]},
        })])

    async def test_direct_text_result_can_edit_the_sent_message_without_manual_reconstruction(self):
        sent = await self.bot.send_text(42, "نمونه")
        self.assertIs(await sent.edit_text("ویرایش شد"), True)
        self.assertEqual(self.calls, [
            ("sendMessage", {"chat_id": 42, "text": "نمونه"}),
            ("editMessageText", {"chat_id": 42, "message_id": 24, "text": "ویرایش شد"}),
        ])

    async def test_bad_success_shapes_are_rejected_once_without_coercion(self):
        invalid_results = (
            None, False, ["not a message"], {"message_id": 24}, {"chat": {"id": 42}},
            {"message_id": True, "chat": {"id": 42}}, {"message_id": 24, "chat": {"id": "42"}},
        )
        for raw in invalid_results:
            with self.subTest(result=raw):
                self.payload["result"] = raw
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "sendMessage"):
                    await self.bot.send_text(42, "نمونه")
                self.assertEqual(self.calls[before:], [("sendMessage", {"chat_id": 42, "text": "نمونه"})])

    async def test_raw_send_message_still_preserves_partial_dicts(self):
        for raw in ({"message_id": 24, "legacy": {}}, {}):
            self.payload["result"] = raw
            self.assertEqual(await self.bot.send_message(42, "نمونه"), raw)
        self.assertEqual([method for method, _ in self.calls], ["sendMessage", "sendMessage"])

    async def test_existing_reply_subclass_and_reply_defaults_unchanged(self):
        inbound = ExampleMessage.from_dict(self.bot, {
            "message_id": 12, "chat": {"id": 42}, "message_thread_id": 13,
        }, update_id=22)
        sent = await inbound.reply("نمونه")
        self.assertIs(type(sent), ExampleMessage)
        self.assertEqual(sent.raw, self.result)
        self.assertIsNone(sent.update_id)
        self.assertEqual(self.calls, [("sendMessage", {
            "chat_id": 42, "text": "نمونه", "reply_to_message_id": 12, "message_thread_id": 13,
        })])

    async def test_bound_text_does_not_return_message_from_wrong_chat_or_retry(self):
        for result_type in (bt.Message, ExampleMessage):
            inbound = result_type.from_dict(self.bot, {"message_id": 12, "chat": {"id": 42}})
            for send in (inbound.answer, inbound.reply):
                self.payload["result"] = {**self.result, "chat": {"id": 711}}
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "requested destination") as failed:
                    await send("نمونه")
                self.assertNotIn("711", str(failed.exception))
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(self.calls[-1][1]["chat_id"], 42)

        self.payload["result"] = self.result
        sent = await inbound.answer("نمونه")
        self.assertIs(type(sent), ExampleMessage)
        self.assertEqual(sent.chat.id, 42)

    async def test_direct_numeric_text_validates_destination_without_changing_raw_or_username(self):
        mismatched = {**self.result, "chat": {"id": 711}}
        self.payload["result"] = mismatched
        with self.assertRaisesRegex(bt.ResponseError, "requested destination") as failed:
            await self.bot.send_text(42, "نمونه")
        self.assertNotIn("711", str(failed.exception))
        self.assertEqual(self.calls, [("sendMessage", {"chat_id": 42, "text": "نمونه"})])

        self.assertEqual(await self.bot.send_message(42, "نمونه"), mismatched)
        self.assertEqual((await self.bot.send_text("@sample", "نمونه")).chat.id, 711)
        self.assertEqual([body["chat_id"] for _, body in self.calls], [42, 42, "@sample"])

    async def test_bound_text_keeps_destination_check_for_an_overridden_client(self):
        inbound = ExampleMessage.from_dict(self.bot, {"message_id": 12, "chat": {"id": 42}})
        mismatched = bt.Message.from_dict(self.bot, {**self.result, "chat": {"id": 711}})
        with patch.object(self.bot, "send_text", return_value=mismatched) as overridden:
            with self.assertRaisesRegex(bt.ResponseError, "requested destination"):
                await inbound.reply("نمونه")
        overridden.assert_awaited_once_with(42, "نمونه", reply_to_message_id=12)
        self.assertEqual(self.calls, [])

    async def test_bound_text_reports_malformed_adapter_receipt_without_retries(self):
        for message_class in (bt.Message, ExampleMessage):
            inbound = message_class.from_dict(self.bot, {"message_id": 12, "chat": {"id": 42}})
            for receipt in (None, self.result, message_class(True, bt.Chat(42), None, {}, self.bot),
                            message_class("private-ref", bt.Chat(42), None, {}, self.bot)):
                for action, expected_kwargs in ((inbound.answer, {}), (inbound.reply, {"reply_to_message_id": 12})):
                    with self.subTest(receipt_type=type(receipt), action=action.__name__):
                        with patch.object(self.bot, "send_text", return_value=receipt) as overridden:
                            with self.assertRaisesRegex(bt.ResponseError, "valid message ID") as caught:
                                await action("نمونه")
                            overridden.assert_awaited_once_with(42, "نمونه", **expected_kwargs)
                        self.assertIsNone(caught.exception.__context__)
                        self.assertNotIn("private-ref", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_bound_subclass_reconstruction_preserves_adapted_message_identity(self):
        inbound = ExampleMessage.from_dict(self.bot, {"message_id": 12, "chat": {"id": 42}})
        for raw_override in ({"chat": {"id": 711}}, {"message_id": 25}):
            adapted = bt.Message(24, bt.Chat(42), "نمونه",
                                 {**self.result, **raw_override}, self.bot)
            with patch.object(self.bot, "send_text", return_value=adapted) as overridden:
                with self.assertRaisesRegex(bt.ResponseError, "inconsistent message identity"):
                    await inbound.answer("نمونه")
                overridden.assert_awaited_once_with(42, "نمونه")
        consistent = bt.Message.from_dict(self.bot, self.result)
        with patch.object(self.bot, "send_text", return_value=consistent) as overridden:
            sent = await inbound.answer("نمونه")
            self.assertIs(type(sent), ExampleMessage)
            self.assertEqual((sent.chat.id, sent.message_id), (42, 24))
            overridden.assert_awaited_once_with(42, "نمونه")
        self.assertEqual(self.calls, [])

    async def test_bound_text_rejects_invalid_chat_before_invoking_overridden_client(self):
        with patch.object(self.bot, "send_text") as overridden:
            for invalid_chat in ("@example", "42", False, 42.0):
                inbound = ExampleMessage.from_dict(self.bot, {"message_id": 9, "chat": {"id": invalid_chat}})
                for method in (inbound.answer, inbound.reply):
                    with self.subTest(chat_type=type(invalid_chat), method=method.__name__):
                        with self.assertRaisesRegex(TypeError, "integer chat ID"):
                            await method("نمونه")
            overridden.assert_not_called()
        self.assertEqual(self.calls, [])

    async def test_bound_reply_requires_source_id_only_for_implicit_quote(self):
        sent = bt.Message.from_dict(self.bot, self.result)
        with patch.object(self.bot, "send_text", return_value=sent) as overridden:
            for bad_id in (False, "9", None):
                message = bt.Message.from_dict(self.bot, {
                    "message_id": bad_id, "chat": {"id": 42}, "message_thread_id": 13,
                })
                with self.assertRaisesRegex(TypeError, "integer message ID"):
                    await message.reply("نمونه")
                with self.assertRaisesRegex(ValueError, "inherited topic"):
                    await message.reply("نمونه", message_thread_id=None)
            overridden.assert_not_called()

            self.assertIs(await message.reply("نمونه", reply_to_message_id=7, message_thread_id=14), sent)
            self.assertIs(await message.reply("نمونه", reply_to_message_id=None), sent)
            self.assertIs(await message.answer("نمونه"), sent)
            self.assertEqual(overridden.await_count, 3)
            self.assertEqual([entry.kwargs for entry in overridden.await_args_list], [
                {"reply_to_message_id": 7, "message_thread_id": 14},
                {"reply_to_message_id": None, "message_thread_id": 13},
                {"message_thread_id": 13},
            ])
        self.assertEqual(self.calls, [])

    async def test_bound_text_rejects_bad_text_before_custom_client(self):
        message = bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": 42}})
        sent = bt.Message.from_dict(self.bot, self.result)
        with patch.object(self.bot, "send_text", return_value=sent) as overridden:
            for bad, expected in ((None, TypeError), (42, TypeError), ("", ValueError),
                                  (" \t", ValueError), ("synthetic-private\ud800", ValueError)):
                for method in (message.answer, message.reply):
                    with self.subTest(bad_type=type(bad), method=method.__name__):
                        with self.assertRaisesRegex(expected, "text") as caught:
                            await method(bad)
                        self.assertNotIn("synthetic-private", str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)
            overridden.assert_not_called()
            self.assertIs(await message.answer("  سلام  "), sent)
            overridden.assert_awaited_once_with(42, "  سلام  ")
        self.assertEqual(self.calls, [])

    async def test_bound_text_explicit_reply_and_topic_ids_are_checked_before_override(self):
        message = bt.Message.from_dict(self.bot, {
            "message_id": 9, "chat": {"id": 42}, "message_thread_id": 13,
        })
        sent = bt.Message.from_dict(self.bot, self.result)
        with patch.object(self.bot, "send_text", return_value=sent) as overridden:
            for field in ("reply_to_message_id", "message_thread_id"):
                for bad in (False, "9", 9.0, {}):
                    for method in (message.answer, message.reply):
                        with self.subTest(field=field, bad_type=type(bad), method=method.__name__):
                            with self.assertRaisesRegex(TypeError, field):
                                await method("نمونه", **{field: bad})
            overridden.assert_not_called()
            self.assertIs(await message.reply("نمونه", reply_to_message_id=None, message_thread_id=14), sent)
            overridden.assert_awaited_once_with(42, "نمونه", reply_to_message_id=None, message_thread_id=14)
        self.assertEqual(self.calls, [])

    async def test_bound_text_never_drops_malformed_or_explicitly_omitted_inherited_topic(self):
        for malformed_topic in (True, "13", {}, 13.0):
            message = bt.Message.from_dict(self.bot, {
                "message_id": 9, "chat": {"id": 42}, "message_thread_id": malformed_topic,
            })
            self.assertIsNone(message.message_thread_id)  # Inspection is still tolerant.
            for method in (message.answer, message.reply):
                with self.subTest(topic=malformed_topic, method=method.__name__):
                    with self.assertRaisesRegex(TypeError, "topic ID"):
                        await method("نمونه")
        message = bt.Message.from_dict(self.bot, {
            "message_id": 9, "chat": {"id": 42}, "message_thread_id": 13,
        })
        for method in (message.answer, message.reply):
            with self.assertRaisesRegex(ValueError, "inherited topic"):
                await method("نمونه", message_thread_id=None)
        self.assertEqual(self.calls, [])

        await message.answer("نمونه")
        await message.reply("نمونه", message_thread_id=14, reply_to_message_id=10)
        await self.bot.send_text(42, "ارسال مستقیم")
        self.assertEqual(self.calls, [
            ("sendMessage", {"chat_id": 42, "text": "نمونه", "message_thread_id": 13}),
            ("sendMessage", {"chat_id": 42, "text": "نمونه", "message_thread_id": 14,
                             "reply_to_message_id": 10}),
            ("sendMessage", {"chat_id": 42, "text": "ارسال مستقیم"}),
        ])

    async def test_api_rejection_propagates_without_retry(self):
        self.status = 429
        self.payload = {
            "ok": False, "error_code": 429, "description": "Synthetic rate limit",
            "parameters": {"retry_after": 8},
        }
        with self.assertRaises(bt.APIError) as error:
            await self.bot.send_text(42, "نمونه")
        self.assertEqual(error.exception.retry_after, 8)
        self.assertEqual(self.calls, [("sendMessage", {"chat_id": 42, "text": "نمونه"})])
