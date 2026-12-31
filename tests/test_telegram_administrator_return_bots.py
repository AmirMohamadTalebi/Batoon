"""Explicit Telegram return_bots option, synthetic read-only provider receipts."""
import json
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx

from test_offline_network import block_external_network


def member(status="administrator", ident=42, *, is_bot=True):
    return {"status": status, "user": {"id": ident, "first_name": "Synthetic", "is_bot": is_bot}}


class TelegramAdministratorReturnBotsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.receipt = [member("creator", 17, is_bot=False), member("administrator", 42)]
        self.status = 200
        self.posts = []

        def transport(req):
            self.posts.append((req.url.host, req.url.path.rsplit("/", 1)[1], json.loads(req.content)))
            if self.status != 200:
                return httpx.Response(self.status, json={"ok": False, "description": "private-marker"})
            return httpx.Response(200, json={"ok": True, "result": self.receipt})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic-token", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("synthetic-token", http_client=self.http)

    async def test_omitted_none_and_explicit_bools_exact_wire_no_filter(self):
        for kwargs, payload in (
            ({}, {"chat_id": -42}),
            ({"return_bots": None}, {"chat_id": -42}),
            ({"return_bots": False}, {"chat_id": -42, "return_bots": False}),
            ({"return_bots": True}, {"chat_id": -42, "return_bots": True}),
        ):
            with self.subTest(kwargs=kwargs):
                before = len(self.posts)
                result = await self.telegram.get_chat_administrators(-42, **kwargs)
                self.assertEqual(self.posts[before:], [("api.telegram.org", "getChatAdministrators", payload)])
                # Return what was reported, not a local filter or guarantee of
                # the server's completeness/current permissions.
                self.assertEqual([m.raw for m in result], self.receipt)
                self.assertEqual([m.user.is_bot for m in result], [False, True])
        self.receipt = []
        self.assertEqual(await self.telegram.get_chat_administrators(-42, return_bots=True), [])
        self.assertEqual(self.posts[-1][2], {"chat_id": -42, "return_bots": True})

    async def test_bale_omitted_wire_unchanged_all_explicit_values_rejected_locally(self):
        for kwargs in ({}, {"return_bots": None}):
            result = await self.bale.get_chat_administrators(-42, **kwargs)
            self.assertEqual([m.raw for m in result], self.receipt)
            self.assertEqual(self.posts[-1], ("tapi.bale.ai", "getChatAdministrators", {"chat_id": -42}))
        before = len(self.posts)
        for value in (False, True):
            with self.assertRaisesRegex(TypeError, "only on Telegram"):
                await self.bale.get_chat_administrators(-42, return_bots=value)
        for bot in (self.bale, self.telegram):
            for invalid in (0, 1, 1.0, "true", [], object()):
                with self.subTest(platform=bot.platform, value=type(invalid).__name__):
                    with self.assertRaisesRegex(TypeError, "boolean or None"):
                        await bot.get_chat_administrators(-42, return_bots=invalid)
        self.assertEqual(len(self.posts), before)

    async def test_bound_whole_chat_topic_not_forwarded_and_native_preflight(self):
        telegram_message = bt.Message.from_dict(self.telegram, {
            "message_id": 8, "chat": {"id": -42, "type": "supergroup"},
            "is_topic_message": True, "message_thread_id": 7,
        })
        for kwargs, payload in (
            ({}, {"chat_id": -42}), ({"return_bots": None}, {"chat_id": -42}),
            ({"return_bots": False}, {"chat_id": -42, "return_bots": False}),
            ({"return_bots": True}, {"chat_id": -42, "return_bots": True}),
        ):
            before = len(self.posts)
            await telegram_message.get_chat_administrators(**kwargs)
            self.assertEqual(self.posts[before:], [("api.telegram.org", "getChatAdministrators", payload)])
        bale_message = bt.Message.from_dict(self.bale, {
            "message_id": 8, "chat": {"id": -42}, "message_thread_id": 7,
        })
        before = len(self.posts)
        for flag in (True, False):
            with self.assertRaisesRegex(TypeError, "only on Telegram"):
                await bale_message.get_chat_administrators(return_bots=flag)
        for message in (telegram_message, bale_message):
            for bad in ("true", 1, []):
                with self.assertRaisesRegex(TypeError, "boolean or None"):
                    await message.get_chat_administrators(return_bots=bad)
        self.assertEqual(len(self.posts), before)

    async def test_bound_old_custom_override_no_new_kw_for_omitted_or_none(self):
        seen = []

        class LegacyBot(bt.Bot):
            async def get_chat_administrators(self, chat_id):
                seen.append((chat_id,))
                return []

        legacy = LegacyBot("synthetic-token", http_client=self.http, platform="telegram")
        msg = bt.Message.from_dict(legacy, {"message_id": 8, "chat": {"id": 42, "type": "private"}})
        self.assertEqual(await msg.get_chat_administrators(), [])
        self.assertEqual(await msg.get_chat_administrators(return_bots=None), [])
        self.assertEqual(seen, [(42,), (42,)])
        # Structural adapters still use the existing omitted invocation, not a
        # new keyword with None. Explicit Telegram option requires a platform.
        adapter = AsyncMock(spec=bt.Bot)
        adapter.get_chat_administrators.return_value = []
        bound = bt.Message(8, bt.Chat(42), None, {}, adapter)
        await bound.get_chat_administrators()
        await bound.get_chat_administrators(return_bots=None)
        self.assertEqual([call.args for call in adapter.get_chat_administrators.await_args_list], [(42,), (42,)])
        self.assertTrue(all(call.kwargs == {} for call in adapter.get_chat_administrators.await_args_list))
        with self.assertRaisesRegex(TypeError, "only on Telegram"):
            await bound.get_chat_administrators(return_bots=False)
        self.assertEqual(adapter.get_chat_administrators.await_count, 2)
        self.assertEqual(self.posts, [])

    async def test_bound_custom_telegram_override_gets_explicit_bools_only(self):
        calls = []

        class Adapter(bt.Bot):
            async def get_chat_administrators(self, chat_id, **kwargs):
                calls.append((chat_id, kwargs))
                return []

        bot = Adapter("synthetic-token", http_client=self.http, platform="telegram")
        msg = bt.Message.from_dict(bot, {"message_id": 8, "chat": {"id": 42, "type": "private"}})
        for flag in (None, True, False):
            await msg.get_chat_administrators(return_bots=flag)
        self.assertEqual(calls, [(42, {}), (42, {"return_bots": True}), (42, {"return_bots": False})])
        self.assertEqual(self.posts, [])

    async def test_native_role_correction_and_raw_seam_preserved_for_explicit_option(self):
        self.receipt = [member(status="member")]
        for flag in (False, True):
            before = len(self.posts)
            with self.assertRaisesRegex(bt.ResponseError, "non-administrator role"):
                await self.telegram.get_chat_administrators(-42, return_bots=flag)
            self.assertEqual(self.posts[before:], [
                ("api.telegram.org", "getChatAdministrators", {"chat_id": -42, "return_bots": flag}),
            ])
            raw = await self.telegram.call("getChatAdministrators", chat_id=-42, return_bots=flag)
            self.assertEqual(raw, self.receipt)
            self.assertEqual(self.posts[-1][2], {"chat_id": -42, "return_bots": flag})
        # Raw Bale call remains the caller's explicitly unvalidated seam,
        # not a claim that Bale implements the option.
        raw = await self.bale.call("getChatAdministrators", chat_id=-42, return_bots=True)
        self.assertEqual(raw, self.receipt)
        self.assertEqual(self.posts[-1], ("tapi.bale.ai", "getChatAdministrators", {"chat_id": -42, "return_bots": True}))

    async def test_explicit_flag_keeps_one_shot_custom_admin_adapter_legacy(self):
        calls = []

        async def once(method, params):
            calls.append((method, params))
            del self.telegram._private_request
            return [member(status="member")]

        self.telegram._private_request = once
        result = await self.telegram.get_chat_administrators(-42, return_bots=True)
        self.assertEqual(result[0].status, "member")
        self.assertEqual(calls, [("getChatAdministrators", {"chat_id": -42, "return_bots": True})])
        self.assertEqual(self.posts, [])
        self.receipt = [member(status="member")]
        with self.assertRaisesRegex(bt.ResponseError, "non-administrator role"):
            await self.telegram.get_chat_administrators(-42, return_bots=True)
        self.assertEqual(self.posts, [("api.telegram.org", "getChatAdministrators", {"chat_id": -42, "return_bots": True})])

    async def test_typed_option_api_error_once_and_no_private_echo(self):
        self.status = 400
        with self.assertRaises(bt.APIError) as caught:
            await self.telegram.get_chat_administrators(-42, return_bots=True)
        self.assertEqual(self.posts, [("api.telegram.org", "getChatAdministrators", {"chat_id": -42, "return_bots": True})])
        self.assertNotIn("private-marker", str(caught.exception))
        self.assertNotIn("synthetic-token", repr(caught.exception))
