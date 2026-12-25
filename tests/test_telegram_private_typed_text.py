"""Deferred offline regressions for native Telegram private typed text and edit paths."""
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


PRIVATE = "SYNTHETIC_PRIVATE_TEXT"
TOKEN = "10:TG_SYNTHETIC"


class TelegramPrivateTypedTextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.status = 200
        self.payload = None
        self.raw_body = None

        def fake_api(request):
            body = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, body))
            if self.raw_body is not None:
                return httpx.Response(self.status, content=self.raw_body, headers={"content-type": "application/json"})
            result = {"message_id": 25, "chat": {"id": 42}} if method == "sendMessage" else True
            return httpx.Response(self.status, json=self.payload if self.payload is not None
                                  else {"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot(TOKEN, platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    def message(self, bot):
        return bt.Message.from_dict(bot, {"message_id": 12, "date": 123, "chat": {"id": 42, "type": "private"}})

    def inline(self):
        return bt.CallbackQuery.from_dict(self.telegram, {"id": "test", "data": "select",
                                                           "inline_message_id": "SYNTHETIC_INLINE"})

    def operations(self):
        ordinary = self.message(self.telegram)
        handle = bt.MessageHandle.from_message(ordinary)
        callback = bt.CallbackQuery.from_dict(self.telegram, {"id": "test", "data": "select",
                                                               "message": ordinary.raw})
        return ((self.telegram.send_text, (42, PRIVATE)), (ordinary.answer, (PRIVATE,)),
                (ordinary.edit_text, (PRIVATE,)), (handle.edit_caption, (PRIVATE,)),
                (callback.edit_text, (PRIVATE,)), (self.inline().edit_inline_text, (PRIVATE,)))

    async def test_native_typed_paths_hide_free_form_error_echo_without_retry(self):
        self.status = 400
        self.payload = {"ok": False, "error_code": 400, "description": f"echo {PRIVATE} {TOKEN}"}
        for method, args in self.operations():
            with self.assertRaises(bt.APIError) as caught:
                await method(*args)
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertNotIn(TOKEN, str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)
            self.assertIsNone(caught.exception.__context__)
        self.assertEqual(len(self.posts), len(self.operations()))

    async def test_duplicate_json_and_non_json_wire_inputs_rejected(self):
        self.raw_body = b'{"ok":true,"result":{"message_id":25,"chat":{"id":43},"chat":{"id":42}}}'
        with self.assertRaises(bt.ResponseError):
            await self.telegram.send_text(42, PRIVATE)
        self.raw_body = b'{"ok":false,"ok":true,"result":true}'
        with self.assertRaises(bt.ResponseError):
            await self.inline().edit_inline_text(PRIVATE)
        self.raw_body = None
        before = len(self.posts)
        for method, args in self.operations():
            with self.assertRaises((ValueError, TypeError)) as caught:
                await method(*args, parse_mode={"private": PRIVATE, "invalid": object()})
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        with self.assertRaises(ValueError) as caught:
            await self.message(self.telegram).edit_text(PRIVATE, reply_markup={"inline_keyboard": [["\ud800"]]})
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(len(self.posts), before)

    async def test_ambiguous_nested_edit_markup_is_not_sent_or_cached(self):
        ordinary = self.message(self.telegram)
        previous = {"inline_keyboard": [[{"text": "Old", "callback_data": "old"}]]}
        ordinary.raw["reply_markup"] = previous
        markup = {"inline_keyboard": [[{"text": "New", "callback_data": "new",
                                        1: PRIVATE, "1": "collision"}]]}
        handle = bt.MessageHandle.from_message(ordinary)
        callback = bt.CallbackQuery.from_dict(self.telegram, {"id": "test", "data": "select",
                                                               "message": ordinary.raw})
        for method in (ordinary.edit_text, handle.edit_text, callback.edit_text, self.inline().edit_inline_text):
            with self.assertRaisesRegex(ValueError, "valid UTF-8 JSON") as caught:
                await method(PRIVATE, reply_markup=markup)
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)
            self.assertIsNone(caught.exception.__context__)
            self.assertIs(ordinary.raw["reply_markup"], previous)
        self.assertEqual(self.posts, [])

        # Preserve the old normalization on Bale (last JSON key wins).
        bale = self.message(self.bale)
        await bale.edit_text("legacy", reply_markup=markup)
        self.assertEqual(bale.raw["reply_markup"]["inline_keyboard"][0][0]["1"], "collision")
        self.assertEqual(len(self.posts), 1)

    async def test_adapter_override_and_raw_and_bale_seams_preserved(self):
        native = self.message(self.telegram)
        with patch.object(self.telegram, "send_message", return_value={"message_id": 25, "chat": {"id": 42}}) as send:
            await self.telegram.send_text(42, PRIVATE)
            send.assert_awaited_once_with(42, PRIVATE)
        with patch.object(self.telegram, "call", return_value=True) as call:
            await native.edit_text(PRIVATE)
            call.assert_awaited_once_with("editMessageText", chat_id=42, message_id=12, text=PRIVATE)
        with patch.object(self.telegram, "call", return_value=True) as call:
            await self.inline().edit_inline_text(PRIVATE)
            call.assert_awaited_once_with("editMessageText", inline_message_id="SYNTHETIC_INLINE", text=PRIVATE)
        self.assertEqual(self.posts, [])
        self.status = 400
        self.payload = {"ok": False, "description": f"echo {PRIVATE} {TOKEN}"}
        with self.assertRaises(bt.APIError) as caught:
            await self.telegram.send_message(42, PRIVATE)
        self.assertIn(PRIVATE, str(caught.exception))
        self.assertNotIn(TOKEN, str(caught.exception))
        with self.assertRaises(bt.APIError) as caught:
            await self.bale.send_text(42, PRIVATE)
        self.assertIn(PRIVATE, str(caught.exception))
