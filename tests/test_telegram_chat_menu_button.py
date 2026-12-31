"""Read and explicitly change Telegram menu configuration; all traffic mocked."""
from dataclasses import FrozenInstanceError
import json
import unittest

import httpx
import batoon as bt

from test_offline_network import block_external_network


class ChatMenuButtonModelTests(unittest.TestCase):
    def test_documented_variants_and_fresh_dict(self):
        self.assertEqual(bt.ChatMenuButton.commands().to_dict(), {"type": "commands"})
        self.assertEqual(bt.ChatMenuButton.default().to_dict(), {"type": "default"})
        button = bt.ChatMenuButton.web_app("فروشگاه خصوصی", "https://example.com/shop?sample=private")
        self.assertEqual(button.type, "web_app")
        self.assertEqual(button.text, "فروشگاه خصوصی")
        self.assertEqual(button.web_app_url, "https://example.com/shop?sample=private")
        self.assertEqual(button.to_dict(), {"type": "web_app", "text": button.text,
                                            "web_app": {"url": button.web_app_url}})
        edited = button.to_dict()
        edited["web_app"]["url"] = "ignored"
        self.assertEqual(button.to_dict()["web_app"], {"url": button.web_app_url})
        self.assertNotIn("خصوصی", repr(button))
        self.assertNotIn("example.com", repr(button))
        with self.assertRaises(FrozenInstanceError):
            button.text = "changed"
        # Telegram's documented alternative t.me Web App link remains
        # an explicit HTTPS URL, not a request to open it here.
        self.assertEqual(bt.ChatMenuButton.web_app("اپ", "https://t.me/example_bot/shop").web_app_url,
                         "https://t.me/example_bot/shop")
        # The provider does not document a local minimum/maximum text size.
        self.assertEqual(bt.ChatMenuButton.web_app("", "https://example.com/").text, "")

    def test_invalid_shapes_and_unicode(self):
        class Text(str):
            pass

        cases = [
            (lambda: bt.ChatMenuButton("unknown"), ValueError),
            (lambda: bt.ChatMenuButton("commands", text="extra"), ValueError),
            (lambda: bt.ChatMenuButton("default", web_app_url="https://example.com/"), ValueError),
            (lambda: bt.ChatMenuButton("web_app"), TypeError),
            (lambda: bt.ChatMenuButton.web_app(7, "https://example.com/"), TypeError),
            (lambda: bt.ChatMenuButton.web_app(Text("custom"), "https://example.com/"), TypeError),
            (lambda: bt.ChatMenuButton.web_app("valid\ud800", "https://example.com/"), ValueError),
            (lambda: bt.ChatMenuButton.web_app("private", "http://example.com/"), ValueError),
            (lambda: bt.ChatMenuButton.web_app("private", "https://"), ValueError),
            (lambda: bt.ChatMenuButton.web_app("private", "https://example.com:99999/"), ValueError),
            (lambda: bt.ChatMenuButton.web_app("private", "https://example.com/\ud800"), ValueError),
        ]
        for make, exception in cases:
            with self.subTest(make=make):
                with self.assertRaises(exception) as caught:
                    make()
                self.assertNotIn("private", str(caught.exception))
                self.assertNotIn("example.com", repr(caught.exception))
                self.assertIsNone(caught.exception.__context__)


class TelegramChatMenuButtonTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = {"type": "default"}
        self.raw = None
        self.status = 200
        self.headers = {}

        def transport(request):
            self.calls.append((request.method, request.url.host, request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content)))
            if self.raw is not None:
                return httpx.Response(self.status, content=self.raw, headers=self.headers)
            return httpx.Response(self.status, json={"ok": True, "result": self.result}, headers=self.headers)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                     follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic-tg-token", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic-bale-token", http_client=self.http)

    async def test_get_default_scope_and_all_three_reported_variants(self):
        for chat_id in (None, 7, 2**52-1):
            for result, expected in (
                ({"type": "default", "future": 1}, bt.ChatMenuButton.default()),
                ({"type": "commands"}, bt.ChatMenuButton.commands()),
                ({"type": "web_app", "text": "فروشگاه", "web_app": {"url": "https://example.com/shop",
                                                                    "future_field": 9}},
                 bt.ChatMenuButton.web_app("فروشگاه", "https://example.com/shop")),
            ):
                self.result = result
                actual = await self.telegram.get_chat_menu_button(chat_id)
                self.assertEqual(actual, expected)
                self.assertEqual(self.calls[-1], ("POST", "api.telegram.org", "getChatMenuButton",
                                                  {} if chat_id is None else {"chat_id": chat_id}))
        self.assertEqual(len(self.calls), 9)

    async def test_set_scope_default_commands_and_explicit_reset_without_auto_get(self):
        self.result = True
        for chat_id in (None, 7, 2**52-1):
            for button in (None, bt.ChatMenuButton.default(), bt.ChatMenuButton.commands(),
                           bt.ChatMenuButton.web_app("فروشگاه", "https://example.com/shop")):
                self.assertIs(await self.telegram.set_chat_menu_button(button, chat_id=chat_id), True)
                expected = {} if chat_id is None else {"chat_id": chat_id}
                if button is not None:
                    expected["menu_button"] = button.to_dict()
                self.assertEqual(self.calls[-1], ("POST", "api.telegram.org", "setChatMenuButton", expected))
        self.assertEqual(len(self.calls), 12)
        self.result = False
        self.assertIs(await self.telegram.set_chat_menu_button(bt.ChatMenuButton.commands()), False)
        self.assertEqual(len(self.calls), 13)

    async def test_bale_unsupported_and_invalid_chat_or_button_preflight_no_network(self):
        class Int(int):
            pass
        class Str(str):
            pass
        for operation in (self.bale.get_chat_menu_button, self.bale.set_chat_menu_button):
            with self.assertRaisesRegex(ValueError, "Telegram"):
                if operation == self.bale.get_chat_menu_button:
                    await operation()
                else:
                    await operation(bt.ChatMenuButton.commands())
        for chat_id in (0, -1, -(2**51), 2**52, 2**100, True, 1.0, "7", Str("7"), "@channel", Int(7)):
            for operation in (self.telegram.get_chat_menu_button, self.telegram.set_chat_menu_button):
                with self.subTest(chat_id=chat_id, operation=operation.__name__):
                    with self.assertRaises((ValueError, TypeError)):
                        if operation == self.telegram.get_chat_menu_button:
                            await operation(chat_id)
                        else:
                            await operation(bt.ChatMenuButton.commands(), chat_id=chat_id)
        class SubButton(bt.ChatMenuButton):
            def to_dict(self):
                raise RuntimeError("unexpected subclass serializer")
        for invalid in ({}, {"type": "commands"}, "commands", True, 1, SubButton("commands")):
            with self.assertRaises(TypeError):
                await self.telegram.set_chat_menu_button(invalid)
        malformed = bt.ChatMenuButton.commands()
        object.__setattr__(malformed, "web_app_url", "https://example.com/")
        with self.assertRaises(ValueError):
            await self.telegram.set_chat_menu_button(malformed)
        self.assertEqual(self.calls, [])

    async def test_malformed_receipts_and_duplicate_json_never_replay(self):
        malformed = (
            None, False, [], {}, {"type": 1}, {"type": "unknown"},
            {"type": "commands", "text": "private-marker"},
            {"type": "default", "web_app": {"url": "https://example.com/private-marker"}},
            {"type": "web_app"}, {"type": "web_app", "text": 7, "web_app": {}},
            {"type": "web_app", "text": "private-marker", "web_app": {"url": "http://example.com/"}},
            {"type": "web_app", "text": "private-marker", "web_app": {"url": None}},
        )
        for result in malformed:
            self.result = result
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError) as caught:
                await self.telegram.get_chat_menu_button()
            self.assertEqual(len(self.calls), before+1)
            self.assertNotIn("private-marker", str(caught.exception))
            self.assertNotIn("example.com", repr(caught.exception))
        self.raw = b'{"ok":true,"result":{"type":"commands","type":"default"}}'
        with self.assertRaises(bt.ResponseError):
            await self.telegram.get_chat_menu_button()
        self.raw = None
        for result in (0, 1, None, "true", [], {"type": "default"}):
            self.result = result
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError):
                await self.telegram.set_chat_menu_button(bt.ChatMenuButton.commands())
            self.assertEqual(len(self.calls), before+1)

    async def test_provider_failure_redirect_and_raw_call_behavior(self):
        self.raw = (b'{"ok":false,"error_code":429,"description":"private-marker",'
                    b'"parameters":{"retry_after":9}}')
        self.status = 429
        for operation in (self.telegram.get_chat_menu_button,
                          lambda: self.telegram.set_chat_menu_button(bt.ChatMenuButton.commands())):
            before = len(self.calls)
            with self.assertRaises(bt.APIError) as caught:
                await operation()
            self.assertEqual(caught.exception.retry_after, 9)
            self.assertNotIn("private-marker", str(caught.exception))
            self.assertEqual(len(self.calls), before+1)
        self.raw = b"private-marker"
        self.status = 302
        self.headers = {"Location": "https://example.com/private-marker"}
        for operation in (self.telegram.get_chat_menu_button,
                          lambda: self.telegram.set_chat_menu_button(bt.ChatMenuButton.commands())):
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError) as caught:
                await operation()
            self.assertNotIn("example.com", str(caught.exception))
            self.assertEqual(len(self.calls), before+1)
            self.assertEqual(self.calls[-1][1], "api.telegram.org")
        # The raw escape hatch stays unchanged and explicitly caller-owned.
        self.raw = None
        self.status = 200
        self.headers = {}
        self.result = {"type": "future"}
        self.assertEqual(await self.bale.call("getChatMenuButton"), self.result)
        self.assertEqual(await self.telegram.call("getChatMenuButton"), self.result)
