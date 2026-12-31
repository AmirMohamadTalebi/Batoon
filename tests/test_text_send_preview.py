"""Native idle preview equals the actual bounded text send plan."""
import copy
from dataclasses import FrozenInstanceError
import pickle
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TextSendPreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_actual_rebalanced_bound_reply_both_providers_and_sources(self):
        text = "abc\n"
        self.assertEqual(bt.split_text(text, max_chars=3), ("abc", "\n"))
        for platform in ("bale", "telegram"):
            for target_kind in ("message", "handle"):
                with self.subTest(platform=platform, target=target_kind):
                    scenario = bt.OfflineBotScenario(platform=platform)
                    quote = ({"reply_to_message_id": 8} if platform == "bale"
                             else {"reply_parameters": {"message_id": 8}})
                    base = {"chat_id": -42, "message_thread_id": 7, **quote}
                    menu_wire = {"inline_keyboard": [[{"text": "ادامه", "callback_data": "next"}]]}
                    chat = {"id": -42, "type": "supergroup"}
                    scenario.expect("sendMessage", {**base, "text": "ab"},
                                    result={"message_id": 100, "chat": chat, "date": 1, "message_thread_id": 7})
                    scenario.expect("sendMessage", {**base, "text": "c\n", "reply_markup": menu_wire},
                                    result={"message_id": 101, "chat": chat, "date": 1, "message_thread_id": 7})
                    async with scenario.bot() as bot:
                        message = bt.Message.from_dict(bot, {"message_id": 8, "date": 1, "chat": chat,
                                                            "message_thread_id": 7, "text": "/report"})
                        target = message
                        if target_kind == "handle":
                            saved = bt.MessageHandle.from_message(message)
                            target = bt.MessageHandle.from_dict(bot, saved.to_dict())
                        keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("ادامه", "next"))
                        batch = target.prepare_reply_text_batch(text, max_chars=3, final_inline_keyboard=keyboard)
                        preview = batch.preview()
                        self.assertEqual(preview.parts, ("ab", "c\n"))
                        self.assertEqual(preview.part_count, 2)
                        self.assertEqual(preview.final_inline_keyboard_part_index, 1)
                        self.assertEqual("".join(preview.parts), text)
                        self.assertEqual(batch.progress, bt.TextSendProgress("idle", 2, 0, 0))
                        self.assertEqual(scenario.matched_count, 0)
                        keyboard.row(bt.InlineButton.callback("changed", "changed"))
                        self.assertEqual(batch.preview(), preview)
                        received = await batch.send()
                        self.assertEqual([item.message_id for item in received], [100, 101])
                        self.assertEqual(batch.progress, bt.TextSendProgress("complete", 2, 2, 2))
                        with self.assertRaises(RuntimeError):
                            batch.preview()
                        self.assertEqual(preview.parts, ("ab", "c\n"))
                        self.assertEqual(batch._parts, ())
                        self.assertIsNone(batch._final_inline_keyboard)
                    self.assertEqual(scenario.matched_count, 2)

    async def test_explicit_snapshot_immutable_and_repr_omits_text_and_destination(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            source = ["SYNTHETIC_PRIVATE_TEXT", "two"]
            batch = bt.TextSendBatch(bot, chat_id=987654321, texts=source)
            source.clear()
            preview = batch.preview()
            self.assertEqual(preview.parts, ("SYNTHETIC_PRIVATE_TEXT", "two"))
            self.assertEqual(preview.part_count, 2)
            self.assertIsNone(preview.final_inline_keyboard_part_index)
            self.assertNotIn("SYNTHETIC_PRIVATE", repr(preview))
            self.assertNotIn("987654321", repr(preview))
            self.assertFalse(hasattr(preview, "chat_id"))
            self.assertFalse(hasattr(preview, "message_id"))
            self.assertFalse(hasattr(preview, "_bot"))
            with self.assertRaises(FrozenInstanceError):
                preview.parts = ("changed",)
            with self.assertRaises(TypeError):
                bt.TextSendPreview()
            with self.assertRaises(TypeError):
                preview.__init__()
            self.assertIs(copy.copy(preview), preview)
            self.assertIs(copy.deepcopy(preview), preview)
            with self.assertRaises(TypeError):
                pickle.dumps(preview)
            with self.assertRaises(TypeError):
                preview.__setstate__(("changed", None))
            self.assertEqual(batch.preview(), preview)
            self.assertEqual(batch.progress, bt.TextSendProgress("idle", 2, 0, 0))
            self.assertEqual(batch.receipts, ())
            single = bt.TextSendBatch(bot, chat_id=42, texts=["one"], final_inline_keyboard=
                                      bt.InlineKeyboard().row(bt.InlineButton.callback("OK", "ok")))
            self.assertEqual(single.preview().final_inline_keyboard_part_index, 0)
            self.assertEqual(single.preview().parts, ("one",))
        self.assertEqual(scenario.matched_count, 0)

    async def test_partial_failure_keeps_receipts_and_does_not_retain_or_replay_plan(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            scenario.expect("sendMessage", {"chat_id": 42, "text": "first"},
                            result={"message_id": 20, "chat": {"id": 42, "type": "private"}, "date": 1})
            scenario.expect_response("sendMessage", {"chat_id": 42, "text": "second"},
                                     status_code=400, response={"ok": False, "description": "synthetic rejected"})
            async with scenario.bot() as bot:
                keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("OK", "ok"))
                batch = bt.TextSendBatch(bot, chat_id=42, texts=["first", "second", "last"],
                                         final_inline_keyboard=keyboard)
                preview = batch.preview()
                self.assertEqual(preview.parts, ("first", "second", "last"))
                self.assertEqual(preview.final_inline_keyboard_part_index, 2)
                with self.assertRaises(bt.APIError):
                    await batch.send()
                self.assertEqual(batch.progress, bt.TextSendProgress("uncertain", 3, 2, 1))
                self.assertEqual([r.message_id for r in batch.receipts], [20])
                self.assertEqual([h.message_id for h in batch.completed_handles], [20])
                self.assertEqual(batch._parts, ())
                self.assertIsNone(batch._final_inline_keyboard)
                with self.assertRaises(RuntimeError):
                    batch.preview()
                with self.assertRaises(RuntimeError):
                    await batch.send()
                self.assertEqual(preview.parts, ("first", "second", "last"))
            self.assertEqual(scenario.matched_count, 2)

    async def test_preview_unavailable_once_send_begins(self):
        batch = None
        def respond(request):
            self.assertEqual(request.url.path.rsplit("/", 1)[-1], "sendMessage")
            self.assertEqual(batch.phase, "sending")
            with self.assertRaises(RuntimeError):
                batch.preview()
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 9, "chat": {"id": 42, "type": "private"},
            }})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            bot = bt.Bot("SYNTHETIC", http_client=http)
            batch = bt.TextSendBatch(bot, chat_id=42, texts=["one"])
            self.assertEqual(batch.preview().parts, ("one",))
            await batch.send()
            with self.assertRaises(RuntimeError):
                batch.preview()

    async def test_old_custom_subclass_send_behavior_unchanged_but_native_preview_only(self):
        class CustomBatch(bt.TextSendBatch):
            pass
        scenario = bt.OfflineBotScenario().expect("sendMessage", {"chat_id": 42, "text": "one"},
                                                 result={"message_id": 7, "chat": {"id": 42}})
        async with scenario.bot() as bot:
            batch = CustomBatch.from_text(bot, chat_id=42, text="one", max_chars=8)
            self.assertIsInstance(batch, CustomBatch)
            with self.assertRaises(TypeError):
                batch.preview()
            self.assertEqual(len(await batch.send()), 1)
        self.assertEqual(scenario.matched_count, 1)
