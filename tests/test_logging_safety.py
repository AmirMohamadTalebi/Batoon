"""Verify the documented logger settings with an offline Batoon request."""
import logging
import unittest

import httpx

import batoon as bt


class LoggingSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_app_info_keeps_working_without_httpx_url_or_network_debug(self):
        token = "synthetic-token-for-logging-test"
        app = logging.getLogger("my_bot")
        httpx_logger = logging.getLogger("httpx")
        httpcore_logger = logging.getLogger("httpcore")
        for logger in (app, httpx_logger, httpcore_logger):
            self.addCleanup(logger.setLevel, logger.level)

        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, f"/bot{token}/getMe")
            httpcore_logger.debug("synthetic transport debug detail")
            return httpx.Response(200, json={"ok": True, "result": {"username": "TestBot"}})

        with self.assertLogs(level="DEBUG") as logs:
            # Keep a globally verbose capture to show the namespace thresholds work
            # even if the host's logging is already configured at DEBUG.
            logging.basicConfig(level=logging.WARNING)
            httpx_logger.setLevel(logging.WARNING)
            httpcore_logger.setLevel(logging.WARNING)
            app.setLevel(logging.INFO)
            app.info("برنامهٔ بازو شروع شد.")
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                async with bt.Bot(token, http_client=http) as bot:
                    self.assertEqual(await bot.get_me(), {"username": "TestBot"})
            httpcore_logger.warning("synthetic transport warning")

        self.assertEqual(logs.output, [
            "INFO:my_bot:برنامهٔ بازو شروع شد.",
            "WARNING:httpcore:synthetic transport warning",
        ])
        self.assertNotIn(token, "\n".join(logs.output))
