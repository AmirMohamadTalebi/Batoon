"""Deferred offline promotion fixtures for explicit platform rights."""
import json
import unittest

import httpx
import batoon as bt


_EXTRA_RIGHTS = ("is_anonymous", "can_manage_chat", "can_promote_members", "can_post_stories",
                 "can_edit_stories", "can_delete_stories", "can_pin_messages", "can_manage_topics",
                 "can_manage_direct_messages", "can_manage_tags", "can_send_welcome_messages")


class TelegramAdminRightsTests(unittest.IsolatedAsyncioTestCase):
    async def test_promotion_sends_only_explicit_permissions_and_preserves_bale(self):
        requests = []

        def fake_api(request):
            requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                             json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        rights = {key: index % 2 == 0 for index, key in enumerate(_EXTRA_RIGHTS)}
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            self.assertTrue(await bale.promote_chat_member(-42, 8, can_invite_users=True))
            self.assertTrue(await telegram.promote_chat_member(-42, 8, can_restrict_members=False,
                                                                can_invite_users=True, can_manage_topics=None))
            self.assertTrue(await telegram.promote_chat_member(-42, 8, can_restrict_members=True, **rights))
            self.assertTrue(await telegram.promote_chat_member(-42, 8, can_restrict_members=False))
            # Raw escape hatch preserves exact caller payload, no typed inference.
            self.assertTrue(await telegram.call("promoteChatMember", chat_id=-42, user_id=8,
                                                can_change_info=True))
        self.assertEqual(requests, [
            ("tapi.bale.ai", "promoteChatMember", {"chat_id": -42, "user_id": 8, "can_invite_users": True}),
            ("api.telegram.org", "promoteChatMember", {"chat_id": -42, "user_id": 8,
                                                    "can_restrict_members": False, "can_invite_users": True}),
            ("api.telegram.org", "promoteChatMember", {"chat_id": -42, "user_id": 8,
                                                    "can_restrict_members": True, **rights}),
            ("api.telegram.org", "promoteChatMember", {"chat_id": -42, "user_id": 8,
                                                    "can_restrict_members": False}),
            ("api.telegram.org", "promoteChatMember", {"chat_id": -42, "user_id": 8, "can_change_info": True}),
        ])

    async def test_strict_telegram_opt_in_and_explicit_restriction_decision_before_io(self):
        def forbidden(request):
            self.fail("Invalid member promotion must not reach network")

        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for key in _EXTRA_RIGHTS:
                for value in (True, False):
                    with self.assertRaisesRegex(ValueError, "only for Telegram"):
                        await bale.promote_chat_member(-42, 8, can_invite_users=True, **{key: value})
                with self.assertRaisesRegex(TypeError, "booleans"):
                    await telegram.promote_chat_member(-42, 8, can_restrict_members=False, **{key: 1})
            for flags in ({}, {"can_change_info": True}, {"can_manage_chat": False},
                          {"can_manage_chat": True, "can_restrict_members": None}):
                with self.assertRaisesRegex(ValueError, "explicit can_restrict_members"):
                    await telegram.promote_chat_member(-42, 8, **flags)
            for value in (1, 0, "true"):
                with self.assertRaises(TypeError):
                    await telegram.promote_chat_member(-42, 8, can_restrict_members=value)
            with self.assertRaises(TypeError):
                await telegram.promote_chat_member(True, 8, can_restrict_members=False)
            with self.assertRaises(TypeError):
                await telegram.promote_chat_member(-42, "8", can_restrict_members=False)
