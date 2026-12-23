"""Deferred offline regressions for the App async lifecycle."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


class AppContextTests(unittest.IsolatedAsyncioTestCase):
    def make_http(self):
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: self.fail("Unexpected request")),
            trust_env=False,
        )

    async def test_context_returns_same_app_and_closes_only_bot_owned_client(self):
        class CustomApp(bt.App):
            pass

        injected = self.make_http()
        self.addAsyncCleanup(injected.aclose)
        app = CustomApp(bt.Bot("synthetic", http_client=injected))
        async with app as entered:
            self.assertIs(entered, app)
            self.assertFalse(injected.is_closed)
        self.assertFalse(injected.is_closed)

        owned = self.make_http()
        self.addAsyncCleanup(owned.aclose)
        with patch("batoon.client.httpx.AsyncClient", return_value=owned):
            app = bt.App(bt.Bot("synthetic"))
        async with app as entered:
            self.assertIs(entered, app)
            self.assertFalse(owned.is_closed)
        self.assertTrue(owned.is_closed)

    async def test_cleanup_keeps_body_exception_and_cancellation(self):
        http = self.make_http()
        self.addAsyncCleanup(http.aclose)
        app = bt.App(bt.Bot("synthetic", http_client=http))
        failure = OSError("synthetic-private-close")
        for original in (RuntimeError("original"), asyncio.CancelledError()):
            with patch.object(app, "aclose", side_effect=failure) as close:
                with self.assertRaises(type(original)) as caught:
                    async with app:
                        raise original
                close.assert_awaited_once()
            self.assertIs(caught.exception, original)
            self.assertEqual(original.__notes__, ["Could not close the Bot HTTP client."])
            self.assertIsNone(original.__context__)
            self.assertNotIn("synthetic-private-close", str(original))
        with patch.object(app, "aclose", side_effect=failure) as close:
            with self.assertRaises(OSError) as caught:
                async with app:
                    pass
            close.assert_awaited_once()
        self.assertIs(caught.exception, failure)

    async def test_app_start_keeps_existing_managed_polling_lifecycle(self):
        owned = self.make_http()
        self.addAsyncCleanup(owned.aclose)
        with patch("batoon.client.httpx.AsyncClient", return_value=owned):
            app = bt.App(bt.Bot("synthetic"))
        async with app:
            with patch("batoon.router._poll_loop", new_callable=AsyncMock) as poll:
                await app.start(timeout=35)
            poll.assert_awaited_once_with(app.bot, app.router, timeout=35,
                                         offset_store=None, on_error=None)
            self.assertTrue(owned.is_closed)
        self.assertTrue(owned.is_closed)
