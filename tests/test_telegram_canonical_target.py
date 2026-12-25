"""Deferred canonical target validation across typed and raw extension paths."""
import json
from pathlib import Path
import tempfile
import unittest

import httpx

import batoon as bt


class TelegramCanonicalTargetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.received_id = -42

        def transport(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((operation, json.loads(request.content), request.url.host))
            result = {"message_id": 8, "chat": {"id": self.received_id}}
            if operation == "getChat":
                result = {"id": self.received_id, "type": "supergroup"}
            elif operation in ("deleteMessage", "promoteChatMember", "setChatTitle"):
                result = True
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_invalid_native_typed_targets_never_reach_network_or_file_open(self):
        class HostileString(str):
            def strip(self):
                raise AssertionError("native target validation must not call subclass hooks")

        invalid = (False, 0, "0", "-00", "+42", " 42", "42 ", "chat", "private-value",
                   "@", "@a-b", "１２", 2**52, -2**52, str(2**52), "0" * 65 + "1", HostileString("42"))
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.jpg"
            for target in invalid:
                methods = (
                    (self.telegram.send_text, (target, "hello"), {}),
                    (self.telegram.send_photo, (target, missing), {}),
                    (self.telegram.get_chat, (target,), {}),
                    (self.telegram.send_media_group, (target, []), {}),
                    (self.telegram.send_location, (target, 1.0, 2.0), {}),
                    (self.telegram.send_contact, (target, "1234", "A"), {}),
                    (self.telegram.forward_message, (-42, target, 8), {}),
                    (self.telegram.copy_message, (target, -42, 8), {}),
                    (self.telegram.delete_message, (target, 8), {}),
                    (self.telegram.set_chat_title, (target, "name"), {}),
                    (self.telegram.promote_chat_member, (target, 7), {"can_restrict_members": False}),
                    (self.telegram.create_forum_topic, (target, "topic"), {}),
                    (self.telegram.create_chat_invite_link, (target,), {}),
                )
                for method, args, kwargs in methods:
                    with self.assertRaises((ValueError, TypeError)) as caught:
                        await method(*args, **kwargs)
                    self.assertNotIn("private-value", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_valid_decimal_spelling_preserved_and_numeric_mismatch_rejected(self):
        result = await self.telegram.send_text("-00042", "hello")
        self.assertEqual(result.chat.id, -42)
        self.assertEqual(self.calls[-1][1]["chat_id"], "-00042")
        await self.telegram.get_chat("@example")
        await self.telegram.get_chat("-00042")
        self.received_id = -43
        with self.assertRaisesRegex(bt.ResponseError, "destination"):
            await self.telegram.send_text("-00042", "hello")
        self.received_id = 0
        with self.assertRaisesRegex(bt.ResponseError, "destination"):
            await self.telegram.send_text("@example", "hello")
        self.assertEqual(len(self.calls), 5)

    async def test_native_raw_methods_and_bale_arbitrary_string_preserved(self):
        await self.telegram.send_message("private-value", "hello")
        await self.telegram.call("sendMessage", chat_id="private-value", text="hello")
        result = await self.bale.send_text("private-value", "hello")
        self.assertEqual(result.chat.id, -42)
        self.assertEqual([(host, sent["chat_id"]) for _, sent, host in self.calls], [
            ("api.telegram.org", "private-value"),
            ("api.telegram.org", "private-value"),
            ("tapi.bale.ai", "private-value"),
        ])

    async def test_member_admin_raw_extension_preflight_rejects_bad_native_user_id(self):
        for user_id in (0, -1, 2**52, True):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.promote_chat_member(-42, user_id, can_restrict_members=False)
        self.assertEqual(self.calls, [])
