"""Local pending group inventory for concurrent ordinary album intake."""
import copy
from dataclasses import FrozenInstanceError
import pickle
import unittest

import batoon as bt
from test_offline_network import block_external_network


class PendingAlbumGroupsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    @staticmethod
    def collect(buffer, bot, chat, group, mid, kind):
        media = {"file_id": f"SYNTHETIC_FILE_{mid}_{kind}",
                 "file_unique_id": "synthetic", "width": 10, "height": 20}
        if kind == "photo":
            fields = {"photo": [media]}
        else:
            fields = {"video": {**media, "duration": 1}}
        message = bt.Message.from_dict(bot, {
            "message_id": mid, "date": 123, "chat": {"id": chat, "type": "private"},
            "media_group_id": group, **fields,
        })
        attachment = message.best_photo if kind == "photo" else message.video
        assert attachment is not None
        return buffer.collect(message, attachment=attachment)

    @staticmethod
    def describe(buffer):
        return [(g.chat_id, g.media_group_id, g.item_count, g.photo_count, g.video_count)
                for g in buffer.pending_groups()]

    async def test_interleaved_groups_both_providers_exact_order_and_counts(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            async with scenario.bot() as bot:
                buffer = bt.MediaGroupBuffer()
                self.assertEqual(buffer.pending_groups(), ())
                # Two chats may report the same album ID. A group can collect
                # mixed selected photo/video messages interleaved with another.
                arrivals = ((42, " آلبوم ", 9, "photo"),
                            (43, " آلبوم ", 9, "video"),
                            (42, " آلبوم ", 1, "video"),
                            (42, "آلبوم", 2, "photo"),
                            (43, " آلبوم ", 1, "photo"))
                for args in arrivals:
                    self.assertEqual(self.collect(buffer, bot, *args), "added")
                self.assertEqual(self.collect(buffer, bot, 42, " آلبوم ", 9, "video"), "duplicate")
                self.assertEqual(self.describe(buffer), [
                    (42, " آلبوم ", 2, 1, 1), (43, " آلبوم ", 2, 1, 1), (42, "آلبوم", 1, 1, 0),
                ])
                summaries = buffer.pending_groups()
                self.assertEqual(summaries, buffer.pending_groups())
                for group in summaries:
                    retained = buffer.peek(chat_id=group.chat_id, media_group_id=group.media_group_id)
                    self.assertEqual(group.item_count, len(retained))
                    self.assertEqual(group.photo_count, sum(item.kind == "photo" for item in retained))
                    self.assertEqual(group.video_count, sum(item.kind == "video" for item in retained))
                self.assertEqual([i.message_id for i in buffer.peek(chat_id=42, media_group_id=" آلبوم ")], [9, 1])
            self.assertEqual(scenario.matched_count, 0)

    async def test_taking_clearing_and_readding_update_new_snapshot_only(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            buffer = bt.MediaGroupBuffer()
            for group, mid, kind in (("first", 9, "photo"), ("second", 2, "video"),
                                     ("first", 1, "video"), ("third", 3, "photo")):
                self.collect(buffer, bot, 42, group, mid, kind)
            previous = buffer.pending_groups()
            removed = buffer.take_items(9, chat_id=42, media_group_id="first")
            self.assertEqual(tuple(item.message_id for item in removed), (9,))
            self.assertEqual(self.describe(buffer), [(42, "first", 1, 0, 1),
                                                    (42, "second", 1, 0, 1),
                                                    (42, "third", 1, 1, 0)])
            self.assertEqual(buffer.clear(chat_id=42, media_group_id="second"), 1)
            self.assertEqual(len(buffer.take(chat_id=42, media_group_id="first")), 1)
            self.collect(buffer, bot, 42, "first", 7, "photo")
            self.assertEqual(self.describe(buffer), [(42, "third", 1, 1, 0), (42, "first", 1, 1, 0)])
            self.assertEqual([(g.media_group_id, g.item_count, g.photo_count, g.video_count)
                              for g in previous], [("first", 2, 1, 1), ("second", 1, 0, 1), ("third", 1, 1, 0)])
            self.assertEqual(buffer.clear(chat_id=42, media_group_id="third"), 1)
            self.assertEqual(buffer.clear(chat_id=42, media_group_id="first"), 1)
            self.assertEqual(buffer.pending_groups(), ())
        self.assertEqual(scenario.matched_count, 0)

    async def test_summary_is_immutable_detached_and_count_only_repr(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            buffer = bt.MediaGroupBuffer()
            self.collect(buffer, bot, 987654321, "SYNTHETIC_PRIVATE_GROUP", 7, "photo")
            summary, = buffer.pending_groups()
            self.assertEqual((summary.chat_id, summary.media_group_id), (987654321, "SYNTHETIC_PRIVATE_GROUP"))
            self.assertEqual((summary.photo_count, summary.video_count, summary.item_count), (1, 0, 1))
            self.assertNotIn("987654321", repr(summary))
            self.assertNotIn("SYNTHETIC", repr(summary))
            self.assertFalse(hasattr(summary, "file_id"))
            self.assertFalse(hasattr(summary, "message_id"))
            self.assertFalse(hasattr(summary, "raw"))
            with self.assertRaises(FrozenInstanceError):
                summary.photo_count = 9
            with self.assertRaises(TypeError):
                bt.MediaGroupSummary()
            with self.assertRaises(TypeError):
                summary.__init__()
            self.assertIs(copy.copy(summary), summary)
            self.assertIs(copy.deepcopy(summary), summary)
            with self.assertRaises(TypeError):
                pickle.dumps(summary)
            with self.assertRaises(TypeError):
                summary.__setstate__([0, "changed", 9, 9])
            self.assertEqual((summary.photo_count, summary.video_count, summary.item_count), (1, 0, 1))
            self.assertEqual(buffer.clear(chat_id=summary.chat_id, media_group_id=summary.media_group_id), 1)
            self.assertEqual(summary.item_count, 1)
        self.assertEqual(scenario.matched_count, 0)

    async def test_summary_respects_existing_group_item_and_byte_caps(self):
        scenario = bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            grouped = bt.MediaGroupBuffer(max_groups=1024, max_items_per_group=1)
            for n in range(1024):
                self.collect(grouped, bot, 42, "album-"+str(n), 1, "photo")
            before = grouped.pending_groups()
            self.assertEqual(len(before), 1024)
            self.assertTrue(all(g.item_count == g.photo_count == 1 and g.video_count == 0 for g in before))
            with self.assertRaises(BufferError):
                self.collect(grouped, bot, 42, "extra", 1, "photo")
            self.assertEqual(grouped.pending_groups(), before)
            self.assertEqual(grouped.clear(chat_id=42, media_group_id="album-0"), 1)
            self.collect(grouped, bot, 42, "extra", 1, "video")
            self.assertEqual(grouped.pending_groups()[-1].video_count, 1)

            many = bt.MediaGroupBuffer(max_groups=1, max_items_per_group=128)
            for n in range(128):
                self.collect(many, bot, 42, "album", n+1, "photo" if n%2 else "video")
            self.assertEqual(self.describe(many), [(42, "album", 128, 64, 64)])
            with self.assertRaises(BufferError):
                self.collect(many, bot, 42, "album", 129, "video")
            self.assertEqual(self.describe(many), [(42, "album", 128, 64, 64)])

            charge = len("album") + len("SYNTHETIC_FILE_1_photo")
            bounded = bt.MediaGroupBuffer(max_utf8_bytes=charge)
            self.collect(bounded, bot, 42, "album", 1, "photo")
            self.assertEqual(self.describe(bounded), [(42, "album", 1, 1, 0)])
            self.assertEqual(bounded.pending_groups(), bounded.pending_groups())
            with self.assertRaises(BufferError):
                self.collect(bounded, bot, 42, "album", 2, "photo")
            self.assertEqual(bounded.clear(chat_id=42, media_group_id="album"), 1)
            self.collect(bounded, bot, 42, "album", 2, "photo")
            self.assertEqual(self.describe(bounded), [(42, "album", 1, 1, 0)])
        self.assertEqual(scenario.matched_count, 0)
