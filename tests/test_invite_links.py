"""Mock-only invite management. Results are synthetic, not a proposed Bale schema."""
import json
import unittest

import httpx

import batoon as bt


class InviteTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_request_per_explicit_action_and_unmodified_result(self):
        old = "synthetic:opaque-invite"
        raw = [{"unknown": [1, None]}, "synthetic replacement", ["future", False]]
        seen = []
        def transport(req):
            seen.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
            return httpx.Response(200, json={"ok": True, "result": raw[len(seen) - 1]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            self.assertEqual(await bot.create_chat_invite_link(-42), raw[0])
            self.assertEqual(await bot.revoke_chat_invite_link("@target", old), raw[1])
            self.assertEqual(await bot.export_chat_invite_link(-42), raw[2])
        self.assertEqual(seen, [("createChatInviteLink", {"chat_id": -42}),
                                ("revokeChatInviteLink", {"chat_id": "@target", "invite_link": old}),
                                ("exportChatInviteLink", {"chat_id": -42})])

    async def test_get_chat_does_not_manage_links_and_repr_omits_private_link(self):
        seen = []
        def transport(req):
            seen.append(req.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"ok": True, "result": {"id": -42, "type": "group",
                                  **({"invite_link": "synthetic:secret"} if len(seen) == 1 else {})}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            chat = await bot.get_chat(-42)
            self.assertEqual(chat.invite_link, "synthetic:secret")
            self.assertEqual(chat.raw["invite_link"], chat.invite_link)
            self.assertNotIn("synthetic:secret", repr(chat))
            self.assertIsNone((await bot.get_chat(-42)).invite_link)
        self.assertEqual(seen, ["getChat", "getChat"])

    async def test_bad_input_rejected_without_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected request"))) as http:
            bot = bt.Bot("TEST", http_client=http)
            for call, error in ((bot.create_chat_invite_link(True), TypeError),
                                (bot.export_chat_invite_link(" "), ValueError),
                                (bot.revoke_chat_invite_link(-42, ""), ValueError),
                                (bot.revoke_chat_invite_link(-42, None), TypeError)):
                with self.assertRaises(error):
                    await call

    async def test_denial_hides_all_echoed_links_and_does_not_retry(self):
        seen = []
        secret = "synthetic:server-only-private-link"
        def transport(req):
            seen.append(req.url.path.rsplit("/", 1)[-1])
            return httpx.Response(403, json={"ok": False, "error_code": 999, "description": secret,
                                            "parameters": {"retry_after": 9}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for action in (bot.create_chat_invite_link(-42), bot.revoke_chat_invite_link(-42, "synthetic:old"),
                           bot.export_chat_invite_link(-42)):
                with self.assertRaises(bt.APIError) as ctx:
                    await action
                e = ctx.exception
                self.assertEqual((e.status_code, e.error_code, e.retry_after), (403, 999, 9))
                self.assertNotIn(secret, str(e))
                self.assertNotIn(secret, repr(e))
                self.assertNotIn(secret, e.description)
        self.assertEqual(seen, ["createChatInviteLink", "revokeChatInviteLink", "exportChatInviteLink"])
