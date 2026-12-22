"""Mutually exclusive known lanes, tested with synthetic Update bodies."""
import itertools
import unittest
from unittest.mock import AsyncMock

import httpx
import batoon as bt


MSG = {"message_id": 1, "chat": {"id": 4}, "text": "synthetic"}
KINDS = {"message": MSG, "edited_message": MSG, "callback_query": {"id": "test"},
         "pre_checkout_query": {"id": "q", "from": {"id": 4}, "currency": "IRR",
                                "total_amount": 5, "invoice_payload": "sample"}}


class MixedLaneTests(unittest.IsolatedAsyncioTestCase):
    async def test_standalone_get_updates_rejects_all_six_known_pairs_entire_batch(self):
        for left, right in itertools.combinations(KINDS, 2):
            items = [{"update_id": 1, "message": MSG},
                     {"update_id": 2, left: KINDS[left], right: KINDS[right]}]
            def serve(request):
                self.assertTrue(request.url.path.endswith("/getUpdates"))
                return httpx.Response(200, json={"ok": True, "result": items})
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
                bot = bt.Bot("TEST", http_client=http)
                with self.subTest(pair=(left, right)), self.assertRaisesRegex(bt.ResponseError, "multiple"):
                    await bot.get_updates()

    async def test_mixed_message_callback_does_not_dispatch_valid_prefix_or_advance(self):
        calls = []
        def serve(request):
            method = request.url.path.rsplit("/", 1)[-1]
            calls.append(method)
            if len(calls) > 3:
                self.fail("Malformed batch must not be retried")
            result = [{"update_id": 7, "message": MSG},
                      {"update_id": 8, "message": MSG, "callback_query": {"id": "test"}}]
            if method != "getUpdates":
                result = {"url": ""} if method == "getWebhookInfo" else {}
            return httpx.Response(200, json={"ok": True, "result": result})
        async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            normal, callback, hook = AsyncMock(), AsyncMock(), AsyncMock()
            app.on_message(normal); app.on_callback(callback)
            store = AsyncMock(spec=bt.OffsetStore)
            store.load.return_value = 7
            with self.assertRaises(bt.ResponseError):
                await app.start(offset_store=store, on_error=hook)
            for fn in (normal, callback, hook, store.save):
                fn.assert_not_awaited()
            self.assertEqual(calls, ["getWebhookInfo","getMe","getUpdates"])

    async def test_app_direct_dispatch_refuses_raw_typed_and_inconsistent_manual_update(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        handlers = [AsyncMock() for _ in range(4)]
        for register, h in zip((app.on_message, app.on_edited_message, app.on_callback, app.on_pre_checkout_query), handlers):
            register(h)
        for left, right in itertools.combinations(KINDS, 2):
            raw = {"update_id": 8, left: KINDS[left], right: KINDS[right]}
            for obj in (raw, bt.Update.from_dict(bot, raw)):
                with self.assertRaisesRegex(ValueError, "multiple"):
                    await app.dispatch(obj)
        message = bt.Message.from_dict(bot, MSG)
        callback = bt.CallbackQuery.from_dict(bot, KINDS["callback_query"])
        for obj in (bt.Update(8, message, {}, callback),
                    bt.Update(8, message, {"callback_query": {}}),
                    {"update_id": 8, "message": {}, "edited_message": False}):
            with self.assertRaisesRegex(ValueError, "multiple"):
                await app.dispatch(obj)
        for h in handlers:
            h.assert_not_awaited()
        self.assertFalse(bot.mock_calls)

    async def test_unknown_only_unknown_extra_and_explicit_null_are_retained(self):
        source = [{"update_id": 0, "future_event": {"data":"new"}},
                  {"update_id": 1, "message": MSG, "edited_message": None, "other": {"new":True}},
                  {"update_id": 2, "callback_query": {"id":"q"}, "message":None}]
        def serve(request):
            return httpx.Response(200, json={"ok": True, "result": source})
        async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
            app = bt.App(bt.Bot("TEST", http_client=http))
            normal, cb = AsyncMock(), AsyncMock()
            app.on_message(normal); app.on_callback(cb)
            batch = await app.bot.get_updates()
            self.assertEqual([u.raw for u in batch],source)
            for update in batch:
                await app.dispatch(update)
            self.assertEqual(normal.await_args.args[0].update_id,1)
            self.assertEqual(cb.await_args.args[0].update_id,2)
            self.assertEqual(normal.await_count,1)
            self.assertEqual(cb.await_count,1)
