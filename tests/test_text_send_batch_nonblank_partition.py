"""Lossless native fallback only when ordinary text splitting creates blank parts."""
from functools import lru_cache
from itertools import product
import json
import unittest
from unittest.mock import patch

import httpx
import batoon as bt
from batoon.text_send_batch import _nonblank_partition


def brute_min_parts(text, *, max_chars, max_utf8_bytes=None, max_utf16_units=None):
    """Independent exhaustive small-input oracle, using actual encodings."""
    @lru_cache(None)
    def count(start):
        if start == len(text):
            return 0
        choices = []
        for end in range(start+1, min(len(text), start+max_chars)+1):
            part = text[start:end]
            if not part.strip():
                continue
            if max_utf8_bytes is not None and len(part.encode("utf-8")) > max_utf8_bytes:
                continue
            if max_utf16_units is not None and len(part.encode("utf-16-le"))//2 > max_utf16_units:
                continue
            choices.append(count(end)+1)
        return min(choices, default=65)
    return count(0) if text else 65


class TextSendBatchNonblankPartitionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.payloads = []

        def respond(request):
            payload = json.loads(request.content)
            self.payloads.append(payload)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": len(self.payloads), "chat": {"id": payload["chat_id"]},
                "message_thread_id": payload.get("message_thread_id"),
            }})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic", http_client=self.http)

    def assert_sendable(self, parts, text, *, max_chars, max_utf8_bytes=None, max_utf16_units=None):
        self.assertEqual("".join(parts), text)
        self.assertTrue(1 <= len(parts) <= 64)
        for part in parts:
            self.assertTrue(part.strip())
            self.assertTrue(bt.measure_text(part).fits(
                max_codepoints=max_chars, max_utf8_bytes=max_utf8_bytes, max_utf16_units=max_utf16_units,
            ))

    async def test_native_report_trailing_newline_is_lossless_and_explicit(self):
        text = "الف"*20+"\n"
        self.assertEqual(bt.split_text(text, max_chars=60)[-1], "\n")
        batch = bt.TextSendBatch.from_text(
            self.bot, chat_id=42, thread_id=3, reply_to_message_id=7, text=text, max_chars=60,
        )
        self.assertEqual(batch.phase, "idle")
        self.assertEqual(self.payloads, [])
        self.assertNotIn(text.strip(), repr(batch))
        expected = batch._parts
        self.assert_sendable(expected, text, max_chars=60)
        receipts = await batch.send()
        self.assertEqual([item["text"] for item in self.payloads], list(expected))
        self.assertEqual("".join(item["text"] for item in self.payloads), text)
        self.assertEqual(len(receipts), len(expected))
        self.assertTrue(all(item["chat_id"] == 42 and item["reply_to_message_id"] == 7
                            and item["message_thread_id"] == 3 for item in self.payloads))

    def test_leading_middle_trailing_and_mixed_unicode_budgets(self):
        for text, opts in (
            (" \naab", {"max_chars": 3}), ("aa aa", {"max_chars": 2}),
            ("abc\n", {"max_chars": 3}),
            ("یی😀ی ", {"max_chars": 3, "max_utf8_bytes": 6, "max_utf16_units": 3}),
            ("abc\u2003", {"max_chars": 3, "max_utf8_bytes": 5}),
            ("a\r\n", {"max_chars": 3, "max_utf16_units": 3}),
        ):
            batch = bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
            self.assert_sendable(batch._parts, text, **opts)
            self.assertEqual(batch._parts, bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)._parts)
        self.assertEqual(self.payloads, [])

    def test_fixed_width_partition_keeps_exact_existing_late_cut(self):
        for text, opts in (
            ("abc\n", {"max_chars": 3}),
            ("ابج\n", {"max_chars": 3}),
            ("😀😀😀\n", {"max_chars": 3}),
            ("abc\n", {"max_chars": 99, "max_utf8_bytes": 3, "max_utf16_units": 4}),
            ("abc\n", {"max_chars": 99, "max_utf16_units": 3}),
        ):
            self.assertEqual(bt.split_text(text, **opts)[-1], "\n")
            batch = bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
            self.assertEqual(batch._parts, (text[:2], text[2:]))
            self.assert_sendable(batch._parts, text, **opts)
        self.assertEqual(self.payloads, [])

    def test_impossible_and_cap_preserve_existing_rejection(self):
        for text, options in (
            ("", {"max_chars": 3}), ("\n\t " * 20, {"max_chars": 3}),
            ("   a", {"max_chars": 3}), ("a   ", {"max_chars": 3}),
            ("a" + " "*9 + "b", {"max_chars": 5}),
            ("PRIVATE" + " "*20, {"max_chars": 10}),
            ("😀", {"max_chars": 1, "max_utf8_bytes": 3}),
            ("a"*128+"\n", {"max_chars": 2}),
        ):
            with self.assertRaises((ValueError, TypeError)) as caught:
                bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **options)
            self.assertNotIn("PRIVATE", str(caught.exception))
        boundary = bt.TextSendBatch.from_text(self.bot, chat_id=42, text="a"*126+"\n", max_chars=2)
        self.assertEqual(len(boundary._parts), 64)
        self.assert_sendable(boundary._parts, "a"*126+"\n", max_chars=2)
        self.assertEqual(self.payloads, [])

    def test_exhaustive_small_oracle_and_old_accepted_plan_parity(self):
        # Four-character alphabet covers ASCII, Unicode whitespace, BMP
        # Persian and supplementary-plane UTF-16/UTF-8 widths.
        limits = (
            {"max_chars": 1}, {"max_chars": 2}, {"max_chars": 3},
            {"max_chars": 3, "max_utf8_bytes": 5},
            {"max_chars": 4, "max_utf16_units": 3},
            {"max_chars": 3, "max_utf8_bytes": 6, "max_utf16_units": 3},
        )
        comparisons = 0
        for size in range(1, 6):
            for chars in product(("a", "\u2003", "ی", "😀"), repeat=size):
                text = "".join(chars)
                for opts in limits:
                    expected = brute_min_parts(text, **opts)
                    partition = _nonblank_partition(
                        text, max_chars=opts["max_chars"], max_utf8_bytes=opts.get("max_utf8_bytes"),
                        max_utf16_units=opts.get("max_utf16_units"),
                    )
                    if expected > 64:
                        self.assertIsNone(partition)
                    else:
                        self.assertIsNotNone(partition)
                        self.assertEqual(len(partition), expected)
                        self.assert_sendable(partition, text, **opts)
                    try:
                        ordinary = bt.split_text(text, **opts)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
                    else:
                        if all(part.strip() for part in ordinary):
                            with patch("batoon.text_send_batch._nonblank_partition", side_effect=AssertionError):
                                batch = bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
                            self.assertEqual(batch._parts, ordinary)
                        elif expected > 64:
                            with self.assertRaises(ValueError):
                                bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
                        else:
                            batch = bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, **opts)
                            self.assertEqual(batch._parts, partition)
                    comparisons += 1
        self.assertEqual(comparisons, 8184)
        self.assertEqual(self.payloads, [])

    def test_maximum_bounded_input_and_large_whitespace_run(self):
        text = "الف"*21845 + "\n"  # exactly 65,536 code points
        batch = bt.TextSendBatch.from_text(self.bot, chat_id=42, text=text, max_chars=65535)
        self.assert_sendable(batch._parts, text, max_chars=65535)
        self.assertEqual(len(batch._parts), 2)
        unreachable = "a" + " "*65534 + "b"
        with self.assertRaises(ValueError):
            bt.TextSendBatch.from_text(self.bot, chat_id=42, text=unreachable, max_chars=1024)
        self.assertEqual(self.payloads, [])

    def test_legacy_subclass_constructor_seam_unchanged(self):
        class CustomBatch(bt.TextSendBatch):
            def __init__(self, bot, *, chat_id, texts, thread_id=None):
                self.seen = texts
                super().__init__(bot, chat_id=chat_id, texts=["custom"], thread_id=thread_id)
        text = "abc\n"
        expected = bt.split_text(text, max_chars=3)
        batch = CustomBatch.from_text(self.bot, chat_id=42, text=text, max_chars=3)
        self.assertEqual(batch.seen, expected)
        self.assertEqual(self.payloads, [])
