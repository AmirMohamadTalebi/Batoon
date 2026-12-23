"""Deferred offline regression coverage for bounded, opt-in getUpdates retries."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


def success(value):
    return httpx.Response(200, json={"ok": True, "result": value})


def limited(hint, *, status=429):
    return httpx.Response(status, json={
        "ok": False, "error_code": 429, "parameters": {"retry_after": hint},
    })


def poll_transport(responses, requests):
    outcomes = iter(responses)

    def fake(request):
        method = request.url.path.rsplit("/", 1)[-1]
        requests.append((method, json.loads(request.content)))
        if method == "getWebhookInfo":
            return success({"url": ""})
        if method == "getMe":
            return success({})
        if method != "getUpdates":
            raise AssertionError(f"Unexpected method: {method}")
        return next(outcomes)

    return httpx.MockTransport(fake)


def text_update(index):
    return {"update_id": index, "message": {"message_id": index, "chat": {"id": 5}, "text": "نمونه"}}


class PollingRateLimitOptInTests(unittest.IsolatedAsyncioTestCase):
    async def test_transport_and_bale_429_wait_exact_hint_without_advancing_offset(self):
        requests = []
        transport = poll_transport(
            [limited(3), limited(6, status=200), success([text_update(17)]), limited(31)], requests,
        )
        async with httpx.AsyncClient(transport=transport) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            handler = AsyncMock()
            app.on_message(handler)
            store = AsyncMock(spec=bt.OffsetStore)
            store.load.return_value = 17
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as raised:
                    await app.start(offset_store=store, timeout=13, max_rate_limit_wait=15)
                self.assertEqual([call.args for call in sleep.await_args_list], [(3,), (6,)])
        self.assertEqual(raised.exception.retry_after, 31)
        self.assertEqual(requests[2:], [
            ("getUpdates", {"offset": 17, "timeout": 13}),
            ("getUpdates", {"offset": 17, "timeout": 13}),
            ("getUpdates", {"offset": 17, "timeout": 13}),
            ("getUpdates", {"offset": 18, "timeout": 13}),
        ])
        handler.assert_awaited_once()
        store.save.assert_awaited_once_with(18)

    async def test_rate_limit_and_server_error_share_three_consecutive_retries(self):
        requests = []
        transport = poll_transport(
            [limited(4), httpx.Response(503), limited(5, status=200), limited(6)], requests,
        )
        async with httpx.AsyncClient(transport=transport) as http:
            bot = bt.Bot("TEST", http_client=http)
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as raised:
                    await bt.start_polling(bot, bt.Router(), max_rate_limit_wait=6)
                self.assertEqual([call.args for call in sleep.await_args_list], [(4,), (2,), (5,)])
        self.assertEqual(raised.exception.retry_after, 6)
        self.assertEqual([name for name, _ in requests], ["getWebhookInfo", "getMe"] + ["getUpdates"] * 4)

    async def test_successful_empty_batch_resets_retry_budget(self):
        requests = []
        transport = poll_transport(
            [limited(1), limited(2), limited(3), success([]), limited(4), limited(99)], requests,
        )
        async with httpx.AsyncClient(transport=transport) as http:
            bot = bt.Bot("TEST", http_client=http)
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as raised:
                    await bt.start_polling(bot, bt.Router(), max_rate_limit_wait=4)
                self.assertEqual([call.args for call in sleep.await_args_list], [(1,), (2,), (3,), (4,)])
        self.assertEqual(raised.exception.retry_after, 99)
        self.assertEqual([name for name, _ in requests], ["getWebhookInfo", "getMe"] + ["getUpdates"] * 6)

    async def test_invalid_missing_and_excessive_hints_never_sleep_or_repeat(self):
        responses = [limited(value) for value in (True, False, 0, -2, 1.5, "6", None, 61)]
        responses += [
            httpx.Response(429, headers={"Retry-After": "4"}, json={"ok": False, "error_code": 429}),
            httpx.Response(403, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 4}}),
        ]
        for response in responses:
            requests = []
            async with httpx.AsyncClient(transport=poll_transport([response], requests)) as http:
                app = bt.App(bt.Bot("TEST", http_client=http))
                with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                    with self.assertRaises(bt.APIError):
                        await app.start(max_rate_limit_wait=60)
                    sleep.assert_not_awaited()
            self.assertEqual([name for name, _ in requests], ["getWebhookInfo", "getMe", "getUpdates"])

    async def test_handler_rate_limit_surfaces_original_error_and_does_not_save_or_retry(self):
        requests = []
        async with httpx.AsyncClient(transport=poll_transport([success([text_update(17)])], requests)) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            failure = bt.APIError(429, 429, "handler failure", retry_after=2)
            handler, report = AsyncMock(side_effect=failure), AsyncMock()
            app.on_message(handler)
            store = AsyncMock(spec=bt.OffsetStore)
            store.load.return_value = 17
            with patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep:
                with self.assertRaises(bt.APIError) as raised:
                    await app.start(offset_store=store, on_error=report, max_rate_limit_wait=20)
                sleep.assert_not_awaited()
        self.assertIs(raised.exception, failure)
        self.assertEqual([name for name, _ in requests], ["getWebhookInfo", "getMe", "getUpdates"])
        handler.assert_awaited_once()
        report.assert_awaited_once_with(17, failure)
        store.save.assert_not_awaited()

    async def test_cancel_during_rate_limit_wait_stops_and_releases_polling_lease(self):
        requests = []
        waiting = asyncio.Event()

        async def hold(_seconds):
            waiting.set()
            await asyncio.Event().wait()

        transport = poll_transport([limited(30), limited(31)], requests)
        async with httpx.AsyncClient(transport=transport) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            with patch("batoon.router.asyncio.sleep", new=hold):
                task = asyncio.create_task(app.start(max_rate_limit_wait=30))
                try:
                    await asyncio.wait_for(waiting.wait(), 2)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertEqual([name for name, _ in requests], ["getWebhookInfo", "getMe", "getUpdates"])
                with self.assertRaises(bt.APIError) as raised:
                    await app.start(max_rate_limit_wait=30)
                self.assertEqual(raised.exception.retry_after, 31)

    async def test_invalid_opt_in_values_fail_before_accessing_network(self):
        requests = []
        async with httpx.AsyncClient(transport=poll_transport([], requests)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for value, error in ((True, TypeError), (False, TypeError), ("2", TypeError),
                                 (1.5, TypeError), (0, ValueError), (61, ValueError)):
                with self.subTest(value=value), self.assertRaises(error):
                    await bt.start_polling(bot, bt.Router(), max_rate_limit_wait=value)
                with self.subTest(value=value), self.assertRaises(error):
                    await bt.App(bot).start(max_rate_limit_wait=value)
        self.assertEqual(requests, [])


class PollingRateLimitRunFixture(unittest.TestCase):
    def test_app_run_forwards_only_opted_in_option(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        with patch("batoon.app.run_polling") as runner:
            app.run(max_rate_limit_wait=10)
            runner.assert_called_once_with(app.bot, app.router, offset_store=None, timeout=20,
                                           on_error=None, max_rate_limit_wait=10)
