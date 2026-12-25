"""Deferred offline regressions for ordinary typed Telegram request/receipt boundaries."""
import json
import unittest
from pathlib import Path

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TelegramTypedContextGuards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.override = {}

        def fake_api(request):
            body = json.loads(request.content)
            method = request.url.path.rsplit("/", 1)[-1]
            self.posts.append((request.url.host, method, body))
            result = {"message_id": 25, "chat": {"id": 42}}
            result.update(self.override)
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    async def test_native_typed_special_kwargs_rejected_before_io_or_file_access(self):
        for method, args in (
            (self.telegram.send_text, (42, "fixture")),
            (self.telegram.send_photo, (42, Path("/never-open"))),
            (self.telegram.send_video, (42, Path("/never-open"))),
            (self.telegram.send_document, (42, Path("/never-open"))),
        ):
            for options in (
                {"business_connection_id": "special"}, {"business_connection_id": None},
                {"guest_query_id": "special"}, {"direct_messages_topic_id": 1},
                {"ephemeral_message_parameters": {"receiver_user_id": 7}},
                {"ephemeral_message_parameters": None}, {"receiver_user_id": 7},
                {"callback_query_id": "special"}, {"reply_parameters": {"ephemeral_message_id": 8}},
                {"reply_parameters": {"ephemeral_message_id": None}},
                {"reply_parameters": '{"ephemeral_message_id":8}'},
            ):
                with self.assertRaisesRegex(ValueError, "business or guest contexts|ephemeral|reply_parameters"):
                    await method(*args, **options)
        self.assertEqual(self.posts, [])

    async def test_special_receipts_for_all_typed_sends_rejected_without_retry(self):
        operations = (
            (self.telegram.send_text, (42, "fixture")), (self.telegram.send_photo, (42, "fixture")),
            (self.telegram.send_video, (42, "fixture")), (self.telegram.send_document, (42, "fixture")),
            (self.telegram.send_audio, (42, "fixture")), (self.telegram.send_voice, (42, "fixture")),
            (self.telegram.send_animation, (42, "fixture")), (self.telegram.send_sticker, (42, "fixture")),
            (self.telegram.send_contact, (42, "000", "Fixture")), (self.telegram.send_location, (42, 0, 0)),
            (self.telegram.forward_message, (42, 43, 12)),
        )
        for fields in ({"business_connection_id": "special"}, {"guest_query_id": None},
                       {"direct_messages_topic": {"topic_id": 7}},
                       {"chat": {"id": 42, "is_direct_messages": True}},
                       {"receiver_user": {"id": 7}}, {"ephemeral_message_id": 8}):
            self.override = fields
            for operation, args in operations:
                with self.assertRaisesRegex(bt.ResponseError, "outside the ordinary chat context"):
                    await operation(*args)
        self.assertEqual(len(self.posts), 6 * len(operations))

    async def test_ordinary_native_reply_parameters_and_raw_provider_escape(self):
        reply = {"message_id": 12, "chat_id": 43}
        for method, args in ((self.telegram.send_text, (42, "fixture")), (self.telegram.send_photo, (42, "fixture"))):
            sent = await method(*args, reply_parameters=reply)
            self.assertEqual(sent.chat_id, 42)
            self.assertEqual(self.posts[-1][2]["reply_parameters"], reply)
        self.assertEqual(reply, {"message_id": 12, "chat_id": 43})
        self.override = {"business_connection_id": "special"}
        raw = await self.telegram.send_message(42, "fixture", business_connection_id="special")
        self.assertEqual(raw["business_connection_id"], "special")
        self.assertEqual(self.posts[-1][2]["business_connection_id"], "special")
        await self.telegram.call("sendPhoto", chat_id=42, photo="fixture",
                                 ephemeral_message_parameters={"receiver_user_id": 7})
        self.assertEqual(self.posts[-1][2]["ephemeral_message_parameters"], {"receiver_user_id": 7})

    async def test_bale_legacy_passthrough_and_reported_metadata_unchanged(self):
        self.override = {"business_connection_id": "fixture"}
        for method, args in ((self.bale.send_text, (42, "fixture")), (self.bale.send_photo, (42, "fixture"))):
            sent = await method(*args, business_connection_id="fixture")
            self.assertEqual(sent.raw["business_connection_id"], "fixture")
            self.assertEqual(self.posts[-1][0], "tapi.bale.ai")
            self.assertEqual(self.posts[-1][2]["business_connection_id"], "fixture")
        for method, args in ((self.bale.send_contact, (42, "000", "Fixture")),
                             (self.bale.send_location, (42, 0, 0)), (self.bale.forward_message, (42, 43, 12))):
            self.assertEqual((await method(*args)).raw["business_connection_id"], "fixture")
