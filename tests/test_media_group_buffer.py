"""Deferred synthetic tests for opt-in local album intake."""
import copy
import pickle
import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import AsyncMock

import batoon as bt


def photo(file_id="SMALL", width=10):
    return {"file_id": file_id, "file_unique_id": "UNIQUE", "width": width, "height": width}


def video(file_id="VIDEO"):
    return {"file_id": file_id, "file_unique_id": "UNIQUE", "width": 10, "height": 20, "duration": 1}


class MediaGroupBufferTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, mid=71, chat=82, group="ALBUM", **fields):
        return bt.Message.from_dict(self.bot, {
            "message_id": mid, "chat": {"id": chat}, "media_group_id": group, **fields,
        })

    def test_malformed_photo_inventory_does_not_read_custom_class(self):
        class Hostile:
            @property
            def __class__(self):
                raise AssertionError('custom class property read')

        buf = bt.MediaGroupBuffer()
        msg = self.message(photo=[photo()])
        attachment = msg.best_photo
        msg.raw['photo'] = Hostile()
        with self.assertRaises(ValueError):
            buf.collect(msg, attachment=attachment)

    def test_selected_smaller_variant_and_first_duplicate(self):
        buf = bt.MediaGroupBuffer()
        msg = self.message(photo=[photo(), photo("LARGE", 100)], video=video())
        self.assertEqual(buf.collect(msg, attachment=msg.choose_photo(max_width=10)), "added")
        self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "duplicate")
        self.assertEqual(buf.collect(msg, attachment=msg.video), "duplicate")
        with self.assertRaises(ValueError):
            buf.collect(msg, attachment=replace(msg.best_photo, file_id="UNREPORTED"))
        items = buf.take(chat_id=82, media_group_id="ALBUM")
        self.assertEqual([(i.chat_id, i.message_id, i.media_group_id, i.kind, i.file_id) for i in items],
                         [(82, 71, "ALBUM", "photo", "SMALL")])
        self.assertEqual(buf.collect(msg, attachment=msg.video), "added")
        self.assertEqual(buf.take(chat_id=82, media_group_id="ALBUM")[0].kind, "video")
        self.bot.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_arrival_order_scoped_groups_and_explicit_clear(self):
        buf = bt.MediaGroupBuffer()
        for mid, chat, group in [(9, 82, " آلبوم "), (1, 82, " آلبوم "), (9, 83, " آلبوم "), (9, 82, "آلبوم")]:
            msg = self.message(mid, chat, group, photo=[photo(str(mid))])
            self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")
        self.assertEqual(buf.take(chat_id=82, media_group_id="missing"), ())
        self.assertEqual(buf.clear(chat_id=82, media_group_id="missing"), 0)
        self.assertEqual([x.message_id for x in buf.take(chat_id=82, media_group_id=" آلبوم ")], [9, 1])
        self.assertEqual(buf.clear(chat_id=83, media_group_id=" آلبوم "), 1)
        self.assertEqual(buf.clear(chat_id=83, media_group_id=" آلبوم "), 0)
        self.assertEqual(buf.take(chat_id=82, media_group_id="آلبوم")[0].message_id, 9)

    def test_capacity_limits_duplicate_and_reopen(self):
        buf = bt.MediaGroupBuffer(max_groups=1, max_items_per_group=2)
        first = self.message(photo=[photo()])
        second = self.message(72, photo=[photo()])
        third = self.message(73, photo=[photo()])
        other = self.message(chat=83, photo=[photo()])
        self.assertEqual(buf.collect(first, attachment=first.best_photo), "added")
        self.assertEqual(buf.collect(second, attachment=second.best_photo), "added")
        self.assertEqual(buf.collect(first, attachment=first.best_photo), "duplicate")
        for msg in (third, other):
            with self.assertRaises(BufferError):
                buf.collect(msg, attachment=msg.best_photo)
        self.assertEqual([x.message_id for x in buf.take(chat_id=82, media_group_id="ALBUM")], [71, 72])
        self.assertEqual(buf.collect(other, attachment=other.best_photo), "added")
        self.assertEqual(buf.clear(chat_id=83, media_group_id="ALBUM"), 1)
        self.assertEqual(buf.collect(first, attachment=first.best_photo), "added")

    def test_exact_aggregate_utf8_budget_and_release(self):
        # 2-byte group + 4-byte file = 6 bytes per accepted item.
        buf = bt.MediaGroupBuffer(max_utf8_bytes=12)
        items = [self.message(mid, group="آ", photo=[photo("😀")]) for mid in (1, 2, 3)]
        for msg in items[:2]:
            self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")
        self.assertEqual(buf.collect(items[0], attachment=items[0].best_photo), "duplicate")
        with self.assertRaises(BufferError):
            buf.collect(items[2], attachment=items[2].best_photo)
        self.assertEqual(len(buf.take(chat_id=82, media_group_id="آ")), 2)
        self.assertEqual(buf.collect(items[2], attachment=items[2].best_photo), "added")
        self.assertEqual(buf.clear(chat_id=82, media_group_id="آ"), 1)
        for msg in items[:2]:
            self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")

    def test_malformed_and_oversize_metadata_rejected_neutrally(self):
        buf = bt.MediaGroupBuffer()
        attachment = bt.PhotoSize("SMALL", "UNIQUE", 10, 10)
        for value in (None, True, "", " ", "PRIVATE\ud800", "x"*129):
            msg = self.message(group=value, photo=[photo()])
            with self.assertRaises((ValueError, TypeError)) as caught:
                buf.collect(msg, attachment=attachment)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for value in ("https://PRIVATE", "attach://PRIVATE", "PRIVATE\ud800", "x"*1025, ""):
            msg = self.message(photo=[photo(value)])
            with self.assertRaises(ValueError) as caught:
                buf.collect(msg, attachment=replace(attachment, file_id=value))
            self.assertNotIn("PRIVATE", str(caught.exception))
        for bad_id in (True, 2**63, -(2**63)-1):
            msg = bt.Message(bad_id, bt.Chat(82), None, {"media_group_id":"ALBUM", "photo":[photo()]}, self.bot)
            with self.assertRaises((TypeError, ValueError)):
                buf.collect(msg, attachment=attachment)
        self.assertEqual(buf.take(chat_id=82, media_group_id="ALBUM"), ())
        msg = self.message(-(2**63), 2**63-1, "😀"*128, photo=[photo("😀"*1024)])
        self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")
        self.assertEqual(buf.clear(chat_id=2**63-1, media_group_id="😀"*128), 1)

    def test_unsupported_mismatched_and_inventory_bound(self):
        buf = bt.MediaGroupBuffer()
        msg = self.message(photo=[photo()])
        for attachment in (None, bt.Document("SMALL", "UNIQUE"), bt.Video("SMALL", "UNIQUE", 10, 10, 1)):
            with self.assertRaises((TypeError, ValueError)):
                buf.collect(msg, attachment=attachment)
        oversize = self.message(photo=[photo()] * 129)
        with self.assertRaises(ValueError):
            buf.collect(oversize, attachment=msg.best_photo)
        self.assertEqual(buf.take(chat_id=82, media_group_id="ALBUM"), ())
        maximum = self.message(photo=[photo()] * 128)
        self.assertEqual(buf.collect(maximum, attachment=msg.best_photo), "added")

    def test_contradictory_raw_ids_rejected_even_on_duplicate(self):
        buf = bt.MediaGroupBuffer()
        msg = self.message(photo=[photo()])
        self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")
        for raw in (
            {"message_id": 72}, {"message_id": True}, {"message_id": None},
            {"chat": {"id": 83}}, {"chat": {"id": True}}, {"chat": None},
            {"chat": []}, {"chat": {"id": 2**63}},
        ):
            candidate = self.message(photo=[photo()])
            candidate.raw.update(raw)
            with self.assertRaises((TypeError, ValueError)):
                buf.collect(candidate, attachment=candidate.best_photo)
        self.assertEqual(buf.take(chat_id=82, media_group_id="ALBUM")[0].message_id, 71)
        for raw in ({"media_group_id": "ALBUM", "photo": [photo()]},
                    {"media_group_id": "ALBUM", "photo": [photo()], "chat": {}}):
            partial = bt.Message(71, bt.Chat(82), None, raw, self.bot)
            self.assertEqual(buf.collect(partial, attachment=partial.best_photo), "added")
            self.assertEqual(buf.clear(chat_id=82, media_group_id="ALBUM"), 1)

    def test_detachment_repr_and_factory_only(self):
        buf = bt.MediaGroupBuffer()
        msg = self.message(group="PRIVATE-GROUP", photo=[photo("PRIVATE-FILE")], text="PRIVATE-TEXT")
        self.assertEqual(buf.collect(msg, attachment=msg.best_photo), "added")
        msg.raw["photo"][0]["file_id"] = "CHANGED"
        msg.raw["media_group_id"] = "CHANGED"
        item = buf.take(chat_id=82, media_group_id="PRIVATE-GROUP")[0]
        self.assertEqual(item.file_id, "PRIVATE-FILE")
        self.assertEqual(item.media_group_id, "PRIVATE-GROUP")
        self.assertNotIn("PRIVATE", repr(item))
        with self.assertRaises(FrozenInstanceError):
            item.file_id = "CHANGED"
        with self.assertRaises(TypeError):
            item.__init__()
        with self.assertRaises(TypeError):
            bt.MediaGroupItem()
        self.assertIs(copy.copy(item), item)
        self.assertIs(copy.deepcopy(item), item)
        with self.assertRaises(TypeError):
            pickle.dumps(item)
        with self.assertRaises(TypeError):
            item.__setstate__([99, "changed", 99, "video", "changed"])
        self.assertEqual((item.chat_id, item.media_group_id, item.message_id, item.kind, item.file_id),
                         (82, "PRIVATE-GROUP", 71, "photo", "PRIVATE-FILE"))
        for duplicate in (copy.copy, copy.deepcopy):
            with self.assertRaises(TypeError):
                duplicate(buf)
        with self.assertRaises(TypeError):
            buf.__init__()
        fresh = self.message(group="SYNTHETIC-FRESH", photo=[photo("SYNTHETIC-FILE")])
        self.assertEqual(buf.collect(fresh, attachment=fresh.best_photo), "added")
        for operation in (buf.__getstate__, buf.__reduce__, lambda: buf.__reduce_ex__(4),
                          lambda: pickle.dumps(buf), lambda: buf.__setstate__(None)):
            with self.assertRaises(TypeError):
                operation()
        retained = buf.take(chat_id=82, media_group_id="SYNTHETIC-FRESH")
        self.assertEqual(len(retained), 1)
        self.assertEqual(retained[0].file_id, "SYNTHETIC-FILE")

    def test_config_and_key_exact_types(self):
        for config in ({"max_groups": True}, {"max_items_per_group": 0}, {"max_groups": 1025},
                       {"max_items_per_group": 129}, {"max_groups": 1024, "max_items_per_group": 17},
                       {"max_utf8_bytes": 64*1024*1024+1}, {"max_utf8_bytes": False}):
            with self.assertRaises((TypeError, ValueError)):
                bt.MediaGroupBuffer(**config)
        buf = bt.MediaGroupBuffer()
        with self.assertRaises(TypeError):
            buf.take(chat_id=True, media_group_id="ALBUM")
        with self.assertRaises(ValueError):
            buf.clear(chat_id=82, media_group_id=" ")
