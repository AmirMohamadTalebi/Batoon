"""Count cap on native typed getUpdates and polling; no wire calls."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import batoon as bt
from test_offline_network import block_external_network


def _reply(value):
    return httpx.Response(200, json={"ok": True, "result": value})


def _row(number):
    return {"update_id": number, "message": {"message_id": number, "chat": {"id": 21}, "text": "data"}}


class GetUpdatesResponseLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_typed_explicit_and_default_limits_unchanged_on_wire(self):
        for platform in ("bale", "telegram"):
            for limit in (None, 1, 9, 100):
                expected = 100 if limit is None else limit
                calls = []
                result = [_row(i) for i in range(1, expected + 1)]

                def serve(request):
                    calls.append(json.loads(request.content))
                    return _reply(result)

                with self.subTest(platform=platform, limit=limit), block_external_network():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                        bot = bt.Bot("PRIVATE-SYNTHETIC-TOKEN", http_client=http, platform=platform)
                        args = {} if limit is None else {"limit": limit}
                        self.assertEqual([update.raw for update in await bot.get_updates(**args)], result)
                        result.append({"private-malformed-marker": True})
                        with (
                            patch("batoon.client._raw_update_problem", side_effect=AssertionError("validated row")),
                            patch("batoon.client.Update.from_dict", side_effect=AssertionError("bound row")),
                            self.assertRaisesRegex(bt.ResponseError, f"more than {expected} updates") as caught,
                        ):
                            await bot.get_updates(**args)
                        self.assertNotIn("private", str(caught.exception).lower())
                        self.assertIsNone(caught.exception.__context__)
                        self.assertEqual(await bot.call("getUpdates", **args), result)
                self.assertEqual(calls, [args, args, args])

    async def test_identical_replays_count_before_poll_dispatch_or_cursor_change(self):
        for platform in ("bale", "telegram"):
            requests = []
            rows = [_row(17)] * 101

            def serve(request):
                method = request.url.path.rsplit("/", 1)[-1]
                requests.append((method, json.loads(request.content)))
                if method == "getWebhookInfo":
                    return _reply({"url": ""})
                if method == "getMe":
                    return _reply({"id": 1, "is_bot": True, "username": "testbot"})
                return _reply(rows)

            with self.subTest(platform=platform), block_external_network():
                async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                    app = bt.App(bt.Bot("PRIVATE-SYNTHETIC-TOKEN", http_client=http, platform=platform))
                    handler, on_error, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
                    store.load.return_value = 17
                    app.on_message(handler)
                    with (
                        patch("batoon.client._raw_update_problem", side_effect=AssertionError("validated row")),
                        patch("batoon.router.asyncio.sleep", new_callable=AsyncMock) as sleep,
                        self.assertRaisesRegex(bt.ResponseError, "more than 100 updates"),
                    ):
                        await app.start(offset_store=store, on_error=on_error)
                    for blocked in (sleep, handler, on_error, store.save):
                        blocked.assert_not_awaited()
                    store.load.assert_awaited_once()
            self.assertEqual(requests, [
                ("getWebhookInfo", {}), ("getMe", {}), ("getUpdates", {"offset": 17, "timeout": 20}),
            ])

    async def test_private_typed_request_override_keeps_established_batch_contract(self):
        class Adapter(bt.Bot):
            async def _private_request(self, method, params, *, files=None):
                return [_row(1), _row(2)]

        with block_external_network():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _: self.fail("unexpected transport")), trust_env=False,
            ) as http:
                bot = Adapter("PRIVATE-SYNTHETIC-TOKEN", http_client=http)
                self.assertEqual([update.update_id for update in await bot.get_updates(limit=1)], [1, 2])

    async def test_structural_polling_adapter_can_return_101_rows(self):
        bot = AsyncMock(spec=bt.Bot)
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 1
        bot.get_me.return_value = {}
        bot.call.side_effect = [{"url": ""}, [_row(i) for i in range(1, 102)], bt.APIError(400, 400, "test stop")]
        handler = AsyncMock()
        app = bt.App(bot)
        app.on_message(handler)
        with block_external_network(), self.assertRaisesRegex(bt.APIError, "test stop"):
            await app.start(offset_store=store)
        self.assertEqual(handler.await_count, 101)
        self.assertEqual(store.save.await_count, 101)
        self.assertEqual(store.save.await_args.args, (102,))
        self.assertEqual(bot.call.await_args.kwargs, {"offset": 102, "timeout": 20})
