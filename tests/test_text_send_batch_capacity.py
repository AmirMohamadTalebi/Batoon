"""Regression: native preferred line splitting can exceed a feasible batch cap."""
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class TextSendBatchCapacityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def assert_plan(self, batch, source, *, max_chars, max_utf8_bytes=None, max_utf16_units=None):
        preview = batch.preview()
        self.assertEqual("".join(preview.parts), source)
        self.assertTrue(1 <= preview.part_count <= 64)
        for part in preview.parts:
            self.assertTrue(part.strip())
            self.assertTrue(bt.measure_text(part).fits(max_codepoints=max_chars,
                                                       max_utf8_bytes=max_utf8_bytes,
                                                       max_utf16_units=max_utf16_units))
        self.assertEqual(batch.phase, "idle")
        self.assertEqual((batch.attempted_count, batch.receipts), (0, ()))
        return preview

    async def test_65_line_report_now_fits_34_parts_without_sending(self):
        scenario = bt.OfflineBotScenario()
        text = ("item: " + "x" * 44 + "\n") * 65
        ordinary = bt.split_text(text, max_chars=100)
        self.assertEqual(len(ordinary), 65)
        self.assertTrue(all(part.strip() for part in ordinary))
        async with scenario.bot() as bot:
            batch = bt.TextSendBatch.from_text(bot, chat_id=42, text=text, max_chars=100)
            preview = self.assert_plan(batch, text, max_chars=100)
            self.assertEqual(preview.part_count, 34)
            self.assertEqual(len(text), 3315)
            self.assertEqual(bt.split_text(text, max_chars=100), ordinary)
            self.assertIsNone(preview.final_inline_keyboard_part_index)
            self.assertEqual(scenario.matched_count, 0)

    async def test_unicode_and_bound_reply_topic_keyboard_plan_preserved(self):
        text = ("ی" * 38 + "😀" * 12 + "\n") * 65
        limits = {"max_chars": 100, "max_utf8_bytes": 248, "max_utf16_units": 124}
        ordinary = bt.split_text(text, **limits)
        self.assertGreater(len(ordinary), 64)
        self.assertTrue(all(part.strip() for part in ordinary))
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            async with scenario.bot() as bot:
                menu = bt.InlineKeyboard().row(bt.InlineButton.callback("ادامه", "next"))
                message = bt.Message.from_dict(bot, {
                    "message_id": 8, "date": 1, "chat": {"id": -42, "type": "supergroup"},
                    "message_thread_id": 7, "text": "/report",
                })
                batch = message.prepare_reply_text_batch(text, final_inline_keyboard=menu, **limits)
                preview = self.assert_plan(batch, text, **limits)
                self.assertEqual(preview.final_inline_keyboard_part_index, len(preview.parts) - 1)
                self.assertEqual((batch._chat, batch._topic, batch._reply), (-42, 7, 8))
                menu.row(bt.InlineButton.callback("extra", "extra"))
                self.assertEqual(batch.preview(), preview)
                repeated = bt.TextSendBatch.from_text(bot, chat_id=-42, thread_id=7,
                                                     reply_to_message_id=8, text=text, **limits)
                self.assertEqual(repeated.preview().parts, preview.parts)
                self.assertEqual(scenario.matched_count, 0)

    async def test_previously_accepted_plans_unchanged_and_infeasible_rejected(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            for text, options in (
                (("item: " + "x" * 44 + "\n") * 64, {"max_chars": 100}),
                (("ی" * 38 + "😀" * 12 + "\n") * 64,
                 {"max_chars": 100, "max_utf8_bytes": 248, "max_utf16_units": 124}),
                ("hello there", {"max_chars": 5}), ("a" * 6400, {"max_chars": 100}),
            ):
                ordinary = bt.split_text(text, **options)
                self.assertTrue(1 <= len(ordinary) <= 64)
                self.assertTrue(all(part.strip() for part in ordinary))
                with patch("batoon.text_send_batch._nonblank_partition", side_effect=AssertionError):
                    batch = bt.TextSendBatch.from_text(bot, chat_id=42, text=text, **options)
                self.assertEqual(batch.preview().parts, ordinary)
            existing_blank = bt.TextSendBatch.from_text(bot, chat_id=42, text="abc\n", max_chars=3)
            self.assertEqual(existing_blank.preview().parts, ("ab", "c\n"))
            for text, options in (("a" * 6401, {"max_chars": 100}),
                                  ("😀" * 65, {"max_chars": 1, "max_utf8_bytes": 4}),
                                  ("a" + " " * 200 + "b", {"max_chars": 100})):
                with self.assertRaises(ValueError):
                    bt.TextSendBatch.from_text(bot, chat_id=42, text=text, **options)
            self.assertEqual(scenario.matched_count, 0)

    async def test_subclass_legacy_constructor_receives_original_overcap_split(self):
        scenario = bt.OfflineBotScenario()
        text = ("item: " + "x" * 44 + "\n") * 65
        ordinary = bt.split_text(text, max_chars=100)

        class CustomBatch(bt.TextSendBatch):
            def __init__(self, bot, *, chat_id, texts, thread_id=None):
                self.seen = texts
                super().__init__(bot, chat_id=chat_id, texts=["custom"], thread_id=thread_id)

        async with scenario.bot() as bot:
            with patch("batoon.text_send_batch._nonblank_partition", side_effect=AssertionError):
                result = CustomBatch.from_text(bot, chat_id=42, text=text, max_chars=100)
            self.assertEqual(result.seen, ordinary)
            self.assertEqual(scenario.matched_count, 0)


if __name__ == "__main__":
    unittest.main()
