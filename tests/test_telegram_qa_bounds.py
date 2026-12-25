"""Deferred fixtures for exact provider limits and legacy adapter compatibility."""
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class TelegramQABoundsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, json.loads(request.content), request.url.host))
            result = True if method == "setMyShortDescription" else {"message_id": 8, "chat": {"id": 42}}
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_short_description_provider_limits_and_clear(self):
        await self.telegram.set_my_short_description("a" * 120)
        await self.telegram.set_my_short_description("")
        with self.assertRaisesRegex(ValueError, "120"):
            await self.telegram.set_my_short_description("a" * 121)
        await self.bale.set_my_short_description("a" * 255)
        with self.assertRaisesRegex(ValueError, "255"):
            await self.bale.set_my_short_description("a" * 256)
        self.assertEqual([(host, len(params["short_description"])) for _, params, host in self.calls], [
            ("api.telegram.org", 120), ("api.telegram.org", 0), ("tapi.bale.ai", 255)
        ])

    async def test_plain_typed_audio_voice_caption_limit_before_upload(self):
        for method in (self.telegram.send_audio, self.telegram.send_voice):
            await method(42, "synthetic-file-id", caption="x" * 1024)
            # Missing file would fail at upload-open if the caption preflight
            # were not enforced first.
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "1024"):
                    await method(42, Path(directory) / "missing.ogg", caption="x" * 1025)
        for method in (self.bale.send_audio, self.bale.send_voice):
            await method(42, "synthetic-file-id", caption="x" * 4096)
            with self.assertRaisesRegex(ValueError, "4096"):
                await method(42, "synthetic-file-id", caption="x" * 4097)
        self.assertEqual([(host, len(params["caption"])) for _, params, host in self.calls], [
            ("api.telegram.org", 1024), ("api.telegram.org", 1024),
            ("tapi.bale.ai", 4096), ("tapi.bale.ai", 4096)
        ])

    async def test_constructorless_bale_adapter_member_count_wire(self):
        class LegacyAdapter(bt.Bot):
            def __init__(self):
                self.calls = []

            async def _private_request(self, method, params, **kwargs):
                self.calls.append((method, params))
                return 5

        adapter = LegacyAdapter()
        self.assertEqual(await adapter.get_chat_members_count(-42), 5)
        self.assertEqual(adapter.calls, [("getChatMembersCount", {"chat_id": -42})])
