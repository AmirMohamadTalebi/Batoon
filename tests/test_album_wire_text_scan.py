"""Album captions retain Unicode text unchanged, with ordinary validation parity."""
import json
import unittest

import httpx
import batoon as bt
from batoon.album import _wire_text


class AlbumWireTextScanTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_unicode_public_album_payload(self):
        requests = []
        class NativeCompatibleString(str):
            pass
        caption = "سلام hello 😀 e\u0301 \ufeff"
        subclass_caption = NativeCompatibleString("پوستر")
        media = [bt.AlbumPhoto("sample-id", caption=caption),
                 bt.AlbumVideo(NativeCompatibleString("sample-video"), caption=subclass_caption)]
        def response(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": [
                {"message_id": 1, "chat": {"id": 42, "type": "private"}},
                {"message_id": 2, "chat": {"id": 42, "type": "private"}},
            ]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(response), trust_env=False) as http:
            for platform in ("bale", "telegram"):
                bot = bt.Bot("synthetic", http_client=http, platform=platform)
                result = await bot.send_media_group(42, media)
                self.assertEqual(len(result), 2)
        self.assertEqual(len(requests), 2)
        for record in requests:
            self.assertEqual(record["media"], [
                {"type": "photo", "media": "sample-id", "caption": caption},
                {"type": "video", "media": "sample-video", "caption": subclass_caption},
            ])

    def test_unicode_surrogate_boundaries_and_budget_unchanged(self):
        plain = ["", "A", "ی", "😀", "\ud7ff", "\ue000", "\U0010ffff",
                 "a"*1024, "ی"*1024, "😀"*1024]
        for value in plain:
            with self.subTest(value_length=len(value)):
                self.assertIsNone(_wire_text(value, "caption"))
        for value in ("\ud800", "\udbff", "\udc00", "\udfff", "hello\ud800", "\udfffسلام"):
            with self.assertRaisesRegex(ValueError, "^caption must contain valid Unicode text\\.$"):
                _wire_text(value, "caption")

    def test_native_compatible_subclasses_keep_existing_iteration_behavior(self):
        class NormalString(str):
            pass
        self.assertIsNone(_wire_text(NormalString("سلام"), "caption"))
        with self.assertRaises(ValueError):
            _wire_text(NormalString("\ud800"), "caption")
