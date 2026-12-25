"""Deferred offline coverage of the experimental Telegram transport."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class TelegramPreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_and_explicit_platform_use_independent_hosts_and_variables(self):
        requests = []

        def fake_api(request):
            requests.append((request.url.scheme, request.url.host, request.url.path))
            return httpx.Response(200, json={"ok": True, "result": {"id": 7}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            with patch.dict(os.environ, {
                "BALE_BOT_TOKEN": "BALE_SYNTHETIC",
                "TELEGRAM_BOT_TOKEN": "10:TG_SYNTHETIC",
                "TG_PREVIEW_TOKEN": "11:TG_SYNTHETIC",
            }, clear=True):
                await bt.Bot.from_env(http_client=http).get_me()
                await bt.Bot.from_env(http_client=http, platform="telegram").get_me()
                await bt.App.from_env("TG_PREVIEW_TOKEN", http_client=http, platform="telegram").bot.get_me()

        self.assertEqual(requests, [
            ("https", "tapi.bale.ai", "/botBALE_SYNTHETIC/getMe"),
            ("https", "api.telegram.org", "/bot10:TG_SYNTHETIC/getMe"),
            ("https", "api.telegram.org", "/bot11:TG_SYNTHETIC/getMe"),
        ])

    def test_bad_platform_crossed_variables_and_missing_token_never_create_client(self):
        with patch.dict(os.environ, {"BALE_BOT_TOKEN": "SYNTHETIC_ONLY"}, clear=True):
            with patch("batoon.client.httpx.AsyncClient") as client:
                for platform in ("https://api.telegram.org", "TELEGRAM", object()):
                    with self.subTest(platform=platform):
                        with self.assertRaisesRegex(ValueError, "Bot platform"):
                            bt.Bot("SYNTHETIC_ONLY", platform=platform)
                for factory in (bt.Bot.from_env, bt.App.from_env):
                    with patch("batoon.client.os.environ.get") as lookup:
                        for platform in ("bale", "telegram"):
                            with self.assertRaisesRegex(ValueError, "environment variable name"):
                                factory(None, platform=platform)
                        lookup.assert_not_called()
                    with self.assertRaisesRegex(ValueError, "other bot platform"):
                        factory("bale_bot_token", platform="telegram")
                    with self.assertRaisesRegex(ValueError, "other bot platform"):
                        factory("TELEGRAM_BOT_TOKEN")
                    with self.assertRaisesRegex(ValueError, "TELEGRAM_BOT_TOKEN"):
                        factory(platform="telegram")
                client.assert_not_called()

    async def test_explicit_telegram_default_subclass_call_keeps_existing_bale_signature(self):
        class ExistingBot(bt.Bot):
            def __init__(self, token, *, http_client=None):
                super().__init__(token, http_client=http_client)

        def fake_bale(request):
            self.assertEqual(request.url.host, "tapi.bale.ai")
            return httpx.Response(200, json={"ok": True, "result": {"id": 7}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale), trust_env=False) as http:
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "SYNTHETIC_ONLY"}, clear=True):
                bot = ExistingBot.from_env(http_client=http, platform="bale")
                self.assertIsInstance(bot, ExistingBot)
                self.assertEqual(await bot.get_me(), {"id": 7})

    async def test_telegram_update_routes_to_existing_command_and_typed_send(self):
        posts = []

        def fake_api(request):
            self.assertEqual(request.url.host, "api.telegram.org")
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            posts.append((method, body))
            if method == "getUpdates":
                result = [{"update_id": 8, "message": {
                    "message_id": 34, "chat": {"id": 42, "type": "private"}, "text": "/start",
                }}]
            elif method == "sendMessage":
                result = {"message_id": 35, "chat": {"id": 42, "type": "private"}, "text": body["text"]}
            else:
                self.fail(f"Unexpected method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            app = bt.App(bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram"))

            @app.command("start")
            async def start(message):
                sent = await app.bot.send_text(message.chat.id, "سلام!")
                self.assertEqual(sent.message_id, 35)

            update, = await app.bot.get_updates(timeout=0)
            await app.dispatch(update, username="PreviewBot")

        self.assertEqual(posts, [("getUpdates", {"timeout": 0}), ("sendMessage", {"chat_id": 42, "text": "سلام!"})])

    async def test_typed_member_count_uses_provider_specific_name_only(self):
        requests = []
        response = {"count": 5}

        def fake_api(request):
            requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                             json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": response["count"]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for bot, host, method in ((bale, "tapi.bale.ai", "getChatMembersCount"),
                                      (telegram, "api.telegram.org", "getChatMemberCount")):
                response["count"] = 5
                self.assertEqual(await bot.get_chat_members_count(-42), 5)
                for invalid in (True, -1, "5"):
                    response["count"] = invalid
                    with self.assertRaisesRegex(bt.ResponseError, method):
                        await bot.get_chat_members_count(-42)
                expected = [(host, method, {"chat_id": -42})] * 4
                self.assertEqual(requests[-4:], expected)
                before = len(requests)
                with self.assertRaises(TypeError):
                    await bot.get_chat_members_count(False)
                self.assertEqual(len(requests), before)
            response["count"] = 2
            # The raw escape hatch retains the caller's exact wire spelling.
            self.assertEqual(await telegram.call("getChatMembersCount", chat_id=-42), 2)
            self.assertEqual(requests[-1], ("api.telegram.org", "getChatMembersCount", {"chat_id": -42}))
        self.assertEqual(len(requests), 9)

    async def test_file_uses_fixed_telegram_host_and_neither_call_nor_download_follows_redirects(self):
        requests = []
        response_kind = {"file": "success"}

        def fake_api(request):
            requests.append((request.method, request.url.host, request.url.path))
            if request.url.path.endswith("/getFile"):
                return httpx.Response(200, json={"ok": True, "result": {"file_path": "photos/x.jpg"}})
            if request.method == "GET" and response_kind["file"] == "success":
                return httpx.Response(200, content=b"demo")
            return httpx.Response(307, headers={"Location": "https://tapi.bale.ai/never-follow"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False,
                                     follow_redirects=True) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            with TemporaryDirectory() as directory:
                dest = Path(directory) / "x.jpg"
                await bot.download_file("file-demo", dest)
                self.assertEqual(dest.read_bytes(), b"demo")
                response_kind["file"] = "redirect"
                redirected = Path(directory) / "redirect.jpg"
                with self.assertRaises(bt.BatoonError):
                    await bot.download_file("file-demo", redirected)
                self.assertFalse(redirected.exists())
            with self.assertRaises(bt.ResponseError):
                await bot.call("getMe")
            self.assertTrue(http.follow_redirects)

        self.assertEqual(requests, [
            ("POST", "api.telegram.org", "/bot10:TG_SYNTHETIC/getFile"),
            ("GET", "api.telegram.org", "/file/bot10:TG_SYNTHETIC/photos/x.jpg"),
            ("POST", "api.telegram.org", "/bot10:TG_SYNTHETIC/getFile"),
            ("GET", "api.telegram.org", "/file/bot10:TG_SYNTHETIC/photos/x.jpg"),
            ("POST", "api.telegram.org", "/bot10:TG_SYNTHETIC/getMe"),
        ])

    async def test_optional_telegram_webhook_secret_registration_without_echo_or_redirect(self):
        requests = []
        response = {"mode": "success"}
        endpoint = "https://example.invalid/hooks"
        secret = "PRIVATE_example-009"

        def fake_api(request):
            requests.append((request.url.host, request.url.path.rsplit("/", 1)[-1],
                             json.loads(request.content)))
            if response["mode"] == "error":
                return httpx.Response(400, json={
                    "ok": False, "error_code": 400, "description": "server echo " + secret,
                })
            if response["mode"] == "redirect":
                return httpx.Response(307, headers={"Location": "https://tapi.bale.ai/never-follow"})
            return httpx.Response(200, json={"ok": True, "result": True})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False,
                                     follow_redirects=True) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            self.assertTrue(await bale.set_webhook(endpoint))
            self.assertTrue(await telegram.set_webhook(endpoint))
            self.assertTrue(await telegram.set_webhook(endpoint, secret_token=secret))
            self.assertTrue(await telegram.set_webhook(endpoint, secret_token="a"))
            self.assertTrue(await telegram.set_webhook(endpoint, secret_token="a" * 256))
            self.assertTrue(await telegram.set_webhook(""))
            self.assertEqual(requests, [
                ("tapi.bale.ai", "setWebhook", {"url": endpoint}),
                ("api.telegram.org", "setWebhook", {"url": endpoint}),
                ("api.telegram.org", "setWebhook", {"url": endpoint, "secret_token": secret}),
                ("api.telegram.org", "setWebhook", {"url": endpoint, "secret_token": "a"}),
                ("api.telegram.org", "setWebhook", {"url": endpoint, "secret_token": "a" * 256}),
                ("api.telegram.org", "setWebhook", {"url": ""}),
            ])
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await bale.set_webhook(endpoint, secret_token=secret)
            with self.assertRaisesRegex(ValueError, "nonempty endpoint"):
                await telegram.set_webhook("", secret_token=secret)

            class CustomStr(str):
                pass

            for invalid in ("", "b" * 257, " PRIVATE", "PRIVATE!", "PRIVATE\n", "PRIVATEé", "PRIVATE\ud800",
                            CustomStr("PRIVATE"), 42, True):
                with self.subTest(value_type=type(invalid)):
                    with self.assertRaises((ValueError, TypeError)) as caught:
                        await telegram.set_webhook(endpoint, secret_token=invalid)
                    self.assertNotIn("PRIVATE", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
            self.assertEqual(len(requests), 6)

            response["mode"] = "error"
            with self.assertRaises(bt.APIError) as failed:
                await telegram.set_webhook(endpoint, secret_token=secret)
            self.assertNotIn(secret, str(failed.exception))
            self.assertNotIn(secret, failed.exception.description)
            self.assertIsNone(failed.exception.__context__)
            response["mode"] = "redirect"
            with self.assertRaisesRegex(bt.ResponseError, "307") as redirected:
                await telegram.set_webhook(endpoint, secret_token=secret)
            self.assertNotIn(secret, str(redirected.exception))
            self.assertTrue(http.follow_redirects)
            self.assertEqual(len(requests), 8)
            self.assertEqual(requests[-1], ("api.telegram.org", "setWebhook", {
                "url": endpoint, "secret_token": secret,
            }))

    async def test_webhook_ports_follow_platform_for_registration_status_and_polling(self):
        requests = []
        current = {"url": ""}

        def fake_api(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            requests.append((request.url.host, operation, json.loads(request.content)))
            if operation == "setWebhook":
                return httpx.Response(200, json={"ok": True, "result": True})
            if operation == "getWebhookInfo":
                return httpx.Response(200, json={"ok": True, "result": {"url": current["url"]}})
            self.fail("An active or malformed webhook must not reach getMe or getUpdates.")

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            for endpoint in ("https://example.invalid/hooks", "https://example.invalid:443/hooks",
                             "https://example.invalid:88/hooks", "https://example.invalid:80/hooks",
                             "https://example.invalid:8443/hooks"):
                current["url"] = endpoint
                self.assertTrue(await telegram.set_webhook(endpoint))
                info = await telegram.get_webhook_info()
                self.assertEqual(info, bt.WebhookInfo(endpoint, platform="telegram"))
                self.assertTrue(info.is_active)
                self.assertTrue(info.check_delivery(endpoint).matches)
                self.assertEqual(info.check_delivery().status, "unexpected_webhook")
                self.assertNotIn(endpoint, repr(info))
                with self.assertRaisesRegex(RuntimeError, "active webhook"):
                    await bt.start_polling(telegram, bt.Router())
                self.assertEqual(requests[-3:], [
                    ("api.telegram.org", "setWebhook", {"url": endpoint}),
                    ("api.telegram.org", "getWebhookInfo", {}),
                    ("api.telegram.org", "getWebhookInfo", {}),
                ])

            for endpoint in ("https://example.invalid:80/hooks", "https://example.invalid:8443/hooks"):
                before = len(requests)
                with self.assertRaisesRegex(ValueError, "443 or 88"):
                    await bale.set_webhook(endpoint)
                self.assertEqual(len(requests), before)
                self.assertEqual(bt.WebhookInfo(endpoint).check_delivery().status, "reported_invalid")
                with self.assertRaises(ValueError):
                    bt.WebhookInfo("").check_delivery(endpoint)
                current["url"] = endpoint
                with self.assertRaises(bt.ResponseError):
                    await bale.get_webhook_info()
                with self.assertRaises(bt.ResponseError):
                    await bt.start_polling(bale, bt.Router())
                self.assertEqual(requests[-2:], [
                    ("tapi.bale.ai", "getWebhookInfo", {}),
                    ("tapi.bale.ai", "getWebhookInfo", {}),
                ])

            for invalid in ("http://example.invalid:80/hooks", "https://example.invalid:81/hooks",
                            "https://user:pw@example.invalid:8443/hooks",
                            "https://example.invalid:8443/hooks#private"):
                before = len(requests)
                with self.assertRaises(ValueError):
                    await telegram.set_webhook(invalid)
                self.assertEqual(len(requests), before)
                self.assertEqual(bt.WebhookInfo(invalid, platform="telegram").check_delivery().status, "reported_invalid")
                current["url"] = invalid
                with self.assertRaises(bt.ResponseError):
                    await telegram.get_webhook_info()
                with self.assertRaises(bt.ResponseError):
                    await bt.start_polling(telegram, bt.Router())
                self.assertEqual(requests[-2:], [
                    ("api.telegram.org", "getWebhookInfo", {}),
                    ("api.telegram.org", "getWebhookInfo", {}),
                ])

            current["url"] = ""
            inactive = await telegram.get_webhook_info()
            self.assertFalse(inactive.is_active)
            self.assertTrue(inactive.check_delivery().matches)
            before = len(requests)
            telegram._platform = "unknown"
            for action in (lambda: telegram.set_webhook(""), telegram.get_webhook_info,
                           lambda: bt.start_polling(telegram, bt.Router())):
                with self.assertRaisesRegex(ValueError, "platform"):
                    await action()
            self.assertEqual(len(requests), before)
        for provider in ("unknown", "Telegram", None, True, 1):
            with self.assertRaisesRegex(ValueError, "platform"):
                bt.WebhookInfo("", platform=provider)

    async def test_webhook_port_legacy_bot_adapter_does_not_read_platform_descriptor(self):
        class LegacyBot(bt.Bot):
            def __init__(self):
                pass

            @property
            def _platform(self):
                raise AssertionError("must not access a custom platform descriptor")

            async def _private_request(self, method, params):
                return {"url": "https://example.invalid:88/hooks"}

        legacy = LegacyBot()
        info = await legacy.get_webhook_info()
        self.assertEqual(info, bt.WebhookInfo("https://example.invalid:88/hooks"))
        self.assertTrue(info.check_delivery(info.url).matches)
        with self.assertRaisesRegex(ValueError, "443 or 88"):
            await legacy.set_webhook("https://example.invalid:8443/hooks")
