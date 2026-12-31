"""Offline read-only snapshot of Telegram's reported default group permissions."""
from dataclasses import asdict, fields, FrozenInstanceError
import json
import unittest
from unittest.mock import patch

import httpx

import batoon as bt
from batoon.client import _TELEGRAM_CHAT_PERMISSION_FIELDS
from test_offline_network import block_external_network


BASE = {"id": -42, "type": "supergroup", "title": "Synthetic Group"}
FLAGS = (
    "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
    "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
    "can_send_other_messages", "can_add_web_page_previews", "can_react_to_messages",
    "can_edit_tag", "can_change_info", "can_invite_users", "can_pin_messages", "can_manage_topics",
)


class TelegramChatDefaultPermissionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = BASE
        self.status = 200

        def serve(request):
            self.calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            if self.status != 200:
                return httpx.Response(self.status, json={
                    "ok": False, "description": "SYNTHETIC-PRIVATE",
                    "parameters": {"retry_after": 7},
                })
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_exact_all_documented_fields_one_getchat_and_immutable_detached_snapshot(self):
        self.assertEqual(set(FLAGS), _TELEGRAM_CHAT_PERMISSION_FIELDS)
        self.assertEqual(tuple(f.name for f in fields(bt.TelegramChatDefaultPermissions)), FLAGS)
        raw = {name: index % 2 == 0 for index, name in enumerate(FLAGS)}
        self.result = {**BASE, "permissions": {**raw, "future_private_marker": "SYNTHETIC-PRIVATE"}}
        snapshot = await self.telegram.get_chat_default_permissions(-42)
        self.assertIs(type(snapshot), bt.TelegramChatDefaultPermissions)
        self.assertEqual(asdict(snapshot), raw)
        self.assertEqual(self.calls, [("api.telegram.org", "getChat", {"chat_id": -42})])
        self.assertNotIn("SYNTHETIC-PRIVATE", repr(snapshot))
        self.assertFalse(hasattr(snapshot, "raw"))
        with self.assertRaises(FrozenInstanceError):
            snapshot.can_send_messages = False
        self.result["permissions"]["can_send_messages"] = False
        self.assertIs(snapshot.can_send_messages, True)
        self.assertIsNotNone(hash(snapshot))

    async def test_unknown_fields_do_not_imply_other_rights(self):
        self.result = {**BASE, "permissions": {
            "can_send_messages": True, "can_pin_messages": False,
            "can_send_photos": 1, "can_send_videos": "true", "can_send_audios": None,
            "can_send_documents": [], "unknown": False,
        }}
        snapshot = await self.telegram.get_chat_default_permissions("@synthetic_group")
        self.assertEqual(snapshot, bt.TelegramChatDefaultPermissions(
            can_send_messages=True, can_pin_messages=False,
        ))
        # Telegram may define defaults for these rights. Batoon reports only
        # explicitly supplied values, never substitutes the implied defaults.
        self.assertIsNone(snapshot.can_react_to_messages)
        self.assertIsNone(snapshot.can_edit_tag)
        self.assertIsNone(snapshot.can_manage_topics)
        self.assertEqual(self.calls, [("api.telegram.org", "getChat", {"chat_id": "@synthetic_group"})])
        self.assertEqual(await self.telegram.get_chat_default_permissions("-00042"), snapshot)
        self.assertEqual(self.calls[-1], ("api.telegram.org", "getChat", {"chat_id": "-00042"}))

    async def test_missing_malformed_and_empty_whole_permission_object(self):
        self.assertIsNone(await self.telegram.get_chat_default_permissions(-42))
        for invalid in (None, False, True, 0, "{}", [], [True]):
            self.result = {**BASE, "permissions": invalid}
            self.assertIsNone(await self.telegram.get_chat_default_permissions(-42))
        for empty in ({}, {"unknown_future": True}, {"can_send_messages": 0}):
            self.result = {**BASE, "permissions": empty}
            self.assertEqual(await self.telegram.get_chat_default_permissions(-42),
                             bt.TelegramChatDefaultPermissions())
        self.assertEqual(len(self.calls), 11)

    async def test_group_scope_non_group_reports_unknown_and_bale_local_reject(self):
        for chat_type in ("group", "supergroup", "channel", "private"):
            self.result = {**BASE, "type": chat_type, "permissions": {"can_send_messages": True}}
            result = await self.telegram.get_chat_default_permissions(-42)
            if chat_type in ("group", "supergroup"):
                self.assertEqual(result, bt.TelegramChatDefaultPermissions(can_send_messages=True))
            else:
                self.assertIsNone(result)
        before = len(self.calls)
        for target in (-42, "@synthetic_group", False):
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await self.bale.get_chat_default_permissions(target)
        self.assertEqual(len(self.calls), before)

    async def test_existing_get_chat_validation_and_failure_unchanged_no_replay(self):
        for target in (True, 0, "  ", "+42", 2**52):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.get_chat_default_permissions(target)
        self.assertEqual(self.calls, [])
        self.result = {**BASE, "id": -43, "permissions": {"can_send_photos": True}}
        with self.assertRaises(bt.ResponseError):
            await self.telegram.get_chat_default_permissions(-42)
        self.status = 429
        with self.assertRaises(bt.APIError) as caught:
            await self.telegram.get_chat_default_permissions(-42)
        self.assertEqual(caught.exception.retry_after, 7)
        self.assertNotIn("SYNTHETIC-PRIVATE", str(caught.exception))
        self.assertEqual(len(self.calls), 2)

    async def test_existing_chat_serialization_and_explicit_adapter_delegation(self):
        raw = {**BASE, "permissions": {"can_send_photos": False}}
        info = bt.ChatFullInfo.from_dict(raw)
        before = asdict(info)
        with patch.object(self.telegram, "get_chat", return_value=info) as get:
            snapshot = await self.telegram.get_chat_default_permissions(-42)
            self.assertEqual(snapshot, bt.TelegramChatDefaultPermissions(can_send_photos=False))
            get.assert_awaited_once_with(-42)
        self.assertEqual(asdict(info), before)
        self.assertIs(info.raw, raw)
        self.assertNotIn("permissions", before)
        raw["permissions"]["can_send_photos"] = True
        self.assertIs(snapshot.can_send_photos, False)
        with patch.object(self.telegram, "get_chat", return_value=object()) as get:
            self.assertIsNone(await self.telegram.get_chat_default_permissions(-42))
            get.assert_awaited_once_with(-42)
        self.assertEqual(self.calls, [])
