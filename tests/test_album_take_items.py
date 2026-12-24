import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import batoon as bt


def collect(buffer, bot, mid, file_id, *, chat=-42, group="album"):
    message = bt.Message.from_dict(bot, {"message_id": mid, "chat": {"id": chat},
        "media_group_id": group, "photo": [{"file_id": file_id, "file_unique_id": "synthetic",
                                           "width": 10, "height": 10}]})
    return buffer.collect(message, attachment=message.best_photo)


class AlbumTakeItemsTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_or_nothing_order_scope_and_reopening(self):
        bot = AsyncMock(spec=bt.Bot)
        buffer = bt.MediaGroupBuffer()
        for mid in (9, 1, 5, 2):
            collect(buffer, bot, mid, str(mid))
        collect(buffer, bot, 9, "other", chat=-43)
        original = buffer.peek(chat_id=-42, media_group_id="album")
        for ids in ((9, 99), (9, 9), (), (9, True), (2**63,), tuple(range(129))):
            with self.assertRaises((ValueError, TypeError)):
                buffer.take_items(*ids, chat_id=-42, media_group_id="album")
            self.assertEqual(buffer.peek(chat_id=-42, media_group_id="album"), original)
        with self.assertRaises(ValueError):
            buffer.take_items(9, chat_id=-42, media_group_id="missing")
        selected = buffer.take_items(5, 9, chat_id=-42, media_group_id="album")
        self.assertEqual([item.message_id for item in selected], [9, 5])
        self.assertEqual([item.message_id for item in buffer.peek(chat_id=-42, media_group_id="album")], [1, 2])
        self.assertEqual([item.message_id for item in buffer.peek(chat_id=-43, media_group_id="album")], [9])
        self.assertEqual([item.message_id for item in buffer.take_items(2, 1, chat_id=-42, media_group_id="album")],
                         [1, 2])
        self.assertEqual(buffer.peek(chat_id=-42, media_group_id="album"), ())
        self.assertEqual(collect(buffer, bot, 9, "new"), "added")
        self.assertEqual([item.message_id for item in original], [9, 1, 5, 2])
        self.assertFalse(bot.mock_calls)

    async def test_exact_capacity_refund_and_group_release(self):
        bot = AsyncMock(spec=bt.Bot)
        buffer = bt.MediaGroupBuffer(max_groups=1, max_items_per_group=2, max_utf8_bytes=12)
        for mid in (1, 2):
            self.assertEqual(collect(buffer, bot, mid, "😀", group="آ"), "added")
        with self.assertRaises(BufferError):
            collect(buffer, bot, 3, "😀", group="آ")
        with self.assertRaises(ValueError):
            buffer.take_items(1, 99, chat_id=-42, media_group_id="آ")
        with self.assertRaises(BufferError):
            collect(buffer, bot, 3, "😀", group="آ")
        buffer.take_items(1, chat_id=-42, media_group_id="آ")
        self.assertEqual(collect(buffer, bot, 3, "😀", group="آ"), "added")
        buffer.take_items(2, 3, chat_id=-42, media_group_id="آ")
        self.assertEqual(collect(buffer, bot, 4, "😀", chat=-43, group="ب"), "added")
        self.assertFalse(bot.mock_calls)

    async def test_previous_download_plan_independent_of_curation(self):
        calls = []

        def deny(request):
            calls.append(request)
            raise AssertionError("prepare must not send requests")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False) as http:
                bot = bt.Bot("synthetic-curation", http_client=http)
                buffer = bt.MediaGroupBuffer()
                collect(buffer, bot, 1, "a")
                collect(buffer, bot, 2, "b")
                first, second = root/"a", root/"b"
                targets = {1: (first, 4), 2: (second, 4)}
                prior = buffer.prepare_download_batch(bot, chat_id=-42, media_group_id="album",
                                                      targets=targets, max_total_size=8)
                buffer.take_items(1, chat_id=-42, media_group_id="album")
                with self.assertRaises(ValueError):
                    buffer.prepare_download_batch(bot, chat_id=-42, media_group_id="album",
                                                  targets=targets, max_total_size=8)
                current = buffer.prepare_download_batch(bot, chat_id=-42, media_group_id="album",
                                                        targets={2: (second, 4)}, max_total_size=4)
                self.assertEqual([entry[0] for entry in prior._plan], ["a", "b"])
                self.assertEqual([entry[0] for entry in current._plan], ["b"])
                self.assertEqual((prior.phase, current.phase), ("idle", "idle"))
                self.assertFalse(first.exists())
                self.assertFalse(second.exists())
        self.assertEqual(calls, [])
