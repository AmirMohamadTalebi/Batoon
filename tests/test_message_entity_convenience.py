"""Synthetic entity extraction and bound, read-only chat lookups."""

import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


def entity(kind, offset, length):
    return {"type": kind, "offset": offset, "length": length}


class EntityConvenienceTests(unittest.TestCase):
    def test_exact_kind_wire_order_unicode_boundaries_and_caption_isolation(self):
        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 9, "chat": {"id": 42}, "text": "😀 @one ب @two", "caption": "🌱 #ok",
               "entities": [entity("mention", 10, 4), entity("broken", 1, 1), entity("mention", 3, 4),
                            entity("bold", 8, 1), entity("future", 14, 0), entity("broken", 13, 2)],
               "caption_entities": [entity("hashtag", 3, 3), entity("invalid", True, 1)]}
        message = bt.Message.from_dict(bot, raw)
        self.assertEqual(message.entity_texts(), ("@two", "@one", "ب", ""))
        self.assertEqual(message.entity_texts("mention"), ("@two", "@one"))
        self.assertEqual(message.entity_texts("MENTION"), ())
        self.assertEqual(message.entity_texts("mention", caption=True), ())
        self.assertEqual(message.entity_types(), ("mention", "bold", "future"))
        self.assertEqual(message.entity_texts("hashtag", caption=True), ("#ok",))
        self.assertEqual(message.entity_types(caption=True), ("hashtag",))
        self.assertIs(message.raw, raw)
        self.assertEqual(message.entities[1], bt.MessageEntity("broken", 1, 1))
        self.assertFalse(bot.mock_calls)

    def test_invalid_entity_kind_is_omitted_but_unknown_valid_kind_is_preserved(self):
        bot = AsyncMock(spec=bt.Bot)
        entries = [entity("   ", 0, 1), entity("bad\ud800", 0, 1),
                   entity("future-kind", 0, 1), entity("mention", 0, 1)]
        raw = {"message_id": 1, "chat": {"id": 42}, "text": "a", "caption": "b",
               "entities": entries, "caption_entities": entries}
        message = bt.Message.from_dict(bot, raw)
        for caption in (False, True):
            self.assertEqual(message.entity_types(caption=caption), ("future-kind", "mention"))
            self.assertEqual(message.entity_texts(caption=caption), ("b" if caption else "a",) * 2)
        self.assertEqual([e.type for e in message.entities], ["future-kind", "mention"])
        self.assertEqual([e.type for e in message.typed_caption_entities], ["future-kind", "mention"])
        self.assertIs(message.raw["entities"], entries)
        self.assertFalse(bot.mock_calls)

    def test_no_guessing_from_plain_text_or_malformed_payload_and_strict_options(self):
        bot = AsyncMock(spec=bt.Bot)
        raw = {"message_id": 1, "chat": {"id": 1}, "text": "@plain", "caption": "\ud800",
               "entities": {"not": "a list"}, "caption_entities": [entity("bold", 0, 1)]}
        message = bt.Message.from_dict(bot, raw)
        self.assertEqual(message.entity_texts(), ())
        self.assertEqual(message.entity_types(caption=True), ())
        with self.assertRaisesRegex(TypeError, "kind"):
            message.entity_texts(True)
        with self.assertRaisesRegex(TypeError, "caption"):
            message.entity_texts(caption=1)
        with self.assertRaisesRegex(TypeError, "caption"):
            message.entity_types(caption="yes")
        self.assertFalse(bot.mock_calls)


class BoundReadOnlyMessageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.fail_lookup = False

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            params = json.loads(request.content)
            self.calls.append((method, params))
            if self.fail_lookup:
                return httpx.Response(403, json={"ok": False, "description": "Synthetic denial"})
            if method == "getChat":
                result = {"id": -42, "type": "group", "title": "آزمون"}
            elif method == "getChatMembersCount":
                result = 5
            elif method == "getChatMember":
                result = {"status": "restricted", "user": {"id": 7, "is_bot": False}, "can_pin_messages": False}
            else:
                self.fail(f"Unexpected API method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_LOOKUPS", http_client=http)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, {"message_id": 9, "chat": {"id": -42}, **fields})

    async def test_only_requested_reads_use_current_chat_and_actual_human_sender(self):
        message = self.message(message_thread_id=12, **{
            "from": {"id": 7, "is_bot": False}, "forward_from": {"id": 77, "is_bot": False},
        })
        self.assertEqual(self.calls, [])
        self.assertEqual((await message.get_chat_info()).title, "آزمون")
        self.assertEqual(await message.get_chat_members_count(), 5)
        member = await message.get_sender_member()
        self.assertEqual(member.user.id, 7)
        self.assertEqual(member.status, "restricted")
        self.assertIs(member.can_pin_messages, False)
        self.assertEqual(self.calls, [
            ("getChat", {"chat_id": -42}),
            ("getChatMembersCount", {"chat_id": -42}),
            ("getChatMember", {"chat_id": -42, "user_id": 7}),
        ])

    async def test_missing_unknown_bot_or_synthetic_sender_never_uses_forwarded_origin(self):
        for fields in (
            {}, {"from": {"id": 7}}, {"from": {"id": 7, "is_bot": True}},
            {"from": {"id": 7, "is_bot": 0}}, {"from": {"id": True, "is_bot": False}},
            {"from": {"id": 7, "is_bot": False}, "sender_chat": {"id": -1}},
        ):
            with self.subTest(fields=fields):
                message = self.message(forward_from={"id": 77, "is_bot": False}, **fields)
                self.assertIsNone(await message.get_sender_member())
        self.assertEqual(self.calls, [])

    async def test_invalid_chat_id_fails_before_network_and_denial_does_not_retry(self):
        for bad in (True, "-42"):
            message = self.message(chat={"id": bad}, **{"from": {"id": 7, "is_bot": False}})
            for method in (message.get_chat_info, message.get_chat_members_count, message.get_sender_member):
                with self.assertRaisesRegex(TypeError, "chat ID"):
                    await method()
        self.assertEqual(self.calls, [])
        self.fail_lookup = True
        with self.assertRaises(bt.APIError) as caught:
            await self.message(**{"from": {"id": 7, "is_bot": False}}).get_sender_member()
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(self.calls, [("getChatMember", {"chat_id": -42, "user_id": 7})])
