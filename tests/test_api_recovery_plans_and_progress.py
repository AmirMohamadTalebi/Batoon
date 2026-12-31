"""Exact offline consumer tests for local plans and progress previews."""

import asyncio
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class PreparedPlans(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.fail_second = False
        def respond(request):
            method = request.url.path.rsplit("/", 1)[-1]
            data = json.loads(request.content)
            self.calls.append((method, data))
            chat = {"id": data["chat_id"], "type": "group"}
            if method == "sendMediaGroup":
                result = [{"message_id": index, "date": 4, "chat": chat}
                          for index in range(201, 201 + len(data["media"]))]
            else:
                self.assertEqual(method, "sendMessage")
                if self.fail_second and len(self.calls) == 2:
                    return httpx.Response(400, json={"ok": False, "description": "Synthetic failure"})
                result = {"message_id": 200 + len(self.calls), "date": 4, "chat": chat}
                if "message_thread_id" in data:
                    result["message_thread_id"] = data["message_thread_id"]
            return httpx.Response(200, json={"ok": True, "result": result})
        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = tuple(bt.Bot("SYNTHETIC_PLANS_TOKEN", platform=p, http_client=http) for p in ("bale", "telegram"))

    def populated_buffer(self, bot):
        buffer = bt.MediaGroupBuffer()
        for mid, payload in (
            (71, {"photo": [{"file_id": "PHOTO1", "file_unique_id": "UNI1", "width": 8, "height": 8}]}),
            (72, {"video": {"file_id": "VIDEO2", "file_unique_id": "UNI2", "width": 8, "height": 8, "duration": 1}}),
            (73, {"photo": [{"file_id": "PHOTO3", "file_unique_id": "UNI3", "width": 8, "height": 8}]}),
        ):
            message = bt.Message.from_dict(bot, {
                "message_id": mid, "date": 4, "chat": {"id": -92, "type": "group"},
                "caption": "NOT copied", "media_group_id": "group-test", **payload,
            })
            buffer.collect(message, attachment=message.video if mid == 72 else message.best_photo)
        return buffer

    async def test_album_is_ordered_non_consuming_and_requires_explicit_send(self):
        for bot in self.bots:
            self.calls.clear()
            buffer = self.populated_buffer(bot)
            original = buffer.peek(chat_id=-92, media_group_id="group-test")
            captions = {72: "کپشن"}
            album = buffer.prepare_album(72, 71, chat_id=-92, media_group_id="group-test", captions=captions)
            captions[72] = "not copied"
            self.assertEqual(album, (bt.AlbumVideo("VIDEO2", "کپشن"), bt.AlbumPhoto("PHOTO1")))
            self.assertEqual(buffer.peek(chat_id=-92, media_group_id="group-test"), original)
            self.assertEqual(self.calls, [])
            sent = await bot.send_media_group(-92, album)
            self.assertEqual([m.message_id for m in sent], [201, 202])
            self.assertEqual(self.calls, [("sendMediaGroup", {"chat_id": -92, "media": [
                {"type": "video", "media": "VIDEO2", "caption": "کپشن"},
                {"type": "photo", "media": "PHOTO1"},
            ]})])
            self.assertEqual(buffer.peek(chat_id=-92, media_group_id="group-test"), original)

    async def test_album_validation_is_atomic_and_never_loads_caption_or_media(self):
        buffer = self.populated_buffer(self.bots[0])
        with patch.object(Path, "open", side_effect=AssertionError("Local plan must not open a path")):
            for ids, captions, error in (
                ((71,), None, ValueError), ((71, 71), None, ValueError),
                ((71, 99), None, ValueError), ((True, 72), None, TypeError),
                ((71, 72), {73: "not selected"}, ValueError),
                ((71, 72), {71: "\ud800"}, ValueError),
                ((71, 72), {71: "😀" * 1025}, ValueError),
                ((71, 72), {71: 1}, TypeError), ((71, 72), [("x", "y")], TypeError),
            ):
                with self.assertRaises(error):
                    buffer.prepare_album(*ids, chat_id=-92, media_group_id="group-test", captions=captions)
            self.assertEqual(len(buffer.prepare_album(71, 72, chat_id=-92, media_group_id="group-test",
                                                      captions={71: "😀" * 1024})), 2)
        self.assertEqual(self.calls, [])

    async def test_text_batch_quotes_same_saved_message_in_each_piece_and_never_replays(self):
        for bot in self.bots:
            self.calls.clear()
            self.fail_second = True
            handle = bt.MessageHandle(bot, chat_id=-92, message_id=90, thread_id=21)
            batch = handle.prepare_reply_text_batch("سلامx", max_chars=2, max_utf8_bytes=4, max_utf16_units=2)
            self.assertEqual(batch.phase, "idle")
            self.assertEqual(self.calls, [])
            with self.assertRaises(bt.APIError):
                await batch.send()
            self.assertEqual((batch.phase, batch.attempted_count, len(batch.receipts)), ("uncertain", 2, 1))
            with self.assertRaises(RuntimeError):
                await batch.send()
            expected_reply = {"reply_parameters": {"message_id": 90}} if bot.platform == "telegram" else {
                "reply_to_message_id": 90,
            }
            self.assertEqual(self.calls, [
                ("sendMessage", {"chat_id": -92, "text": text, "message_thread_id": 21, **expected_reply})
                for text in ("سل", "ام")
            ])


class DownloadProgress(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        def unexpected(request):
            self.fail("Synthetic file checks must not perform any live calls")
        http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot("SYNTHETIC_PROGRESS_TOKEN", http_client=http)

    def plan(self):
        return bt.FileDownloadBatch(self.bot, [("private-id", self.folder / "private-path", 8),
                                               ("second", self.folder / "second", 9)], max_total_size=17)

    async def test_atomic_counts_during_and_after_partial_failure(self):
        batch = self.plan()
        idle = batch.progress
        self.assertEqual(idle, bt.FileDownloadProgress("idle", 2, 0, 0))
        self.assertNotIn("private", repr(idle))
        with self.assertRaises(FrozenInstanceError):
            idle.planned_count = 99
        entered = asyncio.Event()
        resume = asyncio.Event()
        failure = RuntimeError("Synthetic second attempt failure")
        async def download(_bot, file_id, target, *, max_size):
            if file_id == "second":
                entered.set()
                await resume.wait()
                raise failure
            return target
        with patch.object(bt.Bot, "download_file", download):
            task = asyncio.create_task(batch.save())
            await asyncio.wait_for(entered.wait(), timeout=1)
            self.assertEqual(batch.progress, bt.FileDownloadProgress("saving", 2, 2, 1))
            resume.set()
            with self.assertRaises(RuntimeError) as caught:
                await task
        self.assertIs(caught.exception, failure)
        self.assertEqual(batch.progress, bt.FileDownloadProgress("uncertain", 2, 2, 1))
        self.assertEqual(idle, bt.FileDownloadProgress("idle", 2, 0, 0))
        self.assertEqual(batch._plan, ())

    async def test_checking_rejected_and_complete_preserve_the_original_count(self):
        batch = self.plan()
        def reject(_):
            self.assertEqual(batch.progress, bt.FileDownloadProgress("checking", 2, 0, 0))
            raise ValueError("Synthetic preflight rejection")
        with patch("batoon.file_download_batch._checked_download_target", reject):
            with self.assertRaises(ValueError):
                await batch.save()
        self.assertEqual(batch.progress, bt.FileDownloadProgress("rejected", 2, 0, 0))
        async def download(_bot, file_id, target, *, max_size):
            return target
        good = self.plan()
        with patch.object(bt.Bot, "download_file", download):
            self.assertEqual(len(await good.save()), 2)
        self.assertEqual(good.progress, bt.FileDownloadProgress("complete", 2, 2, 2))


class RateGatePreview(unittest.IsolatedAsyncioTestCase):
    async def test_reported_lanes_match_writer_without_mutating_clock_or_budgets(self):
        self.enterContext(block_external_network())
        def unexpected(request):
            self.fail("Local rate gate cannot send")
        http = httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        ns = 10**9
        for platform in ("bale", "telegram"):
            bot = bt.Bot("SYNTHETIC_RATE_TOKEN", platform=platform, http_client=http)
            gate = bt.MessageRateGate(max_events=1, window_seconds=2)
            actor = {"id": 6, "first_name": "Test", "is_bot": False}
            message = {"message_id": 2, "chat": {"id": -8, "type": "group"}, "date": 3}
            events = [{"message": {**message, "from": actor}}, {"edited_message": {**message, "from": actor}},
                      {"callback_query": {"id": "click", "message": message.copy(), "from": actor, "data": "go"}}]
            updates = [bt.Update.from_dict(bot, {"update_id": i + 1, **event}) for i, event in enumerate(events)]
            now = 0
            with patch("batoon.message_rate_gate.monotonic_ns", side_effect=lambda: now) as clock:
                invalid = bt.Update.from_dict(bot, {"update_id": 20, "message": {
                    **message, "sender_chat": {"id": -9, "type": "group"}, "from": actor,
                }})
                self.assertEqual(gate.inspect_update(invalid).status, "no_current_actor")
                self.assertEqual(gate.admit_update(invalid).status, "no_current_actor")
                clock.assert_not_called()
                for update in updates:
                    self.assertEqual(gate.inspect_update(update).status, "permitted")
                self.assertEqual(gate._events, {})
                self.assertIsNone(gate._watermark)
                self.assertEqual(gate.admit_update(updates[0]).status, "permitted")
                now = ns // 2
                for update in updates:
                    self.assertEqual(gate.inspect_update(update), gate.inspect(chat_id=-8, user_id=6))
                    self.assertEqual(gate.inspect_update(update).retry_after_seconds, 2)
                self.assertEqual(gate._watermark, 0)
                now = 2 * ns
                self.assertEqual(gate.inspect_update(updates[1]).status, "permitted")
                self.assertEqual(list(gate._events[(-8, 6)]), [0])
                self.assertEqual(gate.admit_update(updates[2]).status, "permitted")
