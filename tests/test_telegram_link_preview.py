"""Deferred offline fixtures for Telegram Bot API 7.0 link-preview migration."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramLinkPreviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42}} if method == "sendMessage" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    def message(self, bot):
        return bt.Message.from_dict(bot, {"message_id": 25, "date": 123, "chat": {"id": 42, "type": "private"}})

    async def test_native_typed_send_and_bound_text_edit_translate_boolean(self):
        message = self.message(self.telegram)
        handle = bt.MessageHandle.from_message(message)
        callback = bt.CallbackQuery.from_dict(self.telegram, {"id": "test", "data": "select",
                                                                "message": message.raw})
        for operation, args in (
            (self.telegram.send_text, (42, "https://example.invalid")),
            (message.answer, ("https://example.invalid",)),
            (message.reply, ("https://example.invalid",)),
            (message.edit_text, ("https://example.invalid",)),
            (handle.edit_text, ("https://example.invalid",)),
            (callback.edit_text, ("https://example.invalid",)),
        ):
            for disabled in (True, False):
                await operation(*args, disable_web_page_preview=disabled)
                body = self.posts[-1][2]
                self.assertEqual(body["link_preview_options"], {"is_disabled": disabled})
                self.assertNotIn("disable_web_page_preview", body)
        self.assertEqual(self.posts[4][2]["reply_parameters"], {"message_id": 25})

    async def test_invalid_or_mixed_options_fail_before_io(self):
        message = self.message(self.telegram)
        handle = bt.MessageHandle.from_message(message)
        for method, args in ((self.telegram.send_text, (42, "text")),
                             (message.edit_text, ("text",)), (handle.edit_text, ("text",))):
            for bad in (None, 0, 1, "true", [], {}):
                with self.assertRaisesRegex(TypeError, "must be a boolean"):
                    await method(*args, disable_web_page_preview=bad)
            for native in (None, {}, {"is_disabled": False}):
                with self.assertRaisesRegex(TypeError, "Do not combine"):
                    await method(*args, disable_web_page_preview=True, link_preview_options=native)
        self.assertEqual(self.posts, [])

    async def test_default_native_options_raw_paths_and_bale_unchanged(self):
        url = "https://example.invalid"
        native = {"is_disabled": False, "url": url}
        await self.telegram.send_text(42, url)
        self.assertNotIn("link_preview_options", self.posts[-1][2])
        await self.telegram.send_text(42, url, link_preview_options=native)
        self.assertEqual(self.posts[-1][2]["link_preview_options"], native)
        await self.message(self.telegram).edit_text(url, link_preview_options=native)
        self.assertEqual(self.posts[-1][2]["link_preview_options"], native)
        self.assertEqual(native, {"is_disabled": False, "url": url})
        # Deliberately raw paths do not apply compatibility transformations.
        await self.telegram.send_message(42, url, disable_web_page_preview=True)
        self.assertIs(self.posts[-1][2]["disable_web_page_preview"], True)
        await self.telegram.call("editMessageText", chat_id=42, message_id=25,
                                 text=url, disable_web_page_preview=True)
        self.assertIs(self.posts[-1][2]["disable_web_page_preview"], True)
        for operation, args in ((self.bale.send_text, (42, url)),
                                (self.message(self.bale).edit_text, (url,))):
            await operation(*args, disable_web_page_preview=True)
            self.assertEqual(self.posts[-1][0], "tapi.bale.ai")
            self.assertIs(self.posts[-1][2]["disable_web_page_preview"], True)
            self.assertNotIn("link_preview_options", self.posts[-1][2])
