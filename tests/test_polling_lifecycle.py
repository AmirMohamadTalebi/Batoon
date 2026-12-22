"""Polling entry points tested with a synthetic Bale HTTP transport only."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


def response(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def method(request):
    return request.url.path.rsplit("/", 1)[-1]


class PollingLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_app_raw_and_sync_entry_do_not_touch_owned_client(self):
        waiting, resume = asyncio.Event(), asyncio.Event()
        calls = []

        async def fake(request):
            name = method(request)
            calls.append(name)
            if name != "getUpdates":
                return response({"url": ""} if method(request) == "getWebhookInfo" else {})
            waiting.set()
            await resume.wait()
            return httpx.Response(429, json={"ok": False, "error_code": 429})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        with patch("batoon.client.httpx.AsyncClient", return_value=http):
            bot = bt.Bot("TEST")
        app = bt.App(bot)
        task = asyncio.create_task(app.start())
        try:
            await asyncio.wait_for(waiting.wait(), 2)
            for duplicate in (app.start, lambda: bt.App(bot).start(),
                              lambda: bt.start_polling(bot, app.router),
                              lambda: asyncio.to_thread(bt.run_polling, bot, app.router)):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    await asyncio.wait_for(duplicate(), 2)
            self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
            self.assertFalse(task.done())
            self.assertFalse(http.is_closed)
            resume.set()
            with self.assertRaises(bt.APIError) as caught:
                await asyncio.wait_for(task, 2)
            self.assertEqual(caught.exception.status_code, 429)
            self.assertTrue(http.is_closed)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await http.aclose()

    async def test_cancel_raw_allows_managed_restart_with_injected_client_after_error(self):
        waiting = asyncio.Event()
        visits = 0

        async def fake(request):
            nonlocal visits
            if method(request) != "getUpdates":
                return response({"url": ""} if method(request) == "getWebhookInfo" else {})
            visits += 1
            if visits == 1:
                waiting.set()
                await asyncio.Event().wait()
            return httpx.Response(429, json={"ok": False})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            bot = bt.Bot("TEST", http_client=http)
            app = bt.App(bot)
            task = asyncio.create_task(bt.start_polling(bot, app.router))
            try:
                await asyncio.wait_for(waiting.wait(), 2)
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    await app.start()
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            for _ in range(2):
                with self.assertRaises(bt.APIError):
                    await app.start()
                self.assertFalse(http.is_closed)
            self.assertEqual(visits, 3)

    async def test_cancel_managed_closes_owned_client_once_and_does_not_block_a_fresh_bot(self):
        entered = asyncio.Event()

        async def idle(request):
            if method(request) == "getUpdates":
                entered.set()
                await asyncio.Event().wait()
            return response({"url": ""} if method(request) == "getWebhookInfo" else {})

        http = httpx.AsyncClient(transport=httpx.MockTransport(idle))
        with patch("batoon.client.httpx.AsyncClient", return_value=http):
            app = bt.App(bt.Bot("TEST"))
        with patch.object(http, "aclose", wraps=http.aclose) as close:
            task = asyncio.create_task(app.start())
            try:
                await asyncio.wait_for(entered.wait(), 2)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            close.assert_awaited_once()
        self.assertTrue(http.is_closed)
        def stop(request):
            return httpx.Response(429, json={"ok": False})
        async with httpx.AsyncClient(transport=httpx.MockTransport(stop)) as other:
            with self.assertRaises(bt.APIError):
                await bt.App(bt.Bot("TEST", http_client=other)).start()


class PollingBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_batch_never_dispatches_saves_calls_hook_or_retries(self):
        good = {"update_id": 17, "message": {"message_id": 1, "chat": {"id": 3}, "text": "/test"}}
        q = {"id": "q", "from": {"id": 4}, "currency": "IRR", "total_amount": 5, "invoice_payload": "s"}
        bad_values = [{}, None, {"update_id": "18"}, {"update_id": False}, {"update_id": -1},
                      {"update_id": 18, "message": "DONOTLOG"},
                      {"update_id": 18, "edited_message": {"message_id": False}},
                      {"update_id": 18, "callback_query": {"id": "q", "data": []}},
                      {"update_id": 18, "pre_checkout_query": {}},
                      {"update_id": 18, "pre_checkout_query": q, "callback_query": {"id": "c"}}]
        for bad in ([good, item] for item in bad_values):
            await self.assert_batch_rejected(bad)
        for result in ({}, None, False):
            await self.assert_batch_rejected(result)

    async def assert_batch_rejected(self, result):
        calls = []
        def fake(request):
            name = method(request)
            calls.append(name)
            # A retry, including a hot loop on {}, fails immediately rather than hanging.
            if len(calls) > 3:
                self.fail("unexpected retry after an invalid batch")
            if name == "getWebhookInfo":
                return response({"url": ""})
            return response(result if name == "getUpdates" else {})
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            handler, hook, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
            app.command("test")(handler)
            store.load.return_value = 17
            with self.subTest(result=result), self.assertRaises(bt.ResponseError) as caught:
                await app.start(offset_store=store, on_error=hook)
            self.assertNotIn("DONOTLOG", str(caught.exception))
            self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
            handler.assert_not_awaited()
            hook.assert_not_awaited()
            store.save.assert_not_awaited()

    async def test_empty_and_future_types_remain_valid_cursor_preserves_sort_and_dedup(self):
        offsets = []
        a, b = {"update_id": 3, "future": {"sample": True}}, {"update_id": 4}
        def fake(request):
            if method(request) != "getUpdates":
                return response({"url": ""} if method(request) == "getWebhookInfo" else {})
            offsets.append(json.loads(request.content).get("offset"))
            if len(offsets) == 1:
                return response([])
            if len(offsets) == 2:
                return response([b, a, a])
            return httpx.Response(429, json={"ok": False})
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            store, router = AsyncMock(spec=bt.OffsetStore), AsyncMock(spec=bt.Router)
            store.load.return_value = 2
            with self.assertRaises(bt.APIError):
                await bt.start_polling(bt.Bot("TEST", http_client=http), router, offset_store=store)
            self.assertEqual(offsets, [2, 2, 5])
            self.assertEqual([c.args[1] for c in router.dispatch.await_args_list], [a, b])
            self.assertEqual([c.args[0] for c in store.save.await_args_list], [4, 5])
