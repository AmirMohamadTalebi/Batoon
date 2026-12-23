"""Validate typed callback acknowledgements without contacting Bale."""
import json
import unittest

import httpx

import batoon as bt


class CallbackAnswerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.status = 200
        self.payload = {"ok": True, "result": True}

        def handle(req: httpx.Request) -> httpx.Response:
            self.assertEqual(req.method, "POST")
            self.calls.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
            return httpx.Response(self.status, json=self.payload)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("synthetic-token", http_client=http)
        self.callback = bt.CallbackQuery.from_dict(self.bot, {"id": "2-synthetic"})

    async def test_no_text_and_empty_text_keep_existing_payload_and_booleans(self):
        self.assertIs(await self.callback.answer(), True)
        self.payload["result"] = False
        self.assertIs(await self.callback.answer(""), False)
        self.assertEqual(self.calls, [
            ("answerCallbackQuery", {"callback_query_id": "2-synthetic"}),
            ("answerCallbackQuery", {"callback_query_id": "2-synthetic", "text": ""}),
        ])

    async def test_show_alert_and_documented_length_boundary_passed_without_editing_text(self):
        text = "آ" * 199 + "🙂"
        self.assertIs(await self.callback.answer(text, show_alert=True), True)
        self.assertEqual(self.calls, [("answerCallbackQuery", {
            "callback_query_id": "2-synthetic", "text": text, "show_alert": True,
        })])

    async def test_callback_id_must_be_utf8_before_transport(self):
        callback = bt.CallbackQuery.from_dict(self.bot, {"id": "synthetic-private\ud800"})
        with self.assertRaisesRegex(ValueError, "Callback ID must be valid UTF-8") as caught:
            await callback.answer()
        self.assertNotIn("synthetic-private", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_malformed_success_results_not_coerced_retried_or_leaked(self):
        for bad in ({"synthetic-private-result": True}, [True], 1, 0, "true", None):
            with self.subTest(result_type=type(bad).__name__):
                self.payload["result"] = bad
                before = len(self.calls)
                with self.assertRaisesRegex(bt.ResponseError, "answerCallbackQuery did not return a boolean result") as caught:
                    await self.callback.answer("ok")
                self.assertNotIn("synthetic-private-result", str(caught.exception))
                self.assertEqual(self.calls[before:], [
                    ("answerCallbackQuery", {"callback_query_id": "2-synthetic", "text": "ok"}),
                ])

    async def test_api_error_propagates_without_truncation_retry_or_fallback(self):
        text = "آ" * 201
        self.status = 400
        self.payload = {"ok": False, "error_code": 400, "description": "Synthetic excessive length"}
        with self.assertRaises(bt.APIError) as caught:
            await self.callback.answer(text)
        self.assertEqual(caught.exception.error_code, 400)
        self.assertEqual(self.calls, [
            ("answerCallbackQuery", {"callback_query_id": "2-synthetic", "text": text}),
        ])

    async def test_legacy_marker_does_not_suppress_an_explicit_answer(self):
        older = bt.CallbackQuery.from_dict(self.bot, {"id": "1-synthetic"})
        self.assertIs(await older.answer(), True)
        self.assertEqual(self.calls, [("answerCallbackQuery", {"callback_query_id": "1-synthetic"})])

    async def test_raw_call_still_returns_original_untyped_result(self):
        raw = {"synthetic": "unchanged"}
        self.payload["result"] = raw
        self.assertEqual(await self.bot.call("answerCallbackQuery", callback_query_id="2-synthetic"), raw)
        self.assertEqual(self.calls, [("answerCallbackQuery", {"callback_query_id": "2-synthetic"})])
