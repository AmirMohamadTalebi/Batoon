"""Deferred offline regressions for explicit inline callback text edits."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramInlineEditTextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.result = True

        def fake_api(request):
            body = json.loads(request.content)
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1], body))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    @staticmethod
    def callback(bot, **fields):
        return bt.CallbackQuery.from_dict(bot, {"id": "test", "data": "select", "from": {"id": 7, "first_name": "Fixture", "is_bot": False},
                                                "inline_message_id": "SYNTHETIC_INLINE", **fields})

    async def test_only_inline_identifier_sent_and_no_automatic_ack(self):
        query = self.callback(self.telegram, chat_instance="opaque-not-chat-id")
        self.assertIsNone(query.message)
        self.assertTrue(await query.edit_inline_text("new text"))
        self.assertEqual(self.posts, [("api.telegram.org", "editMessageText",
                                       {"inline_message_id": "SYNTHETIC_INLINE", "text": "new text"})])
        self.assertIsNone(query.chat_id)
        self.assertEqual(query.raw["inline_message_id"], "SYNTHETIC_INLINE")
        with self.assertRaisesRegex(ValueError, "no valid attached message"):
            await query.edit_text("ordinary edit must not fall back")
        self.assertTrue(await query.answer())
        self.assertEqual(self.posts[-1][1], "answerCallbackQuery")

    async def test_native_markup_preview_and_no_mutation(self):
        query = self.callback(self.telegram)
        markup = bt.InlineKeyboard().row(bt.InlineButton.callback("Fixture", "select"))
        await query.edit_inline_text("new", reply_markup=markup, disable_web_page_preview=True)
        self.assertEqual(self.posts[-1][2], {"inline_message_id": "SYNTHETIC_INLINE", "text": "new",
                                            "reply_markup": markup.to_dict(),
                                            "link_preview_options": {"is_disabled": True}})
        await query.edit_inline_text("clear", reply_markup=None)
        self.assertEqual(self.posts[-1][2]["reply_markup"], {"inline_keyboard": []})
        self.assertNotIn("reply_markup", query.raw)
        opts = {"is_disabled": False}
        await query.edit_inline_text("new", link_preview_options=opts, parse_mode="MarkdownV2")
        self.assertEqual(self.posts[-1][2]["link_preview_options"], opts)
        self.assertEqual(opts, {"is_disabled": False})

    async def test_ambiguous_malformed_attached_or_special_raw_never_edits(self):
        for fields in (
            {"inline_message_id": None}, {"inline_message_id": ""}, {"inline_message_id": 8},
            {"inline_message_id": "\ud800"}, {"message": None}, {"message": {}},
            {"message": {"message_id": 12, "date": 123, "chat": {"id": 42}}},
            {"message_id": 12}, {"chat_id": 42}, {"business_connection_id": "special"},
            {"guest_query_id": "special"}, {"receiver_user": {"id": 7}}, {"ephemeral_message_id": 7},
        ):
            with self.assertRaisesRegex(ValueError, "unambiguous ordinary Telegram inline target"):
                await self.callback(self.telegram, **fields).edit_inline_text("unsafe")
        query = self.callback(self.telegram)
        query.raw["id"] = "different"
        with self.assertRaisesRegex(ValueError, "inconsistent identifier"):
            await query.edit_inline_text("unsafe")
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.callback(self.bale).edit_inline_text("unsafe")
        self.assertEqual(self.posts, [])

    async def test_bound_options_forbid_target_override_and_bad_markup(self):
        query = self.callback(self.telegram)
        for kwargs in ({"chat_id": 42}, {"message_id": 12}, {"inline_message_id": "other"},
                       {"message_thread_id": 7}, {"rich_message": {}},
                       {"business_connection_id": "special"}, {"ephemeral_message_parameters": {}},
                       {"reply_parameters": {"ephemeral_message_id": 8}}):
            with self.assertRaises((ValueError, TypeError)):
                await query.edit_inline_text("unsafe", **kwargs)
        for markup in (bt.ReplyKeyboardMarkup().row("text"), {"keyboard": []},
                       {"inline_keyboard": {}}, {"inline_keyboard": [], "keyboard": []}):
            with self.assertRaises((ValueError, TypeError)):
                await query.edit_inline_text("unsafe", reply_markup=markup)
        with self.assertRaisesRegex(TypeError, "Do not combine"):
            await query.edit_inline_text("unsafe", disable_web_page_preview=True, link_preview_options={})
        for text in ("", " ", "\ud800", None):
            with self.assertRaises((ValueError, TypeError)):
                await query.edit_inline_text(text)
        self.assertEqual(self.posts, [])

    async def test_only_true_receipt_accepted_without_retry_and_raw_escape(self):
        query = self.callback(self.telegram)
        for bad in (False, 1, None, {"message_id": 12, "chat": {"id": 42}}):
            self.result = bad
            with self.assertRaises(bt.ResponseError):
                await query.edit_inline_text("new")
        self.assertEqual(len(self.posts), 4)
        self.result = True
        self.assertTrue(await self.telegram.call("editMessageText", inline_message_id="explicit-raw",
                                                text="new", disable_web_page_preview=True))
        self.assertIs(self.posts[-1][2]["disable_web_page_preview"], True)
