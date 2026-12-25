"""Deferred mock-only phone-number wire compatibility tests."""
import json
import unittest

import httpx

import batoon as bt


class _IntWithHooks(int):
    def __int__(self):
        raise AssertionError("custom conversion invoked")

    def __str__(self):
        raise AssertionError("custom formatting invoked")

    def __le__(self, value):
        raise AssertionError("custom comparison invoked")


class TelegramContactNumberTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []

        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 19, "chat": {"id": 42, "type": "private"},
            }})

        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    async def test_integral_wire_conversion_is_only_for_telegram_typed_method(self):
        for number, expected in ((42, "42"), (_IntWithHooks(42), "42"), ("+0042", "+0042"),
                                 ("00042", "00042")):
            await self.telegram.send_contact(42, number, "Synthetic")
            self.assertEqual(self.posts[-1], ("api.telegram.org", "sendContact", {
                "chat_id": 42, "phone_number": expected, "first_name": "Synthetic",
            }))
        await self.bale.send_contact(42, 42, "Synthetic")
        self.assertEqual(self.posts[-1][2]["phone_number"], 42)
        self.assertIs(type(self.posts[-1][2]["phone_number"]), int)
        await self.telegram.call("sendContact", chat_id=42, phone_number=42, first_name="Synthetic")
        self.assertIs(type(self.posts[-1][2]["phone_number"]), int)

    async def test_invalid_phone_values_fail_before_transport(self):
        for number in (True, None, 1.5):
            with self.assertRaisesRegex(TypeError, "phone_number"):
                await self.telegram.send_contact(42, number, "Synthetic")
        for number in (0, -42, _IntWithHooks(-42), "", " \n"):
            with self.assertRaisesRegex(ValueError, "phone_number"):
                await self.telegram.send_contact(42, number, "Synthetic")
        self.assertEqual(self.posts, [])
