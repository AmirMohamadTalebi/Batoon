"""Completed text-send addresses remain usable after partial or cancelled attempts."""

import asyncio
from dataclasses import FrozenInstanceError
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class CompletedHandlesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.send_index = 0
        self.pause_second = False
        self.fail_second = False
        self.duplicate_second = False
        self.mismatch_second = False
        self.force_return_topic = None
        self.omit_response_topic = False
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()

        async def respond(request):
            method = request.url.path.rsplit("/", 1)[-1]
            data = json.loads(await request.aread())
            self.calls.append((method, data))
            if method == "sendMessage":
                self.send_index += 1
                index = self.send_index
                if index == 2 and self.pause_second:
                    self.entered.set()
                    await self.resume.wait()
                if index == 2 and self.fail_second:
                    return httpx.Response(400, json={"ok": False, "description": "Synthetic rejection"})
                result = {"message_id": 50 + index, "date": 2, "chat": {"id": data["chat_id"], "type": "group"}}
                if self.duplicate_second and index == 2:
                    result["message_id"] = 51
                if self.force_return_topic is not None:
                    result["message_thread_id"] = self.force_return_topic
                elif "message_thread_id" in data and not self.omit_response_topic:
                    result["message_thread_id"] = data["message_thread_id"]
                if self.mismatch_second and index == 2:
                    result["message_thread_id"] = 99
            elif method == "editMessageText":
                result = True
            else:
                self.fail("Unexpected synthetic provider call")
            return httpx.Response(200, json={"ok": True, "result": result})
        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_BATCH_HANDLE", platform=p, http_client=http)
                          for p in ("bale", "telegram"))

    def reset_cases(self):
        self.calls.clear()
        self.send_index = 0
        self.pause_second = self.fail_second = self.duplicate_second = self.mismatch_second = False
        self.force_return_topic = None
        self.omit_response_topic = False
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()

    def quote(self, bot, message_id):
        return ({"reply_parameters": {"message_id": message_id}} if bot.platform == "telegram"
                else {"reply_to_message_id": message_id})

    def assert_handles(self, batch, *, ids, topic):
        handles = batch.completed_handles
        self.assertIsInstance(handles, tuple)
        self.assertEqual(tuple(h.message_id for h in handles), ids)
        self.assertEqual(tuple(h.chat_id for h in handles), (-42,)*len(ids))
        self.assertEqual(tuple(h.thread_id for h in handles), (topic,)*len(ids))
        self.assertEqual(tuple(r.message_id for r in batch.receipts), ids)
        return handles

    async def test_partial_failure_snapshot_can_explicitly_follow_up_without_resending(self):
        for bot in self.bots:
            self.reset_cases()
            self.pause_second = self.fail_second = True
            self.omit_response_topic = True
            original = bt.MessageHandle(bot, chat_id=-42, message_id=8, thread_id=3)
            batch = original.prepare_reply_text_batch("ab", max_chars=1)
            self.assertEqual(batch.completed_handles, ())
            idle_snapshot = batch.completed_handles
            self.assertEqual(self.calls, [])
            task = asyncio.create_task(batch.send())
            await asyncio.wait_for(self.entered.wait(), timeout=2)
            self.assertEqual(batch.phase, "sending")
            self.assertEqual(batch.attempted_count, 2)
            first = self.assert_handles(batch, ids=(51,), topic=3)
            self.assertEqual(len(self.calls), 2)
            self.resume.set()
            with self.assertRaises(bt.APIError):
                await task
            self.assertEqual(batch.phase, "uncertain")
            self.assert_handles(batch, ids=(51,), topic=3)
            self.assertEqual(idle_snapshot, ())
            self.assertEqual(first[0].message_id, 51)
            self.assertEqual(len(self.calls), 2)
            self.assertEqual([v[1]["text"] for v in self.calls], ["a","b"])
            for call in self.calls:
                for key, value in self.quote(bot, 8).items():
                    self.assertEqual(call[1][key], value)
            with self.assertRaises(RuntimeError):
                await batch.send()
            self.assertEqual(len(self.calls), 2)
            # Recovery is the caller's next explicit operation, quoting the
            # completed part rather than the handle used to build this batch.
            persisted = json.loads(json.dumps(first[0].to_dict()))
            restored = bt.MessageHandle.from_dict(bot, persisted)
            await restored.reply_text("Follow-up")
            self.assertEqual(self.calls[-1], ("sendMessage", {
                "chat_id": -42, "text": "Follow-up", "message_thread_id":3, **self.quote(bot,51),
            }))
            self.assertEqual(len(self.calls), 3)
            self.assert_handles(batch, ids=(51,), topic=3)

    async def test_requested_topic_and_successful_order_immutable_fresh_handles(self):
        for bot in self.bots:
            self.reset_cases()
            # Explicitly omitted topic stays omitted; native response metadata
            # does not silently invent a new target for the requested plan.
            self.force_return_topic = 7
            batch = bt.TextSendBatch(bot, chat_id=-42, texts=("a","b","c"))
            receipts = await batch.send()
            self.assertEqual(len(self.calls),3)
            first=self.assert_handles(batch,ids=(51,52,53),topic=None)
            again=self.assert_handles(batch,ids=(51,52,53),topic=None)
            self.assertIsNot(first,again)
            for one,two,receipt in zip(first,again,receipts,strict=True):
                self.assertIsNot(one,two)
                self.assertEqual((one.chat_id,one.message_id),(receipt.chat_id,receipt.message_id))
                self.assertEqual(one.to_dict(),two.to_dict())
                self.assertNotIn(str(receipt.message_id),repr(one))
                with self.assertRaises(FrozenInstanceError):
                    one.message_id=999
            self.force_return_topic=None
            await first[1].edit_text("Edited explicitly")
            self.assertEqual(self.calls[-1],("editMessageText",{
                "chat_id":-42,"message_id":52,"text":"Edited explicitly",
            }))
            self.assertEqual(batch.phase,"complete")
            self.assertEqual(len(self.calls),4)

    async def test_cancelled_attempt_only_retains_completed_receipt_addresses(self):
        for bot in self.bots:
            self.reset_cases()
            self.pause_second=True
            batch=bt.TextSendBatch(bot,chat_id=-42,texts=["a","b","c"],thread_id=3)
            task=asyncio.create_task(batch.send())
            await asyncio.wait_for(self.entered.wait(),timeout=2)
            snapshot=self.assert_handles(batch,ids=(51,),topic=3)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(batch.phase,"uncertain")
            self.assertEqual(batch.attempted_count,2)
            self.assert_handles(batch,ids=(51,),topic=3)
            self.assertEqual(snapshot[0].message_id,51)
            with self.assertRaises(RuntimeError):
                await batch.send()
            self.assertEqual(len(self.calls),2)

    async def test_duplicate_or_topic_conflicting_receipt_never_creates_second_handle(self):
        for bot in self.bots:
            for duplicate in (True,False):
                self.reset_cases()
                self.duplicate_second=duplicate
                self.mismatch_second=not duplicate
                batch=bt.TextSendBatch(bot,chat_id=-42,texts=("a","b","c"),thread_id=3)
                with self.assertRaises(bt.ResponseError):
                    await batch.send()
                self.assertEqual(batch.phase,"uncertain")
                self.assert_handles(batch,ids=(51,),topic=3)
                self.assertEqual(batch.attempted_count,2)
                self.assertEqual(len(self.calls),2)
