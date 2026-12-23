"""Offline UTF-16 entity fixtures; no live messages or real usernames."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class MessageEntityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 3, "chat": {"id": 42}, **fields})

    def test_mixed_persian_emoji_and_caption_use_separate_coordinates(self):
        text = "🌿 سلام @demo"
        self.assertEqual(text.index("@"), 7)
        raw = [{"type": "mention", "offset": 8, "length": 5, "unknown": "private-value"}]
        capraw = [{"type": "bot_command", "offset": 0, "length": 3}]
        msg = self.message(text=text, entities=raw, caption="/go 🌱", caption_entities=capraw)
        self.assertEqual(msg.entities[0].extract(msg.text), "@demo")
        self.assertEqual(msg.typed_caption_entities[0].extract(msg.caption), "/go")
        self.assertEqual(msg.entities, (bt.MessageEntity("mention", 8, 5),))
        self.assertIs(msg.raw["entities"], raw)
        self.assertIs(msg.caption_entities[0], capraw[0])
        self.assertEqual(msg.text, text)

    def test_text_or_caption_preserves_text_precedence_and_no_routing_override(self):
        for fields, expected in (
            ({"text": "سلام"}, "سلام"),
            ({"caption": "عکس"}, "عکس"),
            ({"text": "متن", "caption": "عکس"}, "متن"),
            ({"text": "", "caption": "عکس"}, ""),
            ({"caption": ""}, ""),
            ({"text": 42, "caption": "عکس"}, "عکس"),
            ({"caption": ["عکس"]}, None),
            ({}, None),
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.message(**fields).text_or_caption, expected)
        caption_only = self.message(caption="/start data")
        self.assertEqual(caption_only.text_or_caption, "/start data")
        self.assertIsNone(caption_only.text)
        self.assertEqual(caption_only.command_args, "")
        self.assertFalse(self.bot.mock_calls)

    def test_utf16_boundaries_include_pairs_and_combining_marks_exactly(self):
        text = "A😀بِZ"  # units: A=0, 😀=1..3, ب=3, ِ=4, Z=5, end=6.
        for start, length, expected in ((0, 1, "A"), (1, 2, "😀"), (3, 2, "بِ"), (4, 1, "ِ"),
                                        (5, 1, "Z"), (1, 0, ""), (6, 0, ""), (2, 1, None),
                                        (2, 0, None), (1, 1, None), (6, 1, None),
                                        (10**99, 2, None), (-1, 1, None), (1, -1, None)):
            with self.subTest(start=start, length=length):
                self.assertEqual(bt.MessageEntity("test", start, length).extract(text), expected)
        self.assertIsNone(bt.MessageEntity("mention", 0, 1).extract(None))
        self.assertIsNone(bt.MessageEntity("mention", 0, 1).extract("\ud800"))
        self.assertEqual(bt.MessageEntity("test", 0, 1).extract("\ufeffA"), "\ufeff")

    def test_malformed_items_skipped_without_losing_future_types_or_unknown_raw_data(self):
        future = {"type": "synthetic_future", "offset": 1, "length": 2, "private": "do-not-print"}
        rows = [False, {}, {"type": "", "offset": 0, "length": 1},
                {"type": "mention", "offset": True, "length": 1},
                {"type": "mention", "offset": 1, "length": -1}, future]
        msg = self.message(text="x😀", entities=rows)
        self.assertEqual(len(msg.entities), 1)
        self.assertEqual(msg.entities[0].type, "synthetic_future")
        self.assertEqual(msg.entities[0].extract(msg.text), "😀")
        self.assertIs(msg.raw["entities"][-1], future)
        self.assertNotIn("do-not-print", repr(msg.entities[0]))
        for invalid in (None, 42, "wrong", {}):
            msg = self.message(entities=invalid, caption_entities=invalid)
            self.assertEqual(msg.entities, ())
            self.assertEqual(msg.typed_caption_entities, ())
        self.assertEqual(self.message().entities, ())

    async def test_app_command_routing_unchanged(self):
        app = bt.App(self.bot)
        seen = []
        @app.command("start")
        async def start(msg):
            seen.append((msg.text, msg.command_args, msg.entities[0].extract(msg.text)))
        await app.dispatch({"update_id": 0, "message": {"message_id": 3, "chat": {"id": 42},
                            "text": "/start سلام 😀", "entities": [
                                {"type": "bot_command", "offset": 0, "length": 6}]}})
        self.assertEqual(seen, [("/start سلام 😀", "سلام 😀", "/start")])
        self.assertFalse(self.bot.mock_calls)
