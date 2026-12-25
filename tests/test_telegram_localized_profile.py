"""Deferred synthetic localized profile request fixtures."""
import json
import unittest

import httpx

import batoon as bt


class TelegramLocalizedProfileTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.values = {
            "getMyName": ("name", "نام"),
            "getMyDescription": ("description", "توضیح"),
            "getMyShortDescription": ("short_description", "کوتاه"),
        }

        def transport(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((operation, json.loads(request.content), request.url.host))
            result = True
            if operation in self.values:
                key, value = self.values[operation]
                result = {key: value}
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_wire_localized_default_and_explicit_empty_reset(self):
        for suffix, key, text in (
            ("name", "name", "نام"),
            ("description", "description", "توضیح"),
            ("short_description", "short_description", "کوتاه"),
        ):
            setter = getattr(self.telegram, "set_my_" + suffix)
            getter = getattr(self.telegram, "get_my_" + suffix)
            camel = "".join(part.title() for part in suffix.split("_"))
            self.assertIs(await setter(text, language_code="fa"), True)
            self.assertEqual(await getter(language_code="fa"), text)
            self.assertIs(await setter("", language_code="fa"), True)
            self.assertEqual(await getter(language_code=""), text)
            await setter(text)
            await getter()
            self.assertEqual(self.calls[-6:], [
                ("setMy" + camel, {key: text, "language_code": "fa"}, "api.telegram.org"),
                ("getMy" + camel, {"language_code": "fa"}, "api.telegram.org"),
                ("setMy" + camel, {key: "", "language_code": "fa"}, "api.telegram.org"),
                ("getMy" + camel, {"language_code": ""}, "api.telegram.org"),
                ("setMy" + camel, {key: text}, "api.telegram.org"),
                ("getMy" + camel, {}, "api.telegram.org"),
            ])

    async def test_native_limits_and_bale_behavior_retained(self):
        for suffix, max_chars in (("name", 64), ("description", 512), ("short_description", 120)):
            setter = getattr(self.telegram, "set_my_" + suffix)
            await setter("x" * max_chars, language_code="")
            with self.assertRaisesRegex(ValueError, str(max_chars)):
                await setter("x" * (max_chars + 1), language_code="")
        await self.bale.set_my_short_description("x" * 255)
        with self.assertRaises(ValueError):
            await self.bale.set_my_name("")
        await self.telegram.set_my_name("")
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(self.calls[-1], ("setMyName", {"name": ""}, "api.telegram.org"))

    async def test_invalid_languages_and_bale_explicit_language_before_io(self):
        for suffix in ("name", "description", "short_description"):
            for action, args in (("set", ("value",)), ("get", ())):
                native = getattr(self.telegram, action + "_my_" + suffix)
                legacy = getattr(self.bale, action + "_my_" + suffix)
                for bad in ("FA", "fa-IR", " ", "éa", "private-value"):
                    with self.assertRaises(ValueError) as caught:
                        await native(*args, language_code=bad)
                    self.assertNotIn("private-value", str(caught.exception))
                with self.assertRaises(TypeError):
                    await native(*args, language_code=False)
                for language in ("", "fa"):
                    with self.assertRaisesRegex(ValueError, "only for Telegram"):
                        await legacy(*args, language_code=language)
        self.assertEqual(self.calls, [])
