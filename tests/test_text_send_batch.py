"""Deferred offline sequential text-send progress fixtures."""
import asyncio
import copy
from dataclasses import FrozenInstanceError, replace
import json
import pickle
import unittest
from unittest.mock import patch

import httpx
import batoon as bt


_MARKER = "synthetic-private-text"


class TextSendBatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.payloads = []
        self.failure_at = None
        self.bad_receipt_at = None
        self.duplicate_receipt_at = None

        def respond(request: httpx.Request) -> httpx.Response:
            data = json.loads(request.content)
            self.payloads.append(data)
            index = len(self.payloads) - 1
            if index == self.failure_at:
                return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "synthetic failure"})
            chat = -43 if index == self.bad_receipt_at else data["chat_id"]
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 100 if index == self.duplicate_receipt_at else 100 + index, "chat": {"id": chat},
                "message_thread_id": data.get("message_thread_id"),
            }})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-private-token", http_client=self.http)

    async def test_complete_order_topic_and_no_implicit_split_or_markup(self):
        parts = ["آغاز", " middle ", "پایان"]
        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=parts, thread_id=3)
        parts.append("later")
        parts[0] = "changed"
        self.assertEqual(batch.phase, "idle")
        self.assertEqual(batch.attempted_count, 0)
        self.assertEqual(batch.receipts, ())
        self.assertEqual(self.payloads, [])
        receipts = await batch.send()
        self.assertEqual(batch.phase, "complete")
        self.assertEqual(batch.attempted_count, 3)
        self.assertEqual(batch.receipts, receipts)
        self.assertEqual([(item.part_index, item.chat_id, item.message_id) for item in receipts],
                         [(0, -42, 100), (1, -42, 101), (2, -42, 102)])
        self.assertEqual(self.payloads, [
            {"chat_id": -42, "text": "آغاز", "message_thread_id": 3},
            {"chat_id": -42, "text": " middle ", "message_thread_id": 3},
            {"chat_id": -42, "text": "پایان", "message_thread_id": 3},
        ])
        self.assertEqual(batch._parts, ())
        with self.assertRaises(RuntimeError):
            await batch.send()
        self.assertEqual(len(self.payloads), 3)

    async def test_second_failure_stops_preserves_receipts_and_native_error(self):
        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=["first", _MARKER, "third"])
        self.failure_at = 1
        with self.assertRaises(bt.APIError) as caught:
            await batch.send()
        self.assertEqual(caught.exception.error_code, 400)
        self.assertEqual(batch.phase, "uncertain")
        self.assertEqual(batch.attempted_count, 2)
        self.assertEqual([(r.part_index, r.message_id) for r in batch.receipts], [(0, 100)])
        self.assertEqual(self.payloads, [{"chat_id": -42, "text": "first"}, {"chat_id": -42, "text": _MARKER}])
        self.assertNotIn(_MARKER, repr(batch))
        self.assertEqual(batch._parts, ())
        with self.assertRaises(RuntimeError):
            await batch.send()
        self.assertEqual(len(self.payloads), 2)

    async def test_invalid_native_receipt_is_not_recorded_no_next_send(self):
        self.bad_receipt_at = 1
        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=["a", "b", "c"])
        with self.assertRaises(bt.ResponseError):
            await batch.send()
        self.assertEqual(batch.phase, "uncertain")
        self.assertEqual(batch.attempted_count, 2)
        self.assertEqual(len(batch.receipts), 1)
        self.assertEqual(len(self.payloads), 2)

    async def test_pending_duplicate_and_cancellation_during_second_attempt(self):
        entered, resume = asyncio.Event(), asyncio.Event()
        valid = bt.Message.from_dict(self.bot, {"message_id": 10, "chat": {"id": -42}})

        async def send(chat_id, text, **params):
            if text == "first":
                return valid
            if text == "second":
                entered.set()
                await resume.wait()
            raise AssertionError("Unexpected subsequent send.")

        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=["first", "second", "third"])
        with patch.object(self.bot, "send_text", side_effect=send) as call:
            task = asyncio.create_task(batch.send())
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.assertEqual(batch.phase, "sending")
                self.assertEqual(batch.attempted_count, 2)
                self.assertEqual(batch.receipts[0].message_id, 10)
                with self.assertRaises(RuntimeError):
                    await batch.send()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            self.assertEqual(batch.phase, "uncertain")
            self.assertEqual(batch.attempted_count, 2)
            self.assertEqual(len(batch.receipts), 1)
            self.assertEqual(call.await_count, 2)
            self.assertEqual(batch._parts, ())

    async def test_argument_preflight_all_parts_before_io_and_native_bot_only(self):
        class AdaptedBot(bt.Bot):
            pass
        class SubText(str):
            pass
        for invalid in (
            [], ("a", " "), ["a", ""], ["a", _MARKER + "\ud800"], ["a", SubText("b")],
            ["a"] * 65, ["a" * 65537], ["a" * 32769, "a" * 32768], "text", ["a", 1],
        ):
            with self.assertRaises((TypeError, ValueError)) as caught:
                bt.TextSendBatch(self.bot, chat_id=-42, texts=invalid)
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        for chat, topic in ((True, None), ("-42", None), (-42, False), (2**63, None), (-42, -(2**63)-1)):
            with self.assertRaises((TypeError, ValueError)):
                bt.TextSendBatch(self.bot, chat_id=chat, texts=["x"], thread_id=topic)
        with self.assertRaises(TypeError):
            bt.TextSendBatch(AdaptedBot("synthetic", http_client=self.http), chat_id=-42, texts=["x"])
        maximum = bt.TextSendBatch(self.bot, chat_id=-42, texts=["😀" * 65536])
        self.assertEqual(maximum.phase, "idle")
        self.assertEqual(self.payloads, [])

    async def test_adapter_shape_guard_primary_identity_and_lifecycle_redaction(self):
        receipt = bt.Message.from_dict(self.bot, {"message_id": 10, "chat": {"id": -42}, "message_thread_id": 3})
        for result in (False, replace(receipt, raw={"message_id": 11}), replace(receipt, raw={"chat": {"id": -43}}),
                       replace(receipt, raw={"message_thread_id": 4}), replace(receipt, message_id=2**63)):
            batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=[_MARKER], thread_id=3)
            with patch.object(self.bot, "send_text", return_value=result) as call:
                with self.assertRaises(bt.ResponseError):
                    await batch.send()
                self.assertEqual(batch.phase, "uncertain")
                self.assertEqual(batch.receipts, ())
                call.assert_awaited_once()
        primary = RuntimeError("synthetic primary")
        failed = bt.TextSendBatch(self.bot, chat_id=-42, texts=[_MARKER])
        with patch.object(self.bot, "send_text", side_effect=primary) as call:
            with self.assertRaises(RuntimeError) as caught:
                await failed.send()
            self.assertIs(caught.exception, primary)
            call.assert_awaited_once()

        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=[_MARKER])
        with patch.object(self.bot, "send_text", return_value=receipt):
            items = await batch.send()
        item = items[0]
        self.assertNotIn(_MARKER, repr(batch))
        self.assertNotIn("synthetic-private-token", repr(batch))
        self.assertNotIn(str(item.chat_id), repr(item))
        with self.assertRaises(FrozenInstanceError):
            item.message_id = 11
        for value in (batch, item):
            for operation in (copy.copy, copy.deepcopy, pickle.dumps):
                with self.assertRaises(TypeError):
                    operation(value)
            with self.assertRaises(TypeError):
                value.__setstate__([])
        with self.assertRaises(TypeError):
            batch.__init__(self.bot, chat_id=1, texts=["x"])
        with self.assertRaises(TypeError):
            item.__init__()
        self.assertEqual(batch.receipts, items)
        self.assertEqual(batch.phase, "complete")

    async def test_duplicate_native_receipt_stops_without_recording_second(self):
        self.duplicate_receipt_at = 1
        batch = bt.TextSendBatch(self.bot, chat_id=-42, texts=["first", "second", "third"])
        with self.assertRaisesRegex(bt.ResponseError, "duplicate message IDs"):
            await batch.send()
        self.assertEqual(batch.phase, "uncertain")
        self.assertEqual(batch.attempted_count, 2)
        self.assertEqual([(r.part_index, r.message_id) for r in batch.receipts], [(0, 100)])
        self.assertEqual(batch._parts, ())
        self.assertEqual(self.payloads, [{"chat_id": -42, "text": "first"}, {"chat_id": -42, "text": "second"}])
        with self.assertRaises(RuntimeError):
            await batch.send()
        self.assertEqual(len(self.payloads), 2)
