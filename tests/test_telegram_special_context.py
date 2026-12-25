"""Deferred offline regressions: special Telegram chats must not reuse ordinary addresses."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramSpecialContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42}} if method == "sendMessage" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def raw(**fields):
        return {"message_id": 12, "date": 123, "chat": {"id": 42, "type": "private"},
                "from": {"id": 7, "is_bot": False, "first_name": "Fixture"}, "text": "2", **fields}

    async def test_bound_special_context_actions_and_local_addresses_fail_closed(self):
        app = bt.App(self.telegram)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        tracker = bt.MessageRevisionTracker()
        buffer = bt.MediaGroupBuffer()
        for marker in ("business_connection_id", "guest_query_id"):
            for value in ("synthetic-private-marker", "", None, False, 7, []):
                raw = self.raw(**{marker: value})
                message = bt.Message.from_dict(self.telegram, raw)
                self.assertIs(message.raw, raw)
                for method, args in (
                    (message.answer, ("test",)), (message.reply, ("test",)),
                    (message.reply_photo, ("synthetic-file",)),
                    (message.answer_location, (0.0, 0.0)),
                    (message.typing, ()), (message.delete, ()), (message.pin, ()),
                    (message.unpin, ()), (message.copy_to, (43,)), (message.forward_to, (43,)),
                    (message.edit_text, ("new text",)), (message.edit_reply_markup, (None,)),
                    (message.get_chat_info, ()), (message.get_sender_member, ()),
                ):
                    with self.assertRaisesRegex(ValueError, "ordinary Telegram chat") as caught:
                        await method(*args)
                    self.assertNotIn("synthetic-private-marker", str(caught.exception))
                for operation in (bt.MessageHandle.from_message, app.state_for, tracker.remember):
                    with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                        operation(message)
                with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                    buffer.collect(message, attachment=bt.PhotoSize("file", "unique", 1, 1))
                self.assertEqual(gate.admit(message).status, "no_current_actor")
        ordinary = bt.Message.from_dict(self.telegram, self.raw())
        self.assertEqual(gate.admit(ordinary).status, "permitted")
        self.assertEqual(tracker.compare(ordinary).status, "unknown")
        self.assertEqual(self.posts, [])

    async def test_dispatch_and_callback_answer_preserved_without_confusing_namespaces(self):
        app = bt.App(self.telegram)
        seen = []

        @app.on_message
        async def handler(message):
            seen.append(message.raw["business_connection_id"])

        raw = self.raw(business_connection_id="synthetic")
        update = app.parse_update({"update_id": 1, "message": raw})
        self.assertEqual(update.kind, "message")
        self.assertIsNone(update.context())
        await app.dispatch(update)
        self.assertEqual(seen, ["synthetic"])
        callback_raw = {"id": "test", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False}, "message": raw}
        callback = bt.CallbackQuery.from_dict(self.telegram, callback_raw)
        self.assertIsNone(callback.message)
        self.assertFalse(callback.is_for_message(12, chat_id=42))
        self.assertEqual(callback.sender_id, 7)
        with self.assertRaisesRegex(ValueError, "no valid attached message"):
            await callback.delete_attached_message()
        with self.assertRaisesRegex(ValueError, "valid attached Message"):
            app.state_for(callback)
        self.assertTrue(await callback.answer())
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"])

    async def test_prompt_binding_never_confuses_special_reply_or_prompt(self):
        binding = bt.PromptBinding(self.telegram, chat_id=42, prompt_id=11, user_id=7,
                                   field=bt.FormField.integer(minimum=0, maximum=3))
        prompt = {"message_id": 11, "date": 1, "chat": {"id": 42, "type": "private"}}
        ordinary = self.raw(reply_to_message=prompt)
        self.assertTrue(binding.decode(bt.Message.from_dict(self.telegram, ordinary)).ok)
        for marker in ("business_connection_id", "guest_query_id"):
            for payload in ({**ordinary, marker: "special"},
                            {**ordinary, "reply_to_message": {**prompt, marker: "special"}}):
                message = bt.Message.from_dict(self.telegram, payload)
                self.assertEqual(binding.decode(message).reason, "wrong_target")
                self.assertIsNone(message.reply_id)
        self.assertEqual(self.posts, [])

    async def test_bale_unchanged_and_raw_telegram_escape_remains_explicit(self):
        bale = bt.Message.from_dict(self.bale, self.raw(business_connection_id="fixture"))
        self.assertEqual(bt.MessageHandle.from_message(bale).chat_id, 42)
        self.assertTrue(await bale.delete())
        ordinary = bt.Message.from_dict(self.telegram, self.raw())
        handle = bt.MessageHandle.from_message(ordinary)
        for marker in ("business_connection_id", "guest_query_id"):
            for method, args in ((ordinary.answer, ("hello",)), (ordinary.edit_text, ("hello",)),
                                 (handle.edit_text, ("hello",))):
                with self.assertRaisesRegex(ValueError, "business or guest contexts"):
                    await method(*args, **{marker: "special"})
        self.assertTrue(await self.telegram.call("deleteMessage", chat_id=42, message_id=12,
                                                 business_connection_id="explicit-raw"))
        self.assertEqual(self.posts[-2:], [
            ("tapi.bale.ai", "deleteMessage", {"chat_id": 42, "message_id": 12}),
            ("api.telegram.org", "deleteMessage", {"chat_id": 42, "message_id": 12,
                                                    "business_connection_id": "explicit-raw"}),
        ])

    async def test_direct_message_topics_are_not_ordinary_forum_topics(self):
        app = bt.App(self.telegram)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        for raw in (
            self.raw(direct_messages_topic={"topic_id": 8}),
            self.raw(direct_messages_topic=None),
            self.raw(direct_messages_topic_id=8),
            self.raw(chat={"id": 42, "type": "supergroup", "is_direct_messages": True}),
            self.raw(chat={"id": 42, "type": "supergroup", "is_direct_messages": False}),
            self.raw(chat={"id": 42, "type": "supergroup", "is_direct_messages": None}),
        ):
            message = bt.Message.from_dict(self.telegram, raw)
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                await message.answer("not a forum topic")
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                await message.delete()
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                bt.MessageHandle.from_message(message)
            with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                app.state_for(message)
            self.assertEqual(gate.admit(message).status, "no_current_actor")
            callback_raw = {"id": "test", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False}, "message": raw}
            callback = bt.CallbackQuery.from_dict(self.telegram, callback_raw)
            self.assertIsNone(callback.message)
            self.assertIs(callback.raw["message"], raw)
            self.assertTrue(await callback.answer())
        ordinary = bt.Message.from_dict(self.telegram, self.raw())
        self.assertEqual(gate.admit(ordinary).status, "permitted")
        for method in (ordinary.answer, ordinary.edit_text, bt.MessageHandle.from_message(ordinary).edit_text):
            with self.assertRaisesRegex(ValueError, "direct-message topics"):
                await method("hello", direct_messages_topic_id=8)
        bale = bt.Message.from_dict(self.bale, self.raw(direct_messages_topic={"topic_id": 8},
                                                        chat={"id": 42, "is_direct_messages": True}))
        self.assertEqual(bt.MessageHandle.from_message(bale).chat_id, 42)
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"] * 6)
        await self.telegram.call("sendMessage", chat_id=42, text="explicit raw", direct_messages_topic_id=8)
        self.assertEqual(self.posts[-1][2]["direct_messages_topic_id"], 8)

    def test_handle_topic_marker_and_positive_id_are_required_before_snapshot(self):
        for fields in ({"is_topic_message": True}, {"is_topic_message": False},
                       {"is_topic_message": None}, {"message_thread_id": 0}, {"message_thread_id": -1},
                       {"message_thread_id": True}, {"message_thread_id": "1"}):
            message = bt.Message.from_dict(self.telegram, self.raw(**fields))
            with self.assertRaises((ValueError, TypeError)):
                bt.MessageHandle.from_message(message)
        for topic in (0, -1):
            with self.assertRaisesRegex(ValueError, "positive topic ID"):
                bt.MessageHandle(self.telegram, chat_id=42, message_id=12, thread_id=topic)
            with self.assertRaisesRegex(ValueError, "positive topic ID"):
                bt.MessageHandle.from_dict(self.telegram, {"schema_version": 2, "platform": "telegram",
                                                         "chat_id": 42, "message_id": 12, "thread_id": topic})
            self.assertEqual(bt.MessageHandle(self.bale, chat_id=42, message_id=12, thread_id=topic).thread_id, topic)
        native = bt.Message.from_dict(self.telegram, self.raw(is_topic_message=True, message_thread_id=8))
        handle = bt.MessageHandle.from_message(native)
        self.assertEqual(bt.MessageHandle.from_dict(self.telegram, handle.to_dict()).thread_id, 8)
        self.assertEqual(self.posts, [])
