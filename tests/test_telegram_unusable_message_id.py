"""Deferred offline regression coverage for Telegram's unusable message ID 0."""
import json
from pathlib import Path
import unittest

import httpx

import batoon as bt


class TelegramUnusableMessageIdTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            result = ({"message_id": 0, "chat": {"id": 42, "type": "private"}, "text": body["text"]}
                      if method == "sendMessage" else True)
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def message(self, bot, mid):
        return bt.Message.from_dict(bot, {"message_id": mid, "chat": {"id": 42, "type": "private"}, "text": "x"})

    async def test_reported_zero_send_remains_inspectable_but_bound_actions_stop(self):
        sent = await self.telegram.send_text(42, "first")
        self.assertEqual(sent.message_id, 0)
        self.assertEqual(sent.raw["message_id"], 0)
        self.assertEqual(len(self.posts), 1)
        for msg in (sent, self.message(self.telegram, -1)):
            for operation, args, kwargs in (
                (msg.reply, ("x",), {}),
                (msg.reply, ("x",), {"reply_to_message_id": None}),
                (msg.reply, ("x",), {"reply_to_message_id": 12}),
                (msg.reply_photo, (Path("never-open.jpg"),), {"reply_to_message_id": 12}),
                (msg.reply_document, ("id",), {}),
                (msg.reply_media_group, ([bt.AlbumPhoto("a"), bt.AlbumVideo("b")],), {}),
                (msg.edit_text, ("changed",), {}),
                (msg.edit_caption, ("changed",), {}),
                (msg.edit_reply_markup, (None,), {}),
                (msg.delete, (), {}),
                (msg.pin, (), {}),
                (msg.unpin, (), {}),
                (msg.forward_to, (43,), {}),
                (msg.copy_to, (43,), {}),
            ):
                with self.subTest(operation=operation.__name__), self.assertRaisesRegex(ValueError, "positive message ID"):
                    await operation(*args, **kwargs)
        self.assertEqual(len(self.posts), 1)
        await sent.answer("unquoted")
        self.assertIs(await sent.typing(), True)
        self.assertEqual(len(self.posts), 3)
        self.assertNotIn("reply_parameters", self.posts[1][2])

    async def test_invalid_translated_reply_id_rejected_not_general_raw_call(self):
        for mid in (0, -1):
            with self.assertRaisesRegex(ValueError, "must be positive"):
                await self.telegram.send_text(42, "x", reply_to_message_id=mid)
            with self.assertRaisesRegex(ValueError, "must be positive"):
                await self.telegram.send_photo(42, Path("never-open.jpg"), reply_to_message_id=mid)
        self.assertEqual(self.posts, [])
        await self.telegram.call("sendMessage", chat_id=42, text="x", reply_to_message_id=0)
        self.assertEqual(self.posts[-1][2]["reply_to_message_id"], 0)

    def test_handles_and_message_history_reject_nonpositive_telegram_addresses(self):
        tracker = bt.MessageRevisionTracker(max_messages=1)
        for mid in (0, -1):
            msg = self.message(self.telegram, mid)
            with self.assertRaisesRegex(ValueError, "positive message ID"):
                bt.MessageHandle(self.telegram, chat_id=42, message_id=mid)
            with self.assertRaisesRegex(ValueError, "positive message ID"):
                bt.MessageHandle.from_message(msg)
            with self.assertRaisesRegex(ValueError, "positive message ID"):
                bt.MessageHandle.from_dict(self.telegram, {
                    "schema_version": 2, "platform": "telegram", "chat_id": 42,
                    "message_id": mid, "thread_id": None,
                })
            for operation in (tracker.remember, tracker.compare, tracker.observe):
                with self.assertRaisesRegex(ValueError, "positive message ID"):
                    operation(msg)
        tracker.remember(self.message(self.telegram, 1))
        self.assertEqual(tracker.compare(self.message(self.telegram, 1)).status, "unchanged")
        bale_zero = self.message(self.bale, 0)
        handle = bt.MessageHandle.from_message(bale_zero)
        self.assertEqual(bt.MessageHandle.from_dict(self.bale, handle.to_dict()).message_id, 0)
        self.assertEqual(bt.MessageRevisionTracker().observe(bale_zero).status, "unknown")
        self.assertEqual(self.posts, [])

    async def test_telegram_callback_zero_target_is_unusable_but_answerable(self):
        for mid in (0, -1):
            raw = {"id": "synthetic", "data": "test", "message": {
                "message_id": mid, "date": 123, "chat": {"id": 42, "type": "private"},
            }}
            query = bt.CallbackQuery.from_dict(self.telegram, raw)
            self.assertIsNone(query.message)
            self.assertEqual(query.raw["message"]["message_id"], mid)
            with self.assertRaisesRegex(ValueError, "no valid attached message"):
                await query.delete_attached_message()
            self.assertIs(await query.answer(), True)
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"] * 2)

    async def test_batch_zero_is_uncertain_not_completed_and_no_retry(self):
        for mid in (0, -1):
            with self.assertRaisesRegex(ValueError, "must be positive"):
                bt.TextSendBatch(self.telegram, chat_id=42, texts=["x"], reply_to_message_id=mid)
            with self.assertRaisesRegex(ValueError, "must be positive"):
                bt.TextSendBatch.from_text(self.telegram, chat_id=42, text="x", max_chars=1,
                                           reply_to_message_id=mid)
        batch = bt.TextSendBatch(self.telegram, chat_id=42, texts=["one", "two"])
        with self.assertRaisesRegex(bt.ResponseError, "usable Telegram message ID"):
            await batch.send()
        self.assertEqual((batch.phase, batch.attempted_count, batch.receipts), ("uncertain", 1, ()))
        with self.assertRaises(RuntimeError):
            await batch.send()
        self.assertEqual(len(self.posts), 1)
        bale_batch = bt.TextSendBatch(self.bale, chat_id=42, texts=["one"], reply_to_message_id=0)
        self.assertEqual((await bale_batch.send())[0].message_id, 0)
        self.assertEqual(bale_batch.phase, "complete")

    async def test_provider_lookup_never_invokes_custom_platform_descriptor(self):
        class LegacyAdapter(bt.Bot):
            def __init__(self):
                self.calls = []

            @property
            def _platform(self):
                raise AssertionError("custom platform property was read")

            async def delete_message(self, chat_id, message_id):
                self.calls.append((chat_id, message_id))
                return True

        adapter = LegacyAdapter()
        message = self.message(adapter, 0)
        self.assertIs(await message.delete(), True)
        self.assertEqual(adapter.calls, [(42, 0)])
        query = bt.CallbackQuery.from_dict(adapter, {"id": "test", "message": {
            "message_id": 0, "date": 0, "chat": {"id": 42, "type": "private"},
        }})
        self.assertIsInstance(query.message, bt.Message)
        self.assertEqual(bt.MessageRevisionTracker().observe(message).status, "unknown")

        self.telegram._platform = "invalid"
        with self.assertRaisesRegex(ValueError, "platform"):
            await self.message(self.telegram, 0).delete()
        self.assertEqual(self.posts, [])
