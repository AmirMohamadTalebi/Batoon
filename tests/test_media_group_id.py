"""Deferred offline regressions for the documented incoming album ID."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


IDS = {"file_id": "SYNTHETIC_MEDIA", "file_unique_id": "SYNTHETIC_UNIQUE"}
PHOTO = {**IDS, "width": 10, "height": 20}


def event(**fields):
    return {"update_id": 41, "message": {"message_id": 71, "chat": {"id": 82}, **fields}}


class MediaGroupIDTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_opaque_exact_unicode_reported_identifier(self):
        f = bt.filters
        for group_id in ("SYNTHETIC-GROUP", "آلبوم 😀", "  opaque  ", "001", "opaque:part/2"):
            msg = self.message(media_group_id=group_id, photo=[PHOTO])
            self.assertEqual(msg.media_group_id, group_id)
            self.assertTrue(f.has_media_group.matches(msg))
            self.assertTrue(f.media_group_id(group_id).matches(msg))
            self.assertFalse(f.media_group_id(group_id + "x").matches(msg))
            self.assertEqual(msg.raw["media_group_id"], group_id)
            self.assertNotIn(group_id, repr(msg))
        self.assertFalse(f.media_group_id("synthetic-group").matches(
            self.message(media_group_id="SYNTHETIC-GROUP"),
        ))
        self.assertEqual(self.bot.mock_calls, [])

    def test_missing_empty_and_malformed_retain_raw_but_not_typed(self):
        f = bt.filters
        class StrSubclass(str):
            pass
        for malformed in (None, "", " \t", 7, True, [], {}, "PRIVATE-MARKER\ud800",
                          StrSubclass("SYNTHETIC-GROUP")):
            msg = self.message(media_group_id=malformed, photo=[PHOTO])
            self.assertIsNone(msg.media_group_id)
            self.assertFalse(f.has_media_group.matches(msg))
            self.assertFalse(f.media_group_id("SYNTHETIC-GROUP").matches(msg))
            self.assertIs(msg.raw["media_group_id"], malformed)
        self.assertIsNone(self.message(photo=[PHOTO]).media_group_id)
        self.assertFalse(f.has_media_group.matches(self.message(photo=[PHOTO])))
        self.assertEqual(self.bot.mock_calls, [])

    def test_presence_is_reported_id_only_not_media_or_completion_inference(self):
        f = bt.filters
        msg = self.message(media_group_id="SYNTHETIC-GROUP", text="other")
        self.assertTrue(f.has_media_group.matches(msg))
        self.assertTrue(f.media_group_id("SYNTHETIC-GROUP").matches(msg))
        self.assertFalse(f.has_attachment.matches(msg))
        self.assertFalse(f.has_media_group.matches(self.message(
            reply_to_message=event(media_group_id="SYNTHETIC-GROUP", photo=[PHOTO])["message"],
        )))
        self.assertFalse(f.has_media_group.matches(self.message(photo=[PHOTO], forward_from_message_id=7)))

    def test_strict_config_and_custom_accessor_shape(self):
        f = bt.filters
        class StrSubclass(str):
            pass
        for invalid in (None, 7, True, [], StrSubclass("SYNTHETIC-GROUP")):
            with self.assertRaises(TypeError):
                f.media_group_id(invalid)
        for invalid in ("", " ", "PRIVATE-MARKER\ud800"):
            with self.assertRaises(ValueError) as caught:
                f.media_group_id(invalid)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
        class CustomMessage(bt.Message):
            @property
            def media_group_id(self):
                return True
        self.assertFalse(f.has_media_group.matches(CustomMessage(71, bt.Chat(82), None, {}, self.bot)))
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            self.app.on_message(f.media_group_id)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(f.media_group_id)

    async def test_real_chat_scoped_group_route_and_ordinary_media_fallback(self):
        f = bt.filters
        album, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(f.chat_id(82) & f.media_group_id("SYNTHETIC-GROUP") & f.has_attachment)(album)
        self.app.on_message(fallback)
        for raw in (
            event(photo=[PHOTO]),
            event(media_group_id="other", photo=[PHOTO]),
            event(media_group_id="SYNTHETIC-GROUP", photo=[PHOTO], chat={"id": 83}),
            event(media_group_id="SYNTHETIC-GROUP", text="no attachment"),
            event(media_group_id="", photo=[PHOTO]),
        ):
            await self.app.dispatch(raw)
        album.assert_not_called()
        self.assertEqual(fallback.await_count, 5)
        await self.app.dispatch(event(media_group_id="SYNTHETIC-GROUP", photo=[PHOTO]))
        album.assert_awaited_once()
        self.assertEqual(album.await_args.args[0].media_group_id, "SYNTHETIC-GROUP")
        self.assertEqual(fallback.await_count, 5)
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
