"""Offline contract coverage for targeted chat administration calls."""
import json
import unittest

import httpx

import batoon as bt


class ChatAdminTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.response = {"ok": True, "result": True}
        self.status_code = 200

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["content-type"], "application/json")
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(self.status_code, json=self.response)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)

    async def test_set_title_preserves_text_and_unspecified_result(self):
        title = "  کلاس برنامه‌نویسی  "
        self.response["result"] = {"changed": True}
        self.assertEqual(await self.bot.set_chat_title(-42, title), {"changed": True})
        self.assertEqual(self.calls, [("setChatTitle", {"chat_id": -42, "title": title})])

    async def test_set_description_keeps_empty_text_and_does_not_coerce_result(self):
        self.response["result"] = None
        self.assertIsNone(await self.bot.set_chat_description("@example", ""))
        self.assertEqual(self.calls, [("setChatDescription", {"chat_id": "@example", "description": ""})])

    async def test_unpin_all_sends_only_chat_id_and_interprets_boolean(self):
        self.assertIs(await self.bot.unpin_all_chat_messages(42), True)
        self.response["result"] = False
        self.assertIs(await self.bot.unpin_all_chat_messages("@example"), False)
        self.assertEqual(self.calls, [
            ("unpinAllChatMessages", {"chat_id": 42}),
            ("unpinAllChatMessages", {"chat_id": "@example"}),
        ])

    async def test_delete_photo_sends_only_chat_id_without_followup(self):
        self.response["result"] = {"done": True}
        self.assertEqual(await self.bot.delete_chat_photo("@example"), {"done": True})
        self.assertEqual(self.calls, [("deleteChatPhoto", {"chat_id": "@example"})])

    async def test_invalid_types_rejected_before_request(self):
        for invalid_chat in (True, None, 4.5, []):
            with self.subTest(chat_id=invalid_chat), self.assertRaisesRegex(TypeError, "chat_id"):
                await self.bot.delete_chat_photo(invalid_chat)
        with self.assertRaisesRegex(ValueError, "chat_id"):
            await self.bot.unpin_all_chat_messages(" \t")
        with self.assertRaisesRegex(TypeError, "title"):
            await self.bot.set_chat_title(42, None)
        with self.assertRaisesRegex(TypeError, "description"):
            await self.bot.set_chat_description(42, 7)
        with self.assertRaisesRegex(TypeError, "message_id"):
            await self.bot.unpin_all_chat_messages(42, message_id=5)
        self.assertEqual(self.calls, [])

    async def test_invalid_boolean_is_rejected_without_truthy_coercions(self):
        for result in (1, None, "true", {"ok": True}):
            self.response["result"] = result
            with self.subTest(result=result), self.assertRaisesRegex(
                bt.ResponseError, "unpinAllChatMessages did not return a boolean result",
            ):
                await self.bot.unpin_all_chat_messages(-42)
        self.assertEqual(len(self.calls), 4)

    async def test_missing_permission_api_error_is_not_retried(self):
        self.status_code = 403
        self.response = {"ok": False, "error_code": 403, "description": "Synthetic permission denied"}
        with self.assertRaises(bt.APIError) as caught:
            await self.bot.delete_chat_photo(42)
        self.assertEqual(caught.exception.error_code, 403)
        self.assertEqual(self.calls, [("deleteChatPhoto", {"chat_id": 42})])

    async def test_single_unpin_path_still_sends_message_id(self):
        self.assertIs(await self.bot.unpin_chat_message(42, 9), True)
        self.assertEqual(self.calls, [("unpinChatMessage", {"chat_id": 42, "message_id": 9})])

    async def test_chat_lookup_checks_numeric_target_without_string_coercion(self):
        self.response["result"] = {"id": -42, "type": "channel", "title": "Synthetic channel"}
        self.assertEqual((await self.bot.get_chat(-42)).id, -42)
        self.assertEqual((await self.bot.get_chat("@example")).title, "Synthetic channel")
        self.assertEqual((await self.bot.get_chat("-99")).id, -42)
        with self.assertRaisesRegex(bt.ResponseError, "requested chat"):
            await self.bot.get_chat(-99)
        self.assertEqual(self.calls, [
            ("getChat", {"chat_id": -42}),
            ("getChat", {"chat_id": "@example"}),
            ("getChat", {"chat_id": "-99"}),
            ("getChat", {"chat_id": -99}),
        ])

    async def test_chat_lookup_optional_string_fields_keep_raw_payload(self):
        payload = {"id": -42, "type": "channel", "invite_link": "synthetic:private",
                   "linked_chat_id": "-123", "other_field": [0]}
        self.response["result"] = payload
        chat = await self.bot.get_chat(-42)
        self.assertEqual((chat.invite_link, chat.linked_chat_id), ("synthetic:private", "-123"))
        self.assertEqual(chat.raw, payload)
        self.assertNotIn("synthetic:private", repr(chat))

        for fields in ({}, {"invite_link": 3, "linked_chat_id": -123},
                       {"invite_link": True, "linked_chat_id": []}):
            payload = {"id": -42, "type": "channel", **fields}
            self.response["result"] = payload
            with self.subTest(fields=fields):
                chat = await self.bot.get_chat(-42)
                self.assertIsNone(chat.invite_link)
                self.assertIsNone(chat.linked_chat_id)
                self.assertEqual(chat.raw, payload)
        self.assertEqual(await self.bot.call("getChat", chat_id=-42), payload)

    async def test_chat_lookups_reject_invalid_targets_without_request(self):
        for chat_id in (True, False, 4.0, None, [], "", " \t"):
            error = ValueError if isinstance(chat_id, str) else TypeError
            with self.subTest(chat_id=chat_id):
                with self.assertRaisesRegex(error, "chat_id"):
                    await self.bot.get_chat(chat_id)
                with self.assertRaisesRegex(error, "chat_id"):
                    await self.bot.get_chat_member(chat_id, 1)
        for user_id in (True, False, 1.0, "1", None, []):
            with self.subTest(user_id=user_id), self.assertRaisesRegex(TypeError, "user_id"):
                await self.bot.get_chat_member(-42, user_id)
        self.assertEqual(self.calls, [])

    async def test_member_lookup_checks_exact_user_without_coercion(self):
        self.response["result"] = {"status": "member", "user": {"id": 1, "first_name": "Synthetic"}}
        self.assertEqual((await self.bot.get_chat_member("@example", 1)).user.id, 1)
        with self.assertRaisesRegex(bt.ResponseError, "requested user"):
            await self.bot.get_chat_member(-42, 2)
        self.response["result"]["user"]["id"] = True
        with self.assertRaisesRegex(bt.ResponseError, "valid member user"):
            await self.bot.get_chat_member(-42, 1)
        self.assertEqual(self.calls, [
            ("getChatMember", {"chat_id": "@example", "user_id": 1}),
            ("getChatMember", {"chat_id": -42, "user_id": 2}),
            ("getChatMember", {"chat_id": -42, "user_id": 1}),
        ])
