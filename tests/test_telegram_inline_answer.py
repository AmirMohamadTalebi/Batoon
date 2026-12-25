"""Deferred MockTransport fixtures for explicit Telegram inline article results."""
import json
import unittest

import httpx

import batoon as bt


class TelegramInlineAnswerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.result = True

        def transport(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1],
                               json.loads(request.content), request.url.host))
            return httpx.Response(200, json={"ok": True, "result": self.result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_native_wire_with_privacy_conservative_defaults(self):
        article = bt.InlineArticle("article-1", "راهنما", "سلام")
        self.assertNotIn("article-1", repr(article))
        self.assertIs(await self.telegram.answer_inline_query("query-1", [article]), True)
        self.assertEqual(self.calls, [
            ("answerInlineQuery", {
                "inline_query_id": "query-1", "cache_time": 0, "is_personal": True,
                "results": [{"type": "article", "id": "article-1", "title": "راهنما",
                             "input_message_content": {
                                 "message_text": "سلام", "link_preview_options": {"is_disabled": True},
                             }}],
            }, "api.telegram.org")
        ])

    async def test_empty_results_and_explicit_cache_policy(self):
        self.result = False
        self.assertIs(await self.telegram.answer_inline_query(
            "query-1", [], cache_time=120, is_personal=False,
        ), False)
        self.assertEqual(self.calls[0][1], {
            "inline_query_id": "query-1", "cache_time": 120,
            "is_personal": False, "results": [],
        })

    async def test_article_validation_byte_bound_and_sensitive_values(self):
        self.assertIn("InlineArticle", bt.__all__)
        bt.InlineArticle("😀" * 16, "Title", "x" * 4096)
        for args in (
            ("😀" * 17, "T", "X"), ("", "T", "X"),
            ("id", "x" * 257, "X"), ("id", "T", "x" * 4097),
            ("id", "T", "private-text\ud800"), ("id", " ", "X"),
            ("id", "T", False),
        ):
            with self.assertRaises((ValueError, TypeError)) as caught:
                bt.InlineArticle(*args)
            self.assertNotIn("private-text", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.calls, [])

    async def test_result_count_duplicate_and_corrupted_inputs_before_io(self):
        for identifier in ("", " ", "private-value\ud800", "x" * 257):
            with self.assertRaises(ValueError) as caught:
                await self.telegram.answer_inline_query(identifier, [])
            self.assertNotIn("private-value", str(caught.exception))
        article = bt.InlineArticle("same", "Title", "Text")
        with self.assertRaisesRegex(ValueError, "unique"):
            await self.telegram.answer_inline_query("query", [article, article])
        with self.assertRaises(TypeError):
            await self.telegram.answer_inline_query("query", [{"id": "same", "title": "T", "text": "X"}])
        for kwargs in ({"cache_time": -1}, {"cache_time": True}, {"cache_time": 2**31},
                       {"is_personal": None}, {"is_personal": 1}):
            with self.assertRaises((TypeError, ValueError)):
                await self.telegram.answer_inline_query("query", [], **kwargs)
        class EndlessResults(list):
            def __iter__(self):
                while True:
                    yield article
        with self.assertRaisesRegex(ValueError, "at most 50"):
            await self.telegram.answer_inline_query("query", EndlessResults())
        object.__setattr__(article, "text", "private-value\ud800")
        with self.assertRaises(ValueError) as caught:
            await self.telegram.answer_inline_query("query", [article])
        self.assertNotIn("private-value", str(caught.exception))
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.answer_inline_query("query", [])
        self.assertEqual(self.calls, [])

        await self.telegram.answer_inline_query(
            "query", [bt.InlineArticle(f"id{i}", "T", "X") for i in range(50)]
        )
        self.assertEqual(len(self.calls[0][1]["results"]), 50)

    async def test_invalid_remote_result_is_not_success_and_no_retry(self):
        self.result = 1
        with self.assertRaisesRegex(bt.ResponseError, "boolean"):
            await self.telegram.answer_inline_query("query", [])
        self.assertEqual(len(self.calls), 1)
