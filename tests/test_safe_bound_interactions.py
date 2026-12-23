"""Synthetic, offline checks for explicit actions and typed bound targets."""

import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


class BoundInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = True

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_INTERACTIONS", http_client=http)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": -42}, **fields})

    def callback(self, query_id="fixture"):
        return bt.CallbackQuery.from_dict(self.bot, {"id": query_id, "message": self.message().raw})

    async def test_typing_and_other_actions_each_send_one_chat_request(self):
        message = self.message()
        self.assertIs(await message.typing(), True)
        self.result = False
        self.assertIs(await message.send_chat_action("upload_photo"), False)
        self.assertEqual(self.calls, [
            ("sendChatAction", {"chat_id": -42, "action": "typing"}),
            ("sendChatAction", {"chat_id": -42, "action": "upload_photo"}),
        ])

    async def test_invalid_or_topic_action_never_sends_to_main_chat(self):
        with self.assertRaisesRegex(TypeError, "action"):
            await self.message().send_chat_action(True)
        with self.assertRaisesRegex(ValueError, "Unsupported chat action") as caught:
            await self.message().send_chat_action("private-unrecognized-marker")
        self.assertNotIn("private-unrecognized-marker", str(caught.exception))
        for thread_id in (7, True, "7"):
            with self.subTest(thread_id=thread_id), self.assertRaisesRegex(ValueError, "topic"):
                await self.message(message_thread_id=thread_id).typing()
        with self.assertRaisesRegex(TypeError, "chat ID"):
            await self.message(chat={"id": True}).send_chat_action("typing")
        self.assertEqual(self.calls, [])

    async def test_reply_id_uses_attached_same_chat_only(self):
        valid = {"message_id": 2, "chat": {"id": -42}}
        self.assertEqual(self.message(reply_to_message=valid).reply_id, 2)
        self.assertEqual(self.message(reply_to_message={**valid, "message_id": 0}).reply_id, 0)
        self.assertIsNone(self.message(forward_from_message_id=2).reply_id)
        for attached in (None, {}, {**valid, "message_id": True}, {**valid, "chat": {"id": -43}},
                         {**valid, "chat": {"id": "-42"}}):
            with self.subTest(attached=attached):
                self.assertIsNone(self.message(reply_to_message=attached).reply_id)
        self.assertEqual(self.calls, [])

    async def test_callback_validation_is_local_and_does_not_expose_encoding_failure_content(self):
        callback = self.callback()
        for bad in (0, 1, "yes", None):
            with self.subTest(flag=bad), self.assertRaisesRegex(TypeError, "show_alert"):
                await callback.answer("ok", show_alert=bad)
        with self.assertRaisesRegex(TypeError, "text"):
            await callback.answer(b"private")
        with self.assertRaisesRegex(ValueError, "UTF-8") as invalid_text:
            await callback.answer("private-unencodable\ud800")
        self.assertNotIn("private-unencodable", str(invalid_text.exception))
        self.assertIsNone(invalid_text.exception.__context__)
        with self.assertRaisesRegex(ValueError, "blank"):
            await self.callback(" \n").answer()
        with self.assertRaisesRegex(ValueError, "UTF-8") as invalid_id:
            await self.callback("private-id\ud800").answer()
        self.assertNotIn("private-id", str(invalid_id.exception))
        self.assertIsNone(invalid_id.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_edits_validate_text_and_target_without_changing_valid_wire_values(self):
        message = self.message()
        for run, label in ((message.edit_text, "text"), (message.edit_caption, "caption"),
                           (self.callback().edit_text, "text"), (self.callback().edit_caption, "caption")):
            with self.subTest(label=label):
                with self.assertRaisesRegex(TypeError, label):
                    await run(12)
                with self.assertRaisesRegex(ValueError, "UTF-8") as caught:
                    await run("private-bytes\ud800")
                self.assertIsNone(caught.exception.__context__)
        with self.assertRaisesRegex(TypeError, "override"):
            await message.edit_text("ok", inline_message_id="different-message")
        with self.assertRaisesRegex(TypeError, "message ID"):
            await self.message(message_id=True).edit_reply_markup(None)
        self.assertEqual(self.calls, [])
        self.assertIs(await message.edit_caption(""), True)
        self.assertIs(await self.callback().answer("سلام", show_alert=True), True)
        self.assertEqual(self.calls, [
            ("editMessageCaption", {"chat_id": -42, "message_id": 9, "caption": ""}),
            ("answerCallbackQuery", {"callback_query_id": "fixture", "text": "سلام", "show_alert": True}),
        ])
