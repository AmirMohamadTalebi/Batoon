"""Native bound whole-block preparation using synthetic local plans only."""
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class BoundReplyBlocksTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def message(self, bot):
        return bt.Message.from_dict(bot, {
            "message_id": 8, "date": 1,
            "chat": {"id": -42, "type": "supergroup"},
            "message_thread_id": 7, "text": "/products",
        })

    async def test_whole_records_native_and_saved_handle_both_platforms(self):
        entries = ["چای\nتوضیح", "قهوه\nشرح", "کیک 😀\nتوضیح"]
        separator = "\n\n"
        options = {"max_chars": len(separator.join(entries[:2])),
                   "max_utf8_bytes": len(separator.join(entries[:2]).encode("utf-8")),
                   "max_utf16_units": len(separator.join(entries[:2]).encode("utf-16-le")) // 2,
                   "separator": separator}
        expected = bt.pack_text_blocks(entries, **options)
        self.assertEqual(expected, (separator.join(entries[:2]), entries[2]))
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            async with scenario.bot() as bot:
                message = self.message(bot)
                handle = bt.MessageHandle.from_message(message)
                saved = bt.MessageHandle.from_dict(bot, handle.to_dict())
                for target in (message, saved):
                    source = list(entries)
                    keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("ادامه", "next"))
                    batch = target.prepare_reply_text_blocks(source, final_inline_keyboard=keyboard, **options)
                    self.assertIs(type(batch), bt.TextSendBatch)
                    preview = batch.preview()
                    self.assertEqual(preview.parts, expected)
                    self.assertEqual(preview.final_inline_keyboard_part_index, 1)
                    self.assertEqual((batch._chat, batch._topic, batch._reply), (-42, 7, 8))
                    self.assertEqual(batch.progress, bt.TextSendProgress("idle", 2, 0, 0))
                    self.assertEqual(batch.receipts, ())
                    self.assertEqual(separator.join(preview.parts), separator.join(entries))
                    source.clear()
                    keyboard.row(bt.InlineButton.callback("extra", "extra"))
                    self.assertEqual(batch.preview(), preview)
                    self.assertEqual(bt.InlineKeyboard(*batch._final_inline_keyboard).to_dict(),
                                     {"inline_keyboard": [[{"text": "ادامه", "callback_data": "next"}]]})
                self.assertEqual(scenario.matched_count, 0)

    async def test_no_resplit_and_old_text_method_unchanged(self):
        entries = ("Title A\n1234567890", "Title B\n1234567890")
        text = "".join(entries)
        options = {"max_chars": 25, "separator": ""}
        expected = bt.pack_text_blocks(entries, **options)
        self.assertEqual(expected, entries)
        ordinary = bt.split_text(text, max_chars=25)
        self.assertNotEqual(ordinary, entries)
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            message = self.message(bot)
            with patch("batoon.text_send_batch.split_text", side_effect=AssertionError("must not split records")):
                prepared = message.prepare_reply_text_blocks(entries, **options)
            self.assertEqual(prepared.preview().parts, entries)
            self.assertIsNone(prepared.preview().final_inline_keyboard_part_index)
            old = message.prepare_reply_text_batch(text, max_chars=25)
            self.assertEqual(old.preview().parts, ordinary)
            self.assertEqual(scenario.matched_count, 0)

    async def test_invalid_and_cap_plans_reject_without_clipping_or_send(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            message = self.message(bot)
            handle = bt.MessageHandle.from_message(message)
            for target in (message, handle):
                for records, kwargs in (
                    ((), {"max_chars": 8}), (("ok", " "), {"max_chars": 8}),
                    (("valid", "a" * 9), {"max_chars": 8}),
                    (("😀",), {"max_chars": 8, "max_utf8_bytes": 3}),
                    (("x",) * 65, {"max_chars": 1}), (("ok",), {"max_chars": 0}),
                ):
                    with self.assertRaises(ValueError):
                        target.prepare_reply_text_blocks(records, **kwargs)
                with self.assertRaises(TypeError):
                    target.prepare_reply_text_blocks(("ok",), max_chars=8, final_inline_keyboard="invalid")
                cap = target.prepare_reply_text_blocks(("x",) * 64, max_chars=1)
                self.assertEqual(cap.preview().part_count, 64)
                self.assertEqual(cap.preview().parts, ("x",) * 64)
                self.assertEqual(scenario.matched_count, 0)


if __name__ == "__main__":
    unittest.main()
