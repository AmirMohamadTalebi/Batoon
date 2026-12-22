"""Check member-management requests with synthetic IDs and a fake HTTP endpoint only."""
import json
import unittest

import httpx

import batoon as bt


class MemberManagementTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_wire_for_ban_and_safe_default_unban(self):
        seen = []
        def transport(request):
            seen.append((request.url.path.split("/")[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            self.assertIs(await bot.ban_chat_member(-2, 72), True)
            self.assertIs(await bot.unban_chat_member("@demo", 72), True)
            self.assertIs(await bot.unban_chat_member(-2, 72, only_if_banned=False), True)
        self.assertEqual(seen, [
            ("banChatMember", {"chat_id": -2, "user_id": 72}),
            ("unbanChatMember", {"chat_id": "@demo", "user_id": 72, "only_if_banned": True}),
            ("unbanChatMember", {"chat_id": -2, "user_id": 72, "only_if_banned": False}),
        ])

    async def test_promote_sends_only_explicit_flags_including_false(self):
        seen = []
        def transport(request):
            self.assertTrue(request.url.path.endswith("/promoteChatMember"))
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": True})
        flags = dict.fromkeys(("can_change_info", "can_post_messages", "can_edit_messages", "can_delete_messages",
                               "can_manage_video_chats", "can_invite_users", "can_restrict_members"), False)
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            self.assertIs(await bot.promote_chat_member(-2, 72, can_delete_messages=False,
                                                        can_invite_users=True, can_change_info=None), True)
            self.assertIs(await bot.promote_chat_member(-2, 72, **flags), True)
        self.assertEqual(seen, [
            {"chat_id": -2, "user_id": 72, "can_delete_messages": False, "can_invite_users": True},
            {"chat_id": -2, "user_id": 72, **flags},
        ])

    async def test_invalid_arguments_never_reach_bale(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda req: self.fail("must not send an invalid request"))) as http:
            bot = bt.Bot("TEST", http_client=http)
            for call, error in ((bot.ban_chat_member(" ", 72), ValueError),
                                (bot.ban_chat_member(True, 72), TypeError),
                                (bot.unban_chat_member(-2, "72"), TypeError),
                                (bot.unban_chat_member(-2, 72, only_if_banned=None), TypeError),
                                (bot.promote_chat_member(-2, 72), ValueError),
                                (bot.promote_chat_member(-2, 72, can_post_messages=1), TypeError)):
                with self.assertRaises(error):
                    await call

    async def test_errors_are_propagated_without_preflight_or_retry(self):
        for method in ("ban_chat_member", "unban_chat_member", "promote_chat_member"):
            for status, result, error in ((403, {"ok": False, "error_code": 403, "description": "denied TEST"},
                                          bt.APIError), (200, {"ok": True, "result": 1}, bt.ResponseError)):
                seen = []
                def transport(request):
                    seen.append(request.url.path.rsplit("/", 1)[-1])
                    return httpx.Response(status, json=result)
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                    bot = bt.Bot("TEST", http_client=http)
                    kw = {"can_invite_users": True} if method == "promote_chat_member" else {}
                    with self.subTest(method=method, status=status), self.assertRaises(error) as raised:
                        await getattr(bot, method)(-2, 72, **kw)
                    self.assertEqual(len(seen), 1)
                    if error is bt.APIError:
                        self.assertEqual(raised.exception.status_code, 403)
                        self.assertNotIn("TEST", raised.exception.description)
