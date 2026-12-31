"""Message span extraction keeps original UTF-16 coordinates and wire order."""
from itertools import product
from unittest import TestCase
from unittest.mock import AsyncMock

import batoon as bt


def reference(text, offset, length):
    try:
        encoded = text.encode("utf-16-le")
    except UnicodeError:
        return None
    start, end = offset * 2, (offset + length) * 2
    if end > len(encoded):
        return None
    if start < len(encoded) and 0xDC <= encoded[start + 1] <= 0xDF:
        return None
    try:
        return encoded[start:end].decode("utf-16-le")
    except UnicodeError:
        return None


class EntityBmpSpanTests(TestCase):
    def test_native_bmp_ascii_and_mixed_offsets_match_utf16_reference(self):
        bot = AsyncMock(spec=bt.Bot)
        class StringSubclass(str):
            pass
        for text in ("", "A B\x00C", "سلام #خبر", "e\u0301\u200c", "\ufeff\ud7ff\ue000",
                     "😀 #خبر 😀", "\U0010ffffA", "bad\ud800", StringSubclass("سلام")):
            limit = len(text) * 2 + 2
            raw_entities = []
            expected = []
            for offset, length in product(range(limit + 1), repeat=2):
                kind = "mention" if (offset + length) % 2 else "hashtag"
                raw_entities.append({"type": kind, "offset": offset, "length": length})
                value = reference(text, offset, length)
                if value is not None:
                    expected.append((bt.MessageEntity(kind, offset, length), value))
            raw_entities += [{"type": "mention", "offset": -1, "length": 2},
                             {"type": "mention", "offset": True, "length": 2}]
            msg = bt.Message.from_dict(bot, {
                "message_id": 1, "chat": {"id": 42}, "text": text, "caption": text,
                "entities": raw_entities, "caption_entities": raw_entities,
            })
            self.assertEqual(msg.entity_spans(), tuple(expected))
            self.assertEqual(msg.entity_spans(caption=True), tuple(expected))
            self.assertEqual(msg.entity_texts("mention"), tuple(v for e, v in expected if e.type == "mention"))
            self.assertEqual(msg.entity_types(), tuple(dict.fromkeys(e.type for e, _ in expected)))
            self.assertIs(msg.raw["entities"], raw_entities)
        self.assertFalse(bot.mock_calls)
