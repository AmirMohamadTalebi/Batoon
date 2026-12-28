"""Offline caller-driven temporary Telegram text drafts, not final sends."""
from dataclasses import replace
import json
import unittest

import httpx
import batoon as bt


class IntSubtype(int):
    pass


class StrSubtype(str):
    pass


class TelegramTextDraftTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []
        self.result = True

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.posts.append((request.url.host, method, body))
            if method == "sendMessageDraft":
                return httpx.Response(200, json={"ok": True, "result": self.result})
            if method == "sendMessage":
                return httpx.Response(200, json={"ok": True, "result": {
                    "message_id": 64, "chat": {"id": body["chat_id"], "type": "private"},
                    "text": body["text"],
                    **({"message_thread_id": body["message_thread_id"]} if "message_thread_id" in body else {}),
                }})
            self.fail(f"unexpected method: {method}")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("1:synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    def message(self, *, bot=None, **extra):
        return bt.Message.from_dict(bot or self.telegram, {
            "message_id": 5, "chat": {"id": 42, "type": "private"}, **extra,
        })

    async def test_cumulative_preview_and_separate_final_send(self):
        message = self.message(message_thread_id=7, is_topic_message=True)
        for text in ("", "پاسخ شما", "پاسخ شما آماده است"):
            self.assertIs(await message.show_draft(505, text), True)
        self.assertEqual(len(self.posts), 3)
        sent = await message.answer("پاسخ شما آماده است.")
        self.assertEqual(sent.message_id, 64)
        self.assertEqual(self.posts, [
            ("api.telegram.org", "sendMessageDraft", {
                "chat_id": 42, "draft_id": 505, "text": text, "message_thread_id": 7,
            }) for text in ("", "پاسخ شما", "پاسخ شما آماده است")
        ] + [("api.telegram.org", "sendMessage", {
            "chat_id": 42, "text": "پاسخ شما آماده است.", "message_thread_id": 7,
        })])

    async def test_exact_wire_valid_bounds_and_negative_draft_id(self):
        for chat, draft, text, topic in ((1, -1, "", None),
                                          (2**52-1, -(2**63), "😀"*4096, 2**31-1),
                                          (42, 2**63-1, " ", 7)):
            self.assertIs(await self.telegram.send_message_draft(chat, draft, text, message_thread_id=topic), True)
            expected = {"chat_id": chat, "draft_id": draft, "text": text}
            if topic is not None:
                expected["message_thread_id"] = topic
            self.assertEqual(self.posts[-1], ("api.telegram.org", "sendMessageDraft", expected))

    async def test_invalid_inputs_rejected_before_io(self):
        for chat in (-1, 0, 2**52, True, 1.0, "42", "@bot", IntSubtype(42)):
            with self.subTest(chat=chat):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.send_message_draft(chat, 7, "hello")
        for draft in (0, 2**63, -(2**63)-1, True, "7", 7.0, IntSubtype(7)):
            with self.subTest(draft=draft):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.send_message_draft(42, draft, "hello")
        for text in (None, b"x", 7, StrSubtype("x"), "x"*4097, "\ud800"):
            with self.subTest(text=repr(text)[:40]):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.send_message_draft(42, 7, text)
        for topic in (0, -1, 2**31, 2**63, True, 1.0, "7", IntSubtype(7)):
            with self.subTest(topic=topic):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.send_message_draft(42, 7, "hello", message_thread_id=topic)
        with self.assertRaises(TypeError):
            await self.telegram.send_message_draft(42,7,"hello",parse_mode="HTML")
        self.assertEqual(self.posts, [])

    async def test_bale_unsupported_and_special_context_fails_closed(self):
        with self.assertRaises(ValueError):
            await self.bale.send_message_draft(42, 7, "hello")
        with self.assertRaises(ValueError):
            await self.message(bot=self.bale).show_draft(7,"hello")
        for field in ("business_connection_id", "guest_query_id", "direct_messages_topic",
                      "direct_messages_topic_id", "receiver_user", "ephemeral_message_id",
                      "ephemeral_message_parameters", "receiver_user_id", "callback_query_id"):
            for value in (None, "", 7):
                with self.subTest(field=field,value=value):
                    with self.assertRaises(ValueError):
                        await self.message(**{field:value}).show_draft(7,"hello")
        for chat_type in ("group", "supergroup", "channel"):
            # Even contradictory positive group IDs cannot enter a draft send.
            with self.assertRaises(ValueError):
                await self.message(chat={"id":42,"type":chat_type}).show_draft(7,"hello")
        with self.assertRaises(ValueError):
            await self.message(chat={"id":42,"type":"private","is_direct_messages":False}).show_draft(7,"hello")
        self.assertEqual(self.posts, [])

    async def test_bound_route_metadata_validation(self):
        for extra in ({"message_thread_id":2**31}, {"message_thread_id":True},
                      {"message_thread_id":0}, {"is_topic_message":True},
                      {"is_topic_message":False}, {"chat":{"id":-42,"type":"private"}},
                      {"message_id":0}):
            with self.subTest(extra=extra):
                with self.assertRaises((ValueError, TypeError)):
                    await self.message(**extra).show_draft(-9,"hello")
        message = self.message()
        for raw in ({}, {"chat":{"id":43,"type":"private"}},
                    {"chat":{"id":42,"type":"supergroup"}},
                    {"chat":{"id":42,"type":StrSubtype("private")}}):
            with self.assertRaises((ValueError, TypeError)):
                await replace(message,raw=raw).show_draft(7,"hello")
        with self.assertRaises(ValueError):
            await replace(message,chat=replace(message.chat,type="group")).show_draft(7,"hello")
        self.assertEqual(self.posts, [])

    async def test_receipt_boolean_exact_and_no_implicit_retry_or_final_send(self):
        for result in (True, False):
            self.result = result
            self.assertIs(await self.message().show_draft(7,"preview"), result)
        for result in (None, 0, 1, "true", {}, []):
            self.result = result
            with self.assertRaises(bt.ResponseError):
                await self.telegram.send_message_draft(42,7,"preview")
        self.assertEqual(len(self.posts),8)
        self.assertTrue(all(method == "sendMessageDraft" for _,method,_ in self.posts))

    async def test_transport_timeout_rate_limit_and_redirect_are_not_retried(self):
        for kind in ("timeout","rate_limit","redirect"):
            attempts = []
            def fake(request):
                attempts.append(request.url.host)
                if kind == "timeout":
                    raise httpx.ReadTimeout("synthetic transport timeout",request=request)
                if kind == "rate_limit":
                    return httpx.Response(429,json={"ok":False,"error_code":429,
                                                   "description":"synthetic limit","parameters":{"retry_after":1}})
                return httpx.Response(302,headers={"Location":"https://unexpected.invalid/sendMessageDraft"})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake),trust_env=False,
                                         follow_redirects=True) as http:
                bot=bt.Bot("1:synthetic",platform="telegram",http_client=http)
                with self.assertRaises((bt.NetworkError,bt.APIError,bt.ResponseError)):
                    await bot.send_message_draft(42,7,"preview")
            self.assertEqual(attempts, ["api.telegram.org"])

    async def test_scope_read_never_executes_custom_equality(self):
        class EqualityTrap(str):
            def __eq__(self, _): self.fail()
            @staticmethod
            def fail(): raise AssertionError("custom equality must not run")
        message = self.message()
        forged = replace(message,raw={"chat":{"id":42,"type":EqualityTrap("private")}})
        with self.assertRaises(ValueError):
            await forged.show_draft(7,"hello")
        forged = replace(message,chat=replace(message.chat,type=EqualityTrap("private")))
        with self.assertRaises(ValueError):
            await forged.show_draft(7,"hello")
        self.assertEqual(self.posts,[])
