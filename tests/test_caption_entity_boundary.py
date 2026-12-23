"""Preserve valid legacy caption entries without treating malformed data as entities."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt


class CaptionEntityBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_provider_metadata_does_not_interrupt_caption_handler(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []

        @app.on_message(bt.filters.caption)
        async def receive(message):
            seen.append((message.caption_entities, message.raw.get("caption_entities")))

        entity = {"type": "bold", "offset": 0, "length": 1, "future_wire_field": {"kept": True}}
        bad_containers = (None, 42, False, "not-an-array", {"type": "bold"})
        mixed = [False, "skip", entity, 99]
        for number, payload in enumerate((*bad_containers, mixed)):
            await app.dispatch({"update_id": number, "message": {
                "message_id": number, "chat": {"id": 42}, "caption": "آزمون", "caption_entities": payload,
            }})
        self.assertEqual(seen, [((), value) for value in bad_containers] + [((entity,), mixed)])
        self.assertIs(seen[-1][0][0], entity)
        self.assertIs(seen[-1][1], mixed)
        self.assertFalse(bot.mock_calls)

    async def test_optional_caption_has_stable_text_type_in_a_photo_handler(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []

        @app.on_message(bt.filters.photo)
        async def receive(message):
            caption = message.caption
            reply = caption.strip() if caption is not None else "عکس دریافت شد"
            seen.append((caption, reply, message.raw.get("caption")))

        malformed = {"not": "a caption"}
        for update_id, payload in enumerate((malformed, 42, False, None, "", "  سلام  "), 1):
            await app.dispatch({"update_id": update_id, "message": {
                "message_id": update_id, "chat": {"id": 42}, "caption": payload,
                "photo": [{"file_id": "synthetic", "file_unique_id": "synthetic-stable",
                           "width": 1, "height": 1}],
            }})

        self.assertEqual(seen, [
            (None, "عکس دریافت شد", malformed),
            (None, "عکس دریافت شد", 42),
            (None, "عکس دریافت شد", False),
            (None, "عکس دریافت شد", None),
            ("", "", ""),
            ("  سلام  ", "سلام", "  سلام  "),
        ])
        self.assertIs(seen[0][2], malformed)
        self.assertFalse(bot.mock_calls)

    async def test_legacy_tuple_preserves_raw_dicts_and_missing_fields_are_empty(self):
        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 9, "chat": {"id": 42}}
        message = bt.Message.from_dict(bot, raw)
        self.assertEqual(message.caption_entities, ())
        future = {"future_type": "future_value"}
        opaque = ({}, None, future)
        raw["caption_entities"] = opaque
        self.assertEqual(message.caption_entities, ({}, future))
        self.assertIs(message.caption_entities[1], future)
        self.assertIs(message.raw["caption_entities"], opaque)
        self.assertFalse(bot.mock_calls)
