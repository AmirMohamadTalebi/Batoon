"""Polling entry points tested with a synthetic Bale HTTP transport only."""
import asyncio
import gc
import json
import unittest
import warnings
from contextlib import nullcontext
from functools import partial
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt


def response(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def method(request):
    return request.url.path.rsplit("/", 1)[-1]


class PollingLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_polling_error_reporter_fails_before_client_or_store_use(self):
        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        app = bt.App(bot)
        for label, start in (
            ("start_polling", lambda **options: bt.start_polling(bot, app.router, **options)),
            ("app.start", app.start),
            ("run_polling", lambda **options: asyncio.to_thread(bt.run_polling, bot, app.router, **options)),
            ("app.run", lambda **options: asyncio.to_thread(app.run, **options)),
        ):
            for reporter in (False, "synthetic-private-reporter", {}):
                with self.subTest(entrypoint=label, kind=type(reporter).__name__):
                    with self.assertRaisesRegex(TypeError, "on_error must be callable") as caught:
                        await start(offset_store=store, on_error=reporter)
                    self.assertNotIn("synthetic-private-reporter", str(caught.exception))
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_unusable_polling_reporter_signature_fails_before_start(self):
        async def missing_error(update_id):
            raise AssertionError("an invalid reporter must not run")

        async def keyword_only_error(update_id, *, error):
            raise AssertionError("an invalid reporter must not run")

        async def generator(update_id, error):
            yield error

        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        app = bt.App(bot)
        for start in (
            lambda **options: bt.start_polling(bot, app.router, **options),
            app.start,
            lambda **options: asyncio.to_thread(bt.run_polling, bot, app.router, **options),
            lambda **options: asyncio.to_thread(app.run, **options),
        ):
            for reporter in (missing_error, keyword_only_error):
                with self.assertRaisesRegex(TypeError, r"Polling on_error handler must accept \(update_id, error\)"):
                    await start(offset_store=store, on_error=reporter)
            for reporter in (generator, partial(generator)):
                with self.assertRaisesRegex(TypeError, "Polling on_error handler .*not an async generator"):
                    await start(offset_store=store, on_error=reporter)
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_filter_factories_cannot_be_polling_error_reporters(self):
        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        app = bt.App(bot)
        for start in (
            lambda **options: bt.start_polling(bot, app.router, **options),
            app.start,
            lambda **options: asyncio.to_thread(bt.run_polling, bot, app.router, **options),
            lambda **options: asyncio.to_thread(app.run, **options),
        ):
            for reporter in (
                bt.filters.chat_ids, bt.filters.chat_threads, bt.filters.text_or_caption,
                partial(bt.filters.chat_ids, -42), partial(bt.filters.text, starts_with="example"),
            ):
                with self.assertRaisesRegex(TypeError, "on_error does not accept message filter factories"):
                    await start(offset_store=store, on_error=reporter)
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_invalid_direct_polling_bot_explains_how_to_supply_an_instance(self):
        class CustomBot(bt.Bot):
            pass

        class MissingLease:
            _polling_lease = False

        router = AsyncMock(spec=bt.Router)
        store = AsyncMock(spec=bt.OffsetStore)
        for bot in (bt.Bot, CustomBot, None, "synthetic-private-token", b"synthetic-private-token",
                    {}, MissingLease()):
            for start in (bt.start_polling, lambda *args, **kw: asyncio.to_thread(bt.run_polling, *args, **kw)):
                with self.subTest(kind=type(bot).__name__):
                    with self.assertRaisesRegex(TypeError, r"Bot instance.*Bot\.from_env") as caught:
                        await start(bot, router, offset_store=store)
                    self.assertNotIn("synthetic-private-token", str(caught.exception))
        self.assertEqual(router.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_direct_polling_preserves_structural_bot_adapters(self):
        class Adapter:
            def _polling_lease(self):
                return nullcontext()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return None

        bot = Adapter()
        router = bt.Router()
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as loop:
            await bt.start_polling(bot, router)
            await asyncio.to_thread(bt.run_polling, bot, router)
        self.assertEqual(loop.await_count, 2)
        self.assertTrue(all(call.args[0] is bot for call in loop.await_args_list))

    async def test_invalid_direct_polling_router_fails_before_network_or_lease(self):
        class CustomRouter(bt.Router):
            pass

        class BrokenAdapter:
            dispatch = None

        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        for router in (bt.Router, CustomRouter, None, "synthetic-private-router", {},
                       False, BrokenAdapter()):
            for entrypoint in (bt.start_polling, lambda *args, **kwargs: asyncio.to_thread(
                bt.run_polling, *args, **kwargs,
            )):
                with self.subTest(kind=type(router).__name__):
                    with self.assertRaisesRegex(TypeError, "Router instance") as caught:
                        await entrypoint(bot, router, offset_store=store)
                    self.assertNotIn("synthetic-private-router", str(caught.exception))
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_polling_rejects_bad_dispatch_signatures_before_network_or_lease(self):
        class MissingUsername:
            async def dispatch(self, bot, update):
                raise AssertionError("An invalid adapter must not run.")

        class PositionalOnlyUsername:
            async def dispatch(self, bot, update, username, /, **kwargs):
                raise AssertionError("An invalid adapter must not run.")

        class DuplicateUsername:
            async def dispatch(self, bot, username, **kwargs):
                raise AssertionError("An invalid adapter must not run.")

        class MissingUpdate(bt.Router):
            async def dispatch(self, bot, *, username=None):
                raise AssertionError("An invalid Router must not run.")

        class AccidentalGenerator:
            async def dispatch(self, bot, update, *, username=None):
                yield update

        class InvalidPartial:
            def __init__(self):
                self.dispatch = partial(self._dispatch, bot="already assigned")

            async def _dispatch(self, bot, update, *, username=None):
                raise AssertionError("An invalid adapter must not run.")

        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        for router in (MissingUsername(), PositionalOnlyUsername(), DuplicateUsername(),
                       MissingUpdate(), AccidentalGenerator(), InvalidPartial()):
            for start in (bt.start_polling, lambda *args, **kw: asyncio.to_thread(bt.run_polling, *args, **kw)):
                with self.subTest(adapter=type(router).__name__):
                    with self.assertRaisesRegex(TypeError, r"Polling Router dispatch\(\).*must"):
                        await start(bot, router, offset_store=store)
        app = bt.App(bot, router=MissingUpdate())
        with self.assertRaisesRegex(TypeError, r"Polling Router dispatch\(\).*username"):
            await app.start(offset_store=store)
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(store.mock_calls, [])

    async def test_polling_accepts_explicit_or_variadic_username_keyword(self):
        class KeywordOnly:
            async def dispatch(self, bot, update, *, username):
                raise AssertionError("Dispatch is not part of this test.")

        class Variadic:
            async def dispatch(self, bot, update, /, **options):
                raise AssertionError("Dispatch is not part of this test.")

        class PartialDispatch:
            def __init__(self):
                self.dispatch = partial(self._dispatch, "lane", username=None, enabled=True)

            async def _dispatch(self, lane, bot, update, /, *, username, enabled):
                raise AssertionError("Dispatch is not part of this test.")

        bot = AsyncMock(spec=bt.Bot)
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as loop:
            for router in (KeywordOnly(), Variadic(), PartialDispatch()):
                await bt.start_polling(bot, router)
        self.assertEqual(loop.await_count, 3)

    async def test_direct_polling_keeps_custom_dispatch_adapter(self):
        class Adapter:
            def __init__(self):
                self.dispatch = AsyncMock()

        bot = AsyncMock(spec=bt.Bot)
        router = Adapter()
        with patch("batoon.router._poll_loop", new_callable=AsyncMock) as loop:
            await bt.start_polling(bot, router)
            await asyncio.to_thread(bt.run_polling, bot, router)
        self.assertEqual(loop.await_count, 2)
        for invocation in loop.await_args_list:
            self.assertIs(invocation.args[1], router)
        router.dispatch.assert_not_awaited()

    async def test_managed_polling_preserves_api_error_when_owned_close_fails(self):
        calls = []
        def fake(request):
            name = method(request)
            calls.append(name)
            if name == "getUpdates":
                return httpx.Response(429, json={"ok": False})
            return response({"url": ""} if name == "getWebhookInfo" else {})
        http = httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False)
        try:
            with patch("batoon.client.httpx.AsyncClient", return_value=http):
                app = bt.App(bt.Bot("SYNTHETIC"))
            with patch.object(http, "aclose", side_effect=OSError("synthetic-private-close")) as close:
                with self.assertRaises(bt.APIError) as caught:
                    await app.start()
                close.assert_awaited_once()
            self.assertEqual(caught.exception.status_code, 429)
            self.assertEqual(caught.exception.__notes__, ["Could not close the Bot HTTP client."])
            self.assertIsNone(caught.exception.__context__)
            self.assertNotIn("synthetic-private-close", str(caught.exception))
            self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
        finally:
            await http.aclose()

    async def test_bot_context_keeps_body_cancellation_but_not_close_only_failure(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("Unexpected request")
        ), trust_env=False) as http:
            bot = bt.Bot("SYNTHETIC", http_client=http)
            close_failure = OSError("synthetic-private-close")
            with patch.object(bot, "aclose", side_effect=close_failure):
                with self.assertRaises(asyncio.CancelledError) as cancelled:
                    async with bot:
                        raise asyncio.CancelledError
                self.assertEqual(cancelled.exception.__notes__, ["Could not close the Bot HTTP client."])
                self.assertIsNone(cancelled.exception.__context__)
                with self.assertRaises(OSError) as close_only:
                    async with bot:
                        pass
                self.assertIs(close_only.exception, close_failure)

    async def test_custom_body_exception_survives_even_if_note_is_not_supported(self):
        class CustomError(RuntimeError):
            def add_note(self, note):
                raise AssertionError("Do not invoke overridden note method")

        malformed = CustomError("original")
        malformed.__notes__ = "not-a-list"
        ordinary = CustomError("original")
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("Unexpected request")
        ), trust_env=False) as http:
            bot = bt.Bot("SYNTHETIC", http_client=http)
            for original in (malformed, ordinary):
                with patch.object(bot, "aclose", side_effect=OSError("synthetic-close")):
                    with self.assertRaises(CustomError) as caught:
                        async with bot:
                            raise original
                self.assertIs(caught.exception, original)
                self.assertIsNone(caught.exception.__context__)
            self.assertEqual(ordinary.__notes__, ["Could not close the Bot HTTP client."])

    async def test_sync_calls_in_running_loop_fail_without_leaking_or_touching_bot(self):
        calls = []

        def fake(request):
            name = method(request)
            calls.append(name)
            if name == "getUpdates":
                return httpx.Response(429, json={"ok": False})
            return response({"url": ""} if name == "getWebhookInfo" else {})

        http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        try:
            with patch("batoon.client.httpx.AsyncClient", return_value=http):
                bot = bt.Bot("TEST")
            app = bt.App(bot)
            store, on_error = AsyncMock(spec=bt.OffsetStore), AsyncMock()
            store.load.return_value = None
            with patch.object(bot, "_polling_lease", wraps=bot._polling_lease) as lease, \
                 patch.object(http, "aclose", wraps=http.aclose) as close:
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always", RuntimeWarning)
                    with self.assertRaisesRegex(RuntimeError, r"App\.run\(\).*await app\.start\(\)"):
                        app.run(offset_store=store, on_error=on_error)
                    with self.assertRaisesRegex(
                        RuntimeError, r"run_polling\(\).*await start_polling\(\.\.\.\).*caller-managed Bot"
                    ):
                        bt.run_polling(bot, app.router, offset_store=store, on_error=on_error)
                    gc.collect()
                self.assertEqual([w for w in caught if issubclass(w.category, RuntimeWarning)], [])
                self.assertEqual(calls, [])
                self.assertFalse(http.is_closed)
                lease.assert_not_called()
                close.assert_not_awaited()
                store.load.assert_not_awaited()
                store.save.assert_not_awaited()
                on_error.assert_not_awaited()

                with self.assertRaises(bt.APIError):
                    await app.start(offset_store=store, on_error=on_error)
                self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
                lease.assert_called_once_with()
                close.assert_awaited_once()
                self.assertTrue(http.is_closed)
        finally:
            await http.aclose()

    async def test_both_sync_entrypoints_can_run_in_thread_while_other_loop_is_active(self):
        for primary in ("app", "standalone"):
            with self.subTest(entrypoint=primary):
                received = []

                def fake(request):
                    name = method(request)
                    if name != "getUpdates":
                        return response({"url": ""} if name == "getWebhookInfo" else {})
                    received.append(json.loads(request.content))
                    return httpx.Response(429, json={"ok": False})

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                    bot = bt.Bot("TEST", http_client=http)
                    app = bt.App(bot)
                    with self.assertRaises(bt.APIError) as caught:
                        if primary == "app":
                            await asyncio.to_thread(app.run, timeout=8)
                        else:
                            await asyncio.to_thread(bt.run_polling, bot, app.router, timeout=8)
                    self.assertEqual(caught.exception.status_code, 429)
                    self.assertEqual(received, [{"timeout": 8}])
                    self.assertFalse(http.is_closed)

    async def test_invalid_timeouts_do_no_work_and_same_app_can_start_after_correction(self):
        class IntegerSubclass(int):
            def __le__(self, other):
                raise AssertionError("polling must check exact type before comparing")

        for owned in (True, False):
            with self.subTest(owned=owned):
                requests = []

                def fake(request):
                    name = method(request)
                    requests.append((name, json.loads(request.content)))
                    if name == "getWebhookInfo":
                        return response({"url": ""})
                    if name == "getMe":
                        return response({})
                    return httpx.Response(429, json={"ok": False})

                http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
                try:
                    if owned:
                        with patch("batoon.client.httpx.AsyncClient", return_value=http):
                            bot = bt.Bot("TEST")
                    else:
                        bot = bt.Bot("TEST", http_client=http)
                    app = bt.App(bot)
                    store, on_error = AsyncMock(spec=bt.OffsetStore), AsyncMock()
                    store.load.return_value = 17

                    async def raw(**options):
                        await bt.start_polling(bot, app.router, **options)

                    async def sync(**options):
                        await asyncio.to_thread(app.run, **options)

                    with patch.object(app.router, "dispatch", wraps=app.router.dispatch) as dispatch, \
                         patch.object(http, "aclose", wraps=http.aclose) as close:
                        for start in (app.start, raw, sync):
                            for bad, error in (
                                (True, TypeError), (False, TypeError), (1.5, TypeError),
                                ("2", TypeError), (None, TypeError), (IntegerSubclass(2), TypeError),
                                (0, ValueError), (-1, ValueError),
                            ):
                                with self.subTest(entry=start.__name__, timeout=bad):
                                    with self.assertRaisesRegex(error, "Polling timeout"):
                                        await start(timeout=bad, offset_store=store, on_error=on_error)
                        self.assertEqual(requests, [])
                        store.load.assert_not_awaited()
                        store.save.assert_not_awaited()
                        dispatch.assert_not_awaited()
                        on_error.assert_not_awaited()
                        close.assert_not_awaited()
                        self.assertFalse(http.is_closed)

                        with self.assertRaises(bt.APIError) as caught:
                            await app.start(timeout=1, offset_store=store, on_error=on_error)
                        self.assertEqual(caught.exception.status_code, 429)
                        self.assertEqual(requests, [
                            ("getWebhookInfo", {}), ("getMe", {}),
                            ("getUpdates", {"offset": 17, "timeout": 1}),
                        ])
                        store.load.assert_awaited_once()
                        self.assertEqual(http.is_closed, owned)
                        self.assertEqual(close.await_count, int(owned))
                finally:
                    await http.aclose()

    async def test_single_get_updates_still_accepts_zero_timeout(self):
        def fake(request):
            self.assertEqual(method(request), "getUpdates")
            self.assertEqual(json.loads(request.content), {"timeout": 0})
            return response([])

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            bot = bt.Bot("TEST", http_client=http)
            self.assertEqual(await bot.get_updates(timeout=0), [])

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
            for invalid in (
                app.start(timeout=True), bt.App(bot).start(timeout=0),
                bt.start_polling(bot, app.router, timeout=1.5),
                asyncio.to_thread(bt.run_polling, bot, app.router, timeout="2"),
            ):
                with self.assertRaisesRegex((TypeError, ValueError), "Polling timeout"):
                    await asyncio.wait_for(invalid, 2)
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
        await self.assert_batch_rejected([good, {"update_id": 17, "callback_query": {"id": "DONOTLOG"}}])
        for result in ({}, None, False):
            await self.assert_batch_rejected(result)

    async def test_duplicate_update_id_key_in_http_json_rejects_entire_batch(self):
        calls = []

        def fake(request):
            name = method(request)
            calls.append(name)
            if len(calls) > 3:
                self.fail("unexpected retry after duplicate JSON key")
            if name == "getWebhookInfo":
                return response({"url": ""})
            if name != "getUpdates":
                return response({})
            return httpx.Response(200, content=(
                b'{"ok":true,"result":[{"update_id":17,"message":{"message_id":1,'
                b'"chat":{"id":3},"text":"/test"}},{"update_id":18,"update_id":900}]}'
            ), headers={"Content-Type": "application/json"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            handler, hook, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
            app.command("test")(handler)
            store.load.return_value = 17
            with self.assertRaisesRegex(bt.ResponseError, "invalid JSON"):
                await app.start(offset_store=store, on_error=hook)
            self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
            handler.assert_not_awaited()
            hook.assert_not_awaited()
            store.save.assert_not_awaited()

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
