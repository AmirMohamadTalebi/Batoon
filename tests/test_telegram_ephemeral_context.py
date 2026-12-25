"""Deferred offline regressions: never turn private Telegram ephemeral content public."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramEphemeralContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []

        def fake_api(request):
            body = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42}} if method == "sendMessage" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def raw(**fields):
        return {"message_id": 12, "date": 123, "chat": {"id": 42, "type": "supergroup"},
                "from": {"id": 7, "is_bot": False, "first_name": "Fixture"}, "text": "PRIVATE", **fields}

    async def test_reported_ephemeral_context_blocks_all_ordinary_sends_and_state(self):
        app = bt.App(self.telegram)
        gate = bt.MessageRateGate(max_events=1, window_seconds=60)
        tracker = bt.MessageRevisionTracker()
        for fields in ({"receiver_user": {"id": 7}}, {"receiver_user": None}, {"receiver_user": False},
                       {"ephemeral_message_id": 8}, {"ephemeral_message_id": None},
                       {"ephemeral_message_id": 0}, {"ephemeral_message_id": "bad"},
                       {"message_id": 0, "ephemeral_message_id": 8}):
            raw = self.raw(**fields)
            message = bt.Message.from_dict(self.telegram, raw)
            self.assertIs(message.raw, raw)
            for operation, args in (
                (message.answer, ("PRIVATE",)), (message.reply, ("PRIVATE",)),
                (message.answer_photo, ("file",)), (message.answer_contact, ("000", "Fixture")),
                (message.typing, ()), (message.delete, ()), (message.edit_text, ("PRIVATE",)),
                (message.forward_to, (43,)), (message.copy_to, (43,)),
            ):
                with self.assertRaisesRegex(ValueError, "ordinary Telegram chat") as caught:
                    await operation(*args)
                self.assertNotIn("PRIVATE", str(caught.exception))
            for operation in (app.state_for, bt.MessageHandle.from_message, tracker.remember):
                with self.assertRaisesRegex(ValueError, "ordinary Telegram chat"):
                    operation(message)
            self.assertEqual(gate.admit(message).status, "no_current_actor")
            callback_raw = {"id": "test", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False}, "message": raw}
            callback = bt.CallbackQuery.from_dict(self.telegram, callback_raw)
            self.assertIsNone(callback.message)
            self.assertIs(callback.raw["message"], raw)
            self.assertTrue(await callback.answer())
        self.assertEqual([method for _, method, _ in self.posts], ["answerCallbackQuery"] * 8)
        self.assertEqual(gate.admit(bt.Message.from_dict(self.telegram, self.raw())).status, "permitted")

    async def test_raw_dispatch_preserved_without_ordinary_coordinates(self):
        app = bt.App(self.telegram)
        seen = []

        @app.on_message
        async def handler(message):
            seen.append(message.raw["ephemeral_message_id"])

        raw = self.raw(message_id=0, ephemeral_message_id=8)
        update = app.parse_update({"update_id": 1, "message": raw})
        self.assertEqual(update.kind, "message")
        self.assertIsNone(update.context())
        await app.dispatch(update)
        self.assertEqual(seen, [8])
        self.assertEqual(self.posts, [])

    async def test_bound_native_overrides_reject_ephemeral_targets_before_io(self):
        message = bt.Message.from_dict(self.telegram, self.raw())
        handle = bt.MessageHandle.from_message(message)
        for override in (
            {"ephemeral_message_parameters": {"receiver_user_id": 7}}, {"ephemeral_message_parameters": None},
            {"receiver_user_id": 7}, {"callback_query_id": "test"},
            {"reply_parameters": {"ephemeral_message_id": 8}},
            {"reply_parameters": {"ephemeral_message_id": None}},
            {"reply_parameters": '{"ephemeral_message_id":8}'},
            {"reply_parameters": []},
        ):
            # The fixed answer_photo signature rejects additional selectors
            # before its body; the flexible reply_photo path validates them.
            with self.assertRaisesRegex(TypeError, "unexpected keyword argument"):
                await message.answer_photo("file", **override)
            for method, args in ((message.answer, ("PRIVATE",)), (message.reply_photo, ("file",)),
                                 (message.edit_text, ("PRIVATE",)), (handle.edit_text, ("PRIVATE",))):
                with self.assertRaisesRegex(ValueError, "ephemeral|reply_parameters"):
                    await method(*args, **override)
        self.assertEqual(self.posts, [])
        native = {"message_id": 9}
        await message.answer("normal", reply_parameters=native)
        self.assertEqual(self.posts[-1][2]["reply_parameters"], native)

    async def test_bale_unchanged_and_explicit_raw_telegram_escape(self):
        message = bt.Message.from_dict(self.bale, self.raw(ephemeral_message_id=8))
        self.assertEqual(bt.MessageHandle.from_message(message).chat_id, 42)
        await message.answer("legacy")
        await self.telegram.call("sendMessage", chat_id=42, text="explicit",
                                 ephemeral_message_parameters={"receiver_user_id": 7})
        self.assertEqual(self.posts[-1][2]["ephemeral_message_parameters"], {"receiver_user_id": 7})
