import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


class PollingConfigurationPreflightTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def unexpected(_request):
            raise AssertionError("configuration-only check must not perform a request")

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("SYNTHETIC_TOKEN", http_client=self.http)
        self.app = bt.App(self.bot)

    async def test_native_options_without_database_client_or_lease(self):
        store = bt.SQLiteOffsetStore("synthetic-unused-offset.db")

        async def reporter(update_id, error):
            raise AssertionError("reporter must not be invoked")

        with patch("sqlite3.connect", side_effect=AssertionError("database must not be opened")):
            with self.bot._polling_lease():
                self.assertIsNone(self.app.validate_polling_configuration(
                    offset_store=store, timeout=30, on_error=reporter, max_rate_limit_wait=20
                ))
                self.assertTrue(self.bot._polling_lock.locked())
            self.assertFalse(self.bot._polling_lock.locked())
            self.assertFalse(self.http.is_closed)
            self.assertIsNone(self.app.validate_polling_configuration())

    async def test_same_option_errors_as_start(self):
        async def wrong_signature(update_id):
            raise AssertionError("reporter must not be invoked")

        async def generator(update_id, error):
            yield error

        for options in (
            {"timeout": True}, {"timeout": 0}, {"max_rate_limit_wait": False},
            {"max_rate_limit_wait": 61}, {"on_error": False}, {"on_error": wrong_signature},
            {"on_error": generator}, {"on_error": bt.filters.text},
        ):
            with self.assertRaises((ValueError, TypeError)) as local:
                self.app.validate_polling_configuration(**options)
            with self.assertRaises(type(local.exception)) as launch:
                await self.app.start(**options)
            self.assertEqual(str(local.exception), str(launch.exception))
        self.assertFalse(self.bot._polling_lock.locked())
        self.assertFalse(self.http.is_closed)

    async def test_native_only_does_not_invoke_custom_adapters(self):
        class CustomRouter(bt.Router):
            @property
            def dispatch(self):
                raise AssertionError("custom descriptor called")

        class CustomStore(bt.SQLiteOffsetStore):
            @property
            def load(self):
                raise AssertionError("custom descriptor called")

        class CustomApp(bt.App):
            pass

        for app in (bt.App(self.bot, router=CustomRouter()), CustomApp(self.bot), bt.App(AsyncMock(spec=bt.Bot))):
            with self.assertRaises(TypeError):
                app.validate_polling_configuration()
        for store in (CustomStore("synthetic-unused.db"), AsyncMock(spec=bt.OffsetStore), bt.MemoryStateStore()):
            with self.assertRaises(TypeError):
                self.app.validate_polling_configuration(offset_store=store)

    async def test_replaced_native_methods_rejected_before_descriptor_invocation(self):
        store = bt.SQLiteOffsetStore("synthetic-unused.db")

        def unexpected(_):
            raise AssertionError("replaced descriptor called")

        for cls, name in ((bt.Router, "dispatch"), (bt.Bot, "_polling_lease"),
                          (bt.SQLiteOffsetStore, "load"), (bt.SQLiteOffsetStore, "save"),
                          (bt.SQLiteOffsetStore, "advance")):
            with patch.object(cls, name, property(unexpected)):
                with self.assertRaises(TypeError):
                    self.app.validate_polling_configuration(offset_store=store)
        self.assertIsNone(self.app.validate_polling_configuration(offset_store=store))
