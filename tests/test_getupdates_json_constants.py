"""Deferred offline regressions for invalid lexical JSON constants in native getUpdates."""
import math
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


PREFIX = b'{"ok":true,"result":[{"update_id":17,"message":{"message_id":1,"chat":{"id":3},"text":"valid"}},'
SUFFIX = b']}'
VALID_PREFIX = {"update_id": 17, "message": {"message_id": 1, "chat": {"id": 3}, "text": "valid"}}


def route(request):
    return request.url.path.rsplit("/", 1)[-1]


def reply(result):
    return httpx.Response(200, json={"ok": True, "result": result})


class GetUpdatesJSONConstantTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_lexical_constants_reject_full_batch_before_any_dispatch(self):
        for token in (b"NaN", b"Infinity", b"-Infinity"):
            for event in (
                b'{"update_id":18,"future":{"PRIVATE-MARKER":' + token + b'}}',
                b'{"update_id":18,"message":{"message_id":2,"chat":{"id":3},"other":' + token + b'}}',
            ):
                calls = []

                def fake(request):
                    name = route(request)
                    calls.append(name)
                    if len(calls) > 4:
                        self.fail("Invalid JSON response must not retry")
                    if name == "getWebhookInfo":
                        return reply({"url": ""})
                    if name == "getMe":
                        return reply({})
                    return httpx.Response(200, content=PREFIX + event + SUFFIX,
                                          headers={"Content-Type": "application/json"})

                async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
                    app = bt.App(bt.Bot("TEST", http_client=http))
                    handler, hook, store = AsyncMock(), AsyncMock(), AsyncMock(spec=bt.OffsetStore)
                    store.load.return_value = 17
                    app.on_message(handler)
                    with self.assertRaisesRegex(bt.ResponseError, "getUpdates returned invalid JSON") as caught:
                        await app.bot.get_updates()
                    self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
                    with self.assertRaisesRegex(bt.ResponseError, "getUpdates returned invalid JSON") as caught:
                        await app.start(offset_store=store, on_error=hook)
                    self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
                    self.assertIsNone(caught.exception.__context__)
                    self.assertEqual(calls, ["getUpdates", "getWebhookInfo", "getMe", "getUpdates"])
                    for action in (handler, hook, store.save):
                        action.assert_not_called()

    async def test_http_success_with_api_failure_and_invalid_constant_is_invalid_json(self):
        def fake(request):
            return httpx.Response(200, content=b'{"ok":false,"error_code":429,"other":NaN}')
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
            with self.assertRaisesRegex(bt.ResponseError, "getUpdates returned invalid JSON"):
                await bt.Bot("TEST", http_client=http).get_updates()

    async def test_valid_unknown_fields_and_number_syntax_stay_permitted(self):
        body = (
            b'{"ok":true,"result":[{"update_id":17,"future":{"number":1.25e2,"literal":"NaN",'
            b'"null":null,"boolean":false,"exponent":1e309}}]}'
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body)), trust_env=False,
        ) as http:
            updates = await bt.Bot("TEST", http_client=http).get_updates()
            self.assertEqual(len(updates), 1)
            self.assertEqual(updates[0].kind, "unknown")
            future = updates[0].raw["future"]
            self.assertEqual(future["number"], 125.0)
            self.assertEqual(future["literal"], "NaN")
            self.assertIsNone(future["null"])
            self.assertIs(future["boolean"], False)
            # Lexical JSON validity is not a finite floating-point guarantee:
            # Python's established conversion of a huge legal exponent remains.
            self.assertTrue(math.isinf(future["exponent"]))

    async def test_other_raw_method_and_http_error_classification_unchanged(self):
        def fake(request):
            if route(request).lower() == "getupdates":
                return httpx.Response(429, content=(
                    b'{"ok":false,"error_code":429,"description":"rate limit",'
                    b'"parameters":{"retry_after":3},"other":NaN}'
                ))
            return httpx.Response(200, content=b'{"ok":true,"result":{"other":NaN}}')

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake), trust_env=False) as http:
            bot = bt.Bot("TEST", http_client=http)
            result = await bot.call("getOther")
            self.assertTrue(math.isnan(result["other"]))
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_updates()
            error = caught.exception
            self.assertEqual((error.status_code, error.error_code, error.retry_after), (429, 429, 3))

    async def test_structural_adapter_stays_outside_native_lexical_http_parser(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        store = AsyncMock(spec=bt.OffsetStore)
        store.load.return_value = 17
        handler = AsyncMock()
        app.on_message(handler)
        adapted_update = {**VALID_PREFIX, "message": {**VALID_PREFIX["message"], "future": {"number": float("nan")}}}
        bot.call.side_effect = [{"url": ""}, [adapted_update], bt.APIError(400, 400, "synthetic stop")]
        bot.get_me.return_value = {}
        with self.assertRaises(bt.APIError):
            await app.start(offset_store=store)
        handler.assert_awaited_once()
        self.assertTrue(math.isnan(handler.await_args.args[0].raw["future"]["number"]))
        store.save.assert_awaited_once_with(18)


if __name__ == "__main__":
    unittest.main()
