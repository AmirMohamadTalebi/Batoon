import json
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


class TextSendBatchReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.fail_at = None

        def respond(request):
            data = json.loads(request.content)
            self.calls.append(data)
            if len(self.calls) == self.fail_at:
                return httpx.Response(400, json={"ok": False, "description": "synthetic failure"})
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": len(self.calls), "chat": {"id": data["chat_id"]},
                "message_thread_id": data.get("message_thread_id"),
            }})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("SYNTHETIC_REPLY", http_client=self.http)

    async def test_same_reply_and_topic_for_each_part_only_after_send(self):
        batch = bt.TextSendBatch.from_text(
            self.bot, chat_id=-42, text="abcd", max_chars=2, thread_id=7, reply_to_message_id=8
        )
        self.assertEqual(self.calls, [])
        receipts = await batch.send()
        self.assertEqual(self.calls, [
            {"chat_id": -42, "text": "ab", "message_thread_id": 7, "reply_to_message_id": 8},
            {"chat_id": -42, "text": "cd", "message_thread_id": 7, "reply_to_message_id": 8},
        ])
        self.assertEqual([(r.part_index, r.message_id) for r in receipts], [(0, 1), (1, 2)])
        await bt.TextSendBatch(self.bot, chat_id=-42, texts=["a"], reply_to_message_id=0).send()
        await bt.TextSendBatch(self.bot, chat_id=-42, texts=["b"], reply_to_message_id=None).send()
        await bt.TextSendBatch(self.bot, chat_id=-42, texts=["c"], thread_id=7).send()
        self.assertEqual(self.calls[2:], [
            {"chat_id": -42, "text": "a", "reply_to_message_id": 0},
            {"chat_id": -42, "text": "b"},
            {"chat_id": -42, "text": "c", "message_thread_id": 7},
        ])

    async def test_failed_part_stops_and_never_retries(self):
        self.fail_at = 2
        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=["a", "b", "c"], reply_to_message_id=8)
        with self.assertRaises(bt.APIError):
            await batch.send()
        self.assertEqual(batch.phase, "uncertain")
        self.assertEqual(batch.attempted_count, 2)
        self.assertEqual(len(batch.receipts), 1)
        with self.assertRaises(RuntimeError):
            await batch.send()
        self.assertEqual(self.calls, [
            {"chat_id": -42, "text": "a", "reply_to_message_id": 8},
            {"chat_id": -42, "text": "b", "reply_to_message_id": 8},
        ])

    async def test_preflight_and_old_subclass_omits_new_keyword(self):
        with patch("batoon.text_send_batch.split_text", side_effect=AssertionError("must not split")):
            for bad in (False, "8", 2**63, -(2**63)-1):
                with self.assertRaises((ValueError, TypeError)):
                    bt.TextSendBatch(self.bot, chat_id=-42, texts=["a"], reply_to_message_id=bad)
                with self.assertRaises((ValueError, TypeError)):
                    bt.TextSendBatch.from_text(self.bot, chat_id=-42, text="a", max_chars=2, reply_to_message_id=bad)
        self.assertEqual(self.calls, [])

        class LegacyBatch(bt.TextSendBatch):
            def __init__(self, bot, *, chat_id, texts, thread_id=None):
                super().__init__(bot, chat_id=chat_id, texts=texts, thread_id=thread_id)

        for options in ({}, {"reply_to_message_id": None}):
            batch = LegacyBatch.from_text(self.bot, chat_id=-42, text="a", max_chars=2, **options)
            self.assertIsInstance(batch, LegacyBatch)
            self.assertEqual(batch.phase, "idle")
