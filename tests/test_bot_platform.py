"""Deferred offline coverage of read-only selected-platform metadata."""
import os
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


class BotPlatformTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_platform_is_read_only_without_io(self):
        def no_request(request):
            raise AssertionError("reading platform must never make a request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(no_request), trust_env=False) as http:
            default_bot = bt.Bot("BALE_SYNTHETIC", http_client=http)
            explicit_bale = bt.Bot("BALE_SYNTHETIC", platform="bale", http_client=http)
            telegram_bot = bt.Bot("10:TG_SYNTHETIC", platform="telegram", http_client=http)
            for bot, expected in ((default_bot, "bale"), (explicit_bale, "bale"), (telegram_bot, "telegram")):
                with self.subTest(expected=expected):
                    self.assertEqual(bot.platform, expected)
                    self.assertEqual(bt.App(bot).bot.platform, expected)
                    with self.assertRaises(AttributeError):
                        bot.platform = "telegram" if expected == "bale" else "bale"
                    self.assertEqual(bot.platform, expected)
            with patch.dict(os.environ, {"BALE_BOT_TOKEN": "BALE_SYNTHETIC",
                                         "TELEGRAM_BOT_TOKEN": "10:TG_SYNTHETIC"}, clear=True):
                self.assertEqual(bt.Bot.from_env(http_client=http).platform, "bale")
                self.assertEqual(bt.App.from_env(platform="telegram", http_client=http).bot.platform,
                                 "telegram")

    def test_legacy_adapter_without_native_constructor_remains_bale(self):
        class LegacyAdapter(bt.Bot):
            def __init__(self):
                pass

        self.assertEqual(LegacyAdapter().platform, "bale")
