"""Deferred offline regressions for explicit Telegram member-permission replacement."""
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


FIELDS = (
    "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
    "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
    "can_send_other_messages", "can_add_web_page_previews", "can_react_to_messages",
    "can_edit_tag", "can_change_info", "can_invite_users", "can_pin_messages", "can_manage_topics",
)
NOW = 1_800_000_000


class TelegramRestrictMemberTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.posts = []
        self.result = True

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=http)

    async def test_complete_replacement_independent_default_and_intentional_expiry(self):
        permissions = dict.fromkeys(FIELDS, False)
        permissions["can_send_messages"] = True
        original = permissions.copy()
        self.assertTrue(await self.telegram.restrict_chat_member(-10042, 7, permissions))
        self.assertEqual(self.posts[-1], ("api.telegram.org", "restrictChatMember", {
            "chat_id": -10042, "user_id": 7, "permissions": original,
            "use_independent_chat_permissions": True,
        }))
        with patch("batoon.client.time", return_value=NOW):
            self.assertTrue(await self.telegram.restrict_chat_member(
                "@example", 7, permissions, until_date=NOW + 3600, use_independent_chat_permissions=False,
            ))
        self.assertEqual(self.posts[-1][2], {"chat_id": "@example", "user_id": 7, "permissions": original,
                                             "until_date": NOW + 3600, "use_independent_chat_permissions": False})
        self.assertEqual(permissions, original)
        all_true = dict.fromkeys(FIELDS, True)
        await self.telegram.restrict_chat_member("-10042", 7, all_true)
        self.assertEqual(self.posts[-1][2]["permissions"], all_true)

    async def test_missing_unknown_malformed_permission_maps_never_send(self):
        full = dict.fromkeys(FIELDS, True)
        partial = full.copy()
        partial.pop("can_edit_tag")
        wrong = partial.copy()
        wrong["can_delete_messages"] = True
        class DictSubclass(dict):
            pass

        for invalid in ({}, partial, wrong, DictSubclass(full), [],
                        {**full, "can_send_messages": 1}, {**full, "can_edit_tag": None},
                        {**partial, 7: False}, {**full, "unknown": False}):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.restrict_chat_member(-10042, 7, invalid)
        for option in (None, 0, 1, "true", []):
            with self.assertRaisesRegex(TypeError, "boolean"):
                await self.telegram.restrict_chat_member(-10042, 7, full,
                                                         use_independent_chat_permissions=option)
        self.assertEqual(self.posts, [])

    async def test_permission_snapshot_rejects_hostile_keys_before_hash_or_equality(self):
        class HostileKey:
            armed = False

            def __hash__(self):
                if self.armed:
                    raise AssertionError("custom key must not be hashed")
                return hash("can_edit_tag")

            def __eq__(self, other):
                if self.armed:
                    raise AssertionError("custom key must not be compared")
                return False

        key = HostileKey()
        full = dict.fromkeys(FIELDS, True)
        full.pop("can_edit_tag")
        full[key] = False
        key.armed = True
        with self.assertRaisesRegex(ValueError, "all 16 supported permission flags"):
            await self.telegram.restrict_chat_member(-10042, 7, full)
        self.assertEqual(self.posts, [])

    async def test_target_and_finite_expiry_preflight_prevents_accidental_permanent_restriction(self):
        full = dict.fromkeys(FIELDS, False)
        for chat in (0, True, "", "0", "03", "https://example.invalid", " example ", 2**52):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.restrict_chat_member(chat, 7, full)
        for user in (True, 0, -1, "7", 2**52):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.restrict_chat_member(-10042, user, full)
        with patch("batoon.client.time", return_value=NOW):
            for expiration in (0, -1, True, NOW - 1, NOW + 29, NOW + 59, NOW + 366 * 86400 - 59,
                               NOW + 367 * 86400, NOW + 60.0, str(NOW + 3600), 10**1000):
                with self.assertRaises((ValueError, TypeError)):
                    await self.telegram.restrict_chat_member(-10042, 7, full, until_date=expiration)
            self.assertEqual(self.posts, [])
            for expiration in (NOW + 60, NOW + 366 * 86400 - 60):
                await self.telegram.restrict_chat_member(-10042, 7, full, until_date=expiration)
                self.assertEqual(self.posts[-1][2]["until_date"], expiration)

    async def test_receipt_boolean_only_bale_unchanged_raw_escape(self):
        full = dict.fromkeys(FIELDS, False)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.restrict_chat_member(-10042, 7, full)
        self.assertEqual(self.posts, [])
        self.result = False
        self.assertIs(await self.telegram.restrict_chat_member(-10042, 7, full), False)
        for bad in (1, "true", {}, None):
            self.result = bad
            with self.assertRaises(bt.ResponseError):
                await self.telegram.restrict_chat_member(-10042, 7, full)
        self.assertEqual(len(self.posts), 5)
        self.result = True
        await self.telegram.call("restrictChatMember", chat_id=-10042, user_id=7,
                                 permissions={"can_send_messages": False}, until_date=0)
        self.assertEqual(self.posts[-1][2]["permissions"], {"can_send_messages": False})
        self.assertEqual(self.posts[-1][2]["until_date"], 0)
