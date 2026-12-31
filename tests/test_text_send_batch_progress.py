"""One coherent count-only text batch snapshot, with no provider I/O."""

import asyncio
from dataclasses import FrozenInstanceError, asdict
import json
import threading
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class TextSendProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls=[]
        self.index=0
        self.pause_at=0
        self.fail_at=0
        self.duplicate_at=0
        self.wrong_topic_at=0
        self.entered=asyncio.Event()
        self.resume=asyncio.Event()

        async def respond(request):
            data=json.loads(await request.aread())
            self.calls.append(data)
            self.index+=1
            count=self.index
            if count==self.pause_at:
                self.entered.set()
                await self.resume.wait()
            if count==self.fail_at:
                return httpx.Response(400,json={"ok":False,"description":"Synthetic failure"})
            message_id=9001 if count==self.duplicate_at else 9000+count
            raw={"message_id":message_id,"date":3,"chat":{"id":data["chat_id"],"type":"group"}}
            if "message_thread_id" in data:
                raw["message_thread_id"]=data["message_thread_id"]
            if count==self.wrong_topic_at:
                raw["message_thread_id"]=99
            return httpx.Response(200,json={"ok":True,"result":raw})
        http=httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots=tuple(bt.Bot("SYNTHETIC_PROGRESS",platform=p,http_client=http) for p in ("bale","telegram"))

    def reset(self):
        self.calls.clear()
        self.index=0
        self.pause_at=self.fail_at=self.duplicate_at=self.wrong_topic_at=0
        self.entered=asyncio.Event()
        self.resume=asyncio.Event()

    def assert_progress(self,batch,phase,planned,attempted,completed):
        snapshot=batch.progress
        self.assertEqual(snapshot,bt.TextSendProgress(phase,planned,attempted,completed))
        self.assertEqual(snapshot.phase,batch.phase)
        self.assertEqual(snapshot.attempted_count,batch.attempted_count)
        self.assertEqual(snapshot.completed_count,len(batch.receipts))
        return snapshot

    async def test_before_inflight_complete_and_count_only_immutable_snapshot(self):
        for bot in self.bots:
            self.reset()
            source=["synthetic-private-text","b","c"]
            batch=bt.TextSendBatch(bot,chat_id=-456,thread_id=3,reply_to_message_id=77,texts=source)
            source.append("late")
            source.clear()
            before=self.assert_progress(batch,"idle",3,0,0)
            self.assertEqual(self.calls,[])
            self.pause_at=2
            task=asyncio.create_task(batch.send())
            await asyncio.wait_for(self.entered.wait(),2)
            during=self.assert_progress(batch,"sending",3,2,1)
            with self.assertRaises(RuntimeError):
                await batch.send()
            self.assertEqual(len(self.calls),2)
            self.resume.set()
            receipts=await task
            after=self.assert_progress(batch,"complete",3,3,3)
            self.assertEqual(len(receipts),3)
            self.assertEqual(batch._parts,())
            self.assertEqual(len(self.calls),3)
            self.assertEqual(before,bt.TextSendProgress("idle",3,0,0))
            self.assertEqual(during,bt.TextSendProgress("sending",3,2,1))
            self.assertEqual(asdict(after),{"phase":"complete","planned_count":3,"attempted_count":3,"completed_count":3})
            for secret in ("synthetic-private-text","-456","9001","77"):
                self.assertNotIn(secret,repr(after))
            with self.assertRaises(FrozenInstanceError):
                after.planned_count=9

    async def test_failure_duplicate_or_topic_conflict_preserves_planned_count(self):
        for bot in self.bots:
            for failure in ("api","duplicate","topic"):
                self.reset()
                if failure=="api": self.fail_at=2
                elif failure=="duplicate": self.duplicate_at=2
                else: self.wrong_topic_at=2
                batch=bt.TextSendBatch(bot,chat_id=-456,thread_id=3,texts=["a","b","c","d"])
                with self.assertRaises(bt.APIError if failure=="api" else bt.ResponseError):
                    await batch.send()
                snapshot=self.assert_progress(batch,"uncertain",4,2,1)
                self.assertEqual(batch._parts,())
                self.assertEqual(len(self.calls),2)
                with self.assertRaises(RuntimeError):
                    await batch.send()
                self.assertEqual(batch.progress,snapshot)
                self.assertEqual(len(self.calls),2)

    async def test_cancellation_keeps_snapshot_without_additional_attempt(self):
        for bot in self.bots:
            self.reset()
            self.pause_at=2
            batch=bt.TextSendBatch(bot,chat_id=-456,texts=["first","second","third"])
            task=asyncio.create_task(batch.send())
            await asyncio.wait_for(self.entered.wait(),2)
            during=self.assert_progress(batch,"sending",3,2,1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assert_progress(batch,"uncertain",3,2,1)
            self.assertEqual(during.phase,"sending")
            self.assertEqual(len(self.calls),2)
            self.assertEqual(batch._parts,())

    async def test_actual_split_plan_count_and_concurrent_local_observers(self):
        for bot in self.bots:
            self.reset()
            text="الف"*20+"\n"
            # The existing fallback balances the trailing blank chunk.
            batch=bt.TextSendBatch.from_text(bot,chat_id=-456,text=text,max_chars=60)
            planned=len(batch._parts)
            self.assertEqual(planned,2)
            self.assert_progress(batch,"idle",planned,0,0)
            self.pause_at=1
            task=asyncio.create_task(batch.send())
            await asyncio.wait_for(self.entered.wait(),2)
            started=threading.Event()
            stop=threading.Event()
            snapshots=[]
            def observer():
                snapshots.append(batch.progress)
                started.set()
                while not stop.wait(0.001):
                    snapshots.append(batch.progress)
                snapshots.append(batch.progress)
            watcher=asyncio.create_task(asyncio.to_thread(observer))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait,2))
                self.assertEqual(snapshots[0],bt.TextSendProgress("sending",planned,1,0))
                self.resume.set()
                await task
            finally:
                stop.set()
                await watcher
            self.assertEqual(snapshots[-1],bt.TextSendProgress("complete",planned,planned,planned))
            last_attempt,last_complete=0,0
            for snapshot in snapshots:
                self.assertEqual(snapshot.planned_count,planned)
                self.assertTrue(0<=snapshot.completed_count<=snapshot.attempted_count<=planned)
                self.assertGreaterEqual(snapshot.completed_count,last_complete)
                self.assertGreaterEqual(snapshot.attempted_count,last_attempt)
                last_complete,last_attempt=snapshot.completed_count,snapshot.attempted_count
            self.assertEqual("".join(call["text"] for call in self.calls),text)
            self.assertEqual(len(self.calls),planned)
