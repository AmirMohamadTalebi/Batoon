"""Offline-only ordinary Telegram plain quote selection and native send fixtures."""
from dataclasses import replace
import json
import unittest

import httpx
import batoon as bt


class TelegramPlainReplyQuoteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def synthetic(request):
            body = json.loads(request.content)
            self.posts.append((request.url.host, body))
            result = {"message_id": 25, "chat": {"id": 42, "type": "supergroup"}, "text": body["text"]}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(synthetic), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    def message(self, bot=None, **extra):
        return bt.Message.from_dict(bot or self.telegram, {
            "message_id": 12, "date": 12, "chat": {"id": 42, "type": "supergroup"}, **extra,
        })

    async def test_plain_persian_emoji_and_topic_exact_wire(self):
        source = "📦 سفارش امروز سه‌شنبه"
        message = self.message(text=source, message_thread_id=8, is_topic_message=True)
        sent = await message.reply_quote("زمان را تأیید کن", quote="سه‌شنبه")
        self.assertEqual(sent.message_id, 25)
        self.assertEqual(self.posts, [("api.telegram.org", {
            "chat_id": 42, "text": "زمان را تأیید کن", "message_thread_id": 8,
            "reply_parameters": {"message_id": 12, "quote": "سه‌شنبه",
                                  "quote_position": len("📦 سفارش امروز ".encode("utf-16-le")) // 2,
                                  "allow_sending_without_reply": False},
        })])

    async def test_repeated_quote_requires_exact_python_character_start(self):
        message = self.message(text="📦 روز روز")
        for start in (None, -1, True, 2.0, 3, 10**100):
            with self.subTest(start=start), self.assertRaises((ValueError, TypeError)):
                await message.reply_quote("x", quote="روز", start=start)
        self.assertEqual(self.posts, [])
        await message.reply_quote("x", quote="روز", start=6)
        self.assertEqual(self.posts[-1][1]["reply_parameters"]["quote_position"], 7)
        with self.assertRaises(ValueError):
            await self.message(text="aaaa").reply_quote("x", quote="aa")

    async def test_caption_and_entity_outside_selection(self):
        msg = self.message(caption="📷 عکس سفارش", caption_entities=[
            {"type": "bold", "offset": 3, "length": 3},
        ])
        await msg.reply_quote("x", quote="سفارش")
        self.assertEqual(self.posts[0][1]["reply_parameters"]["quote_position"], 7)
        self.assertNotIn("message_thread_id", self.posts[0][1])
        with self.assertRaises(ValueError):
            await msg.reply_quote("x", quote="عکس")
        self.assertEqual(len(self.posts), 1)

    async def test_invalid_unicode_length_selection_and_malformed_source_no_request(self):
        cases = [
            (self.message(text="sample"), ""),
            (self.message(text="sample"), "missing"),
            (self.message(text="sample"), "SAMPLE"),
            (self.message(text="sample"), "\ud800"),
            (self.message(text="a" * 4097), "a"),
            (self.message(text="a" * 1025), "a" * 1025),
            (self.message(text=" "), " "),
            (self.message(text="abc\ud800"), "abc"),
            (self.message(), "sample"),
            (self.message(text="sample", caption="sample"), "sample"),
            (self.message(text="sample", rich_message={}), "sample"),
            (self.message(text="sample", caption_entities=[]), "sample"),
            (self.message(caption="sample", entities=[]), "sample"),
            (replace(self.message(text="sample"), text="other"), "sample"),
        ]
        for message, quote in cases:
            with self.subTest(type=type(quote)), self.assertRaises((ValueError, TypeError)) as error:
                await message.reply_quote("x", quote=quote)
            self.assertNotIn("sample", str(error.exception))
        self.assertEqual(self.posts, [])

    async def test_invalid_entities_and_overlaps_no_request(self):
        cases = [None, {}, [None], [{"type": "bold", "offset": 1, "length": 1}],
                 [{"type": "bold", "offset": 0, "length": 1}],
                 [{"type": "bold", "offset": 2, "length": 2}],
                 [{"type": "bold", "offset": 2, "length": True}],
                 [{"type": "bold", "offset": -1, "length": 1}],
                 [{"type": "bold", "offset": 2, "length": 100}],
                 [dict(type="bold", offset=0, length=2)] * 257]
        for entities in cases:
            with self.subTest(entities=type(entities)), self.assertRaises(ValueError):
                await self.message(text="📦text", entities=entities).reply_quote("x", quote="text")
        self.assertEqual(self.posts, [])

    async def test_wrong_platform_special_context_and_destination_overrides(self):
        base = self.message(text="sample")
        cases = [self.message(self.bale, text="sample"),
                 self.message(text="sample", business_connection_id="private"),
                 self.message(text="sample", guest_query_id="private"),
                 self.message(text="sample", ephemeral_message_id=1),
                 self.message(text="sample", direct_messages_topic={"topic_id": 1}),
                 self.message(text="sample", chat={"id": 0, "type": "supergroup"}),
                 self.message(text="sample", chat={"id": 42, "type": "supergroup", "is_direct_messages": True}),
                 self.message(text="sample", message_id=True),
                 self.message(text="sample", message_thread_id=0),
                 replace(base, message_id=13), replace(base, chat=bt.Chat(id=43))]
        for message in cases:
            with self.assertRaises((ValueError, TypeError)) as error:
                await message.reply_quote("x", quote="sample")
            self.assertNotIn("private", str(error.exception))
        for params in ({"chat_id": 99}, {"message_thread_id": 1}, {"reply_to_message_id": 1},
                       {"reply_parameters": {}}, {"allow_sending_without_reply": True},
                       {"quote_position": 3}, {"quote_entities": []}, {"business_connection_id": "private"}):
            with self.subTest(keys=tuple(params)), self.assertRaises((ValueError, TypeError)):
                await base.reply_quote("x", quote="sample", **params)
        self.assertEqual(self.posts, [])

    async def test_hostile_entity_mapping_and_native_receipt_mismatch(self):
        class HostileKey:
            def __hash__(self):
                return hash("type")

            def __eq__(self, other):
                raise AssertionError("custom key compared")

        msg = self.message(text="sample", entities=[{HostileKey(): "bold"}])
        with self.assertRaises(ValueError):
            await msg.reply_quote("x", quote="sample")
        self.assertEqual(self.posts, [])

        def wrong_topic(request):
            self.posts.append((request.url.host, json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 25, "chat": {"id": 42, "type": "supergroup"},
                "message_thread_id": 77, "text": "x",
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(wrong_topic), trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
            with self.assertRaises(bt.ResponseError):
                await self.message(bot, text="sample", message_thread_id=8).reply_quote("x", quote="sample")
        self.assertEqual(len(self.posts), 1)

    async def test_entity_kind_and_explicit_date_validation(self):
        for kind in ("", " ", chr(0xd800)):
            message = self.message(text="prefix sample", entities=[
                {"type": kind, "offset": 0, "length": 1},
            ])
            with self.assertRaises(ValueError):
                await message.reply_quote("x", quote="sample")
        for date in (False, 0, -1, "1", 1.0, None, 2**63):
            with self.assertRaises(ValueError):
                await self.message(text="sample", date=date).reply_quote("x", quote="sample")
        self.assertEqual(self.posts, [])
        # Future valid entity kinds outside the selected span are irrelevant.
        message = self.message(text="prefix sample", entities=[
            {"type": "future_kind", "offset": 0, "length": 1},
        ])
        await message.reply_quote("x", quote="sample")
        self.assertEqual(self.posts[0][1]["reply_parameters"]["quote_position"], 7)
        partial = self.message(text="sample")
        del partial.raw["date"]
        await partial.reply_quote("x", quote="sample")
        self.assertEqual(len(self.posts), 2)

    async def test_native_error_no_unquoted_fallback(self):
        posts = []

        def unavailable(request):
            posts.append(json.loads(request.content))
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "QUOTE_TEXT_INVALID"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable), trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
            with self.assertRaises(bt.BatoonError):
                await self.message(bot, text="sample").reply_quote("x", quote="sample")
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["reply_parameters"]["quote"], "sample")
