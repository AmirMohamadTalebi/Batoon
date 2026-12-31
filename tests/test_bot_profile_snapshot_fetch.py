"""Offline ordered read-only bot profile fetching on both providers."""
import json
from typing import get_type_hints
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


METHODS = ("getMyName", "getMyDescription", "getMyShortDescription")
FIELDS = ("name", "description", "short_description")
VALUES = ("فروشگاه", "توضیحات عمومی", "سفارش آنلاین")


class BotProfileSnapshotFetchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.values = dict(zip(METHODS, VALUES))
        self.status_method = None

        def serve(request):
            method = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((request.url.host, method, json.loads(request.content)))
            if method == self.status_method:
                return httpx.Response(429, json={
                    "ok": False, "description": "synthetic temporary failure",
                    "parameters": {"retry_after": 7},
                })
            # Use escaped ASCII JSON so the fixture can represent a malformed
            # escaped surrogate from a provider without the mock encoder itself failing.
            content = json.dumps({"ok": True, "result": {
                FIELDS[METHODS.index(method)]: self.values[method],
            }}, ensure_ascii=True).encode("ascii")
            return httpx.Response(200, content=content, headers={"Content-Type": "application/json"})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)

    async def test_both_platforms_fetch_exact_three_sequential_getters(self):
        for bot, host, platform in (
            (self.bale, "tapi.bale.ai", "bale"), (self.telegram, "api.telegram.org", "telegram"),
        ):
            before = len(self.calls)
            profile = await bot.get_my_profile_snapshot()
            self.assertIs(type(profile), bt.BotProfileSnapshot)
            self.assertEqual((profile.name, profile.description, profile.short_description), VALUES)
            self.assertEqual(profile.platform, platform)
            self.assertEqual(profile.diff(name="فروشگاه جدید", description=VALUES[1]), ("name",))
            self.assertNotIn(VALUES[1], repr(profile))
            self.assertEqual(self.calls[before:], [(host, method, {}) for method in METHODS])
        self.assertIs(get_type_hints(bt.Bot.get_my_profile_snapshot)["return"], bt.BotProfileSnapshot)

    async def test_localized_telegram_values_pass_same_explicit_locale_to_each_read(self):
        for locale in ("fa", "en", ""):
            before = len(self.calls)
            profile = await self.telegram.get_my_profile_snapshot(language_code=locale)
            self.assertEqual(profile.name, VALUES[0])
            self.assertEqual(self.calls[before:], [
                ("api.telegram.org", method, {"language_code": locale}) for method in METHODS
            ])
        for locale in ("fa", "", False, 1):
            with self.assertRaises(ValueError):
                await self.bale.get_my_profile_snapshot(language_code=locale)
        for locale in ("FA", "f", "fa-IR", "فارسی", False, 1, []):
            with self.assertRaises((TypeError, ValueError)):
                await self.telegram.get_my_profile_snapshot(language_code=locale)
        self.assertEqual(len(self.calls), 9)

    async def test_malformed_or_unrepresentable_field_stops_before_next_read(self):
        for bot, host, name_min, short_max in (
            (self.bale, "tapi.bale.ai", 1, 255), (self.telegram, "api.telegram.org", 0, 120),
        ):
            for index, field in enumerate(FIELDS):
                for invalid in (None, 7, [], "x" * (64 if index == 0 else 512 if index == 1 else short_max) + "x",
                                "SYNTHETIC-PRIVATE\ud800"):
                    with self.subTest(host=host, field=field, value_type=type(invalid).__name__):
                        self.values = dict(zip(METHODS, VALUES))
                        self.values[METHODS[index]] = invalid
                        before = len(self.calls)
                        with self.assertRaises(bt.ResponseError) as caught:
                            await bot.get_my_profile_snapshot()
                        self.assertNotIn("SYNTHETIC-PRIVATE", str(caught.exception))
                        self.assertEqual(self.calls[before:], [(host, m, {}) for m in METHODS[:index+1]])
            self.values = dict(zip(METHODS, VALUES))
            self.values[METHODS[0]] = ""
            if name_min:
                before = len(self.calls)
                with self.assertRaises(bt.ResponseError):
                    await bot.get_my_profile_snapshot()
                self.assertEqual(self.calls[before:], [(host, METHODS[0], {})])
            else:
                self.assertEqual((await bot.get_my_profile_snapshot()).name, "")

    async def test_primary_provider_error_and_retry_hint_preserved_no_automatic_retry(self):
        for bot, host in ((self.bale, "tapi.bale.ai"), (self.telegram, "api.telegram.org")):
            for index, failure in enumerate(METHODS):
                self.status_method = failure
                before = len(self.calls)
                with self.assertRaises(bt.APIError) as caught:
                    await bot.get_my_profile_snapshot()
                self.assertEqual(caught.exception.retry_after, 7)
                self.assertEqual(self.calls[before:], [(host, m, {}) for m in METHODS[:index+1]])

    async def test_existing_custom_getters_without_optional_keyword_preserve_contract(self):
        class Legacy(bt.Bot):
            def __init__(self):
                self.calls = []

            async def get_my_name(self):
                self.calls.append("name")
                return "demo"

            async def get_my_description(self):
                self.calls.append("description")
                return ""

            async def get_my_short_description(self):
                self.calls.append("short_description")
                return ""

        legacy = Legacy()
        profile = await legacy.get_my_profile_snapshot()
        self.assertEqual(legacy.calls, list(FIELDS))
        self.assertEqual(profile, bt.BotProfileSnapshot(name="demo", description="", short_description=""))
        self.assertEqual(self.calls, [])
        primary = RuntimeError("synthetic primary")
        with patch.object(self.telegram, "get_my_name", AsyncMock(side_effect=primary)) as name:
            with patch.object(self.telegram, "get_my_description") as description:
                with self.assertRaises(RuntimeError) as caught:
                    await self.telegram.get_my_profile_snapshot(language_code="fa")
        self.assertIs(caught.exception, primary)
        name.assert_awaited_once_with(language_code="fa")
        description.assert_not_awaited()

    async def test_current_getters_and_snapshot_validation_remain_independently_usable(self):
        self.values = dict(zip(METHODS, VALUES))
        self.values["getMyName"] = "a" * 65
        # The existing getter still returns raw reported text; only the new
        # composite helper validates that it fits the snapshot's old contract.
        self.assertEqual(await self.bale.get_my_name(), "a" * 65)
        with self.assertRaises(bt.ResponseError):
            await self.bale.get_my_profile_snapshot()
        self.assertEqual([entry[1] for entry in self.calls], ["getMyName", "getMyName"])
        with self.assertRaises(ValueError):
            bt.BotProfileSnapshot(name="a" * 65, description="", short_description="")
