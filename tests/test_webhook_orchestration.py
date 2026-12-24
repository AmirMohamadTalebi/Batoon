"""Deferred offline prototype: caller-owned webhook receipt orchestration."""
import asyncio
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt


def event(update_id=17, text="synthetic"):
    return {"update_id": update_id, "message": {
        "message_id": update_id, "chat": {"id": 82}, "text": text,
    }}


async def wait(event):
    await asyncio.wait_for(event.wait(), timeout=2)


class WebhookOrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "synthetic-receipts.sqlite3"
        self.store = bt.SQLiteWebhookReceiptStore(self.path, project_key="synthetic")
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    async def dispatch(self, payload):
        return await self.app.dispatch_with_receipt(payload, receipts=self.store)

    async def test_existing_receipt_ops_preserve_nonvirtual_handle_validation(self):
        class LegacyStore(bt.SQLiteWebhookReceiptStore):
            def _validate_handle(self, *args, **kwargs):
                raise AssertionError("A new private name must not override legacy handle validation.")
        store = LegacyStore(self.path, project_key="legacy")
        claimed = await store.claim(19)
        self.assertIsNotNone(claimed.handle)
        await store.complete(claimed.handle)
        self.assertEqual(await store.status(19), "completed")

    async def test_preflight_invalid_payload_or_store_never_creates_receipt(self):
        handler = AsyncMock()
        self.app.on_message(handler)
        cyclic = event()
        cyclic["future"] = cyclic
        deep = {}
        for _ in range(32):
            deep = {"nested": deep}
        for payload in (
            {}, {"update_id": 17, "edited_message": {}},
            {**event(), "future": float("inf")},
            {**event(), "future": "PRIVATE-MARKER\ud800"},
            {**event(), "future": object()},
            {**event(), "future": {7: "PRIVATE-MARKER"}},
            {**event(), "future": [None] * 16_384},
            {**event(), "future": "ش" * (1024 * 1024)},
            {**event(), "future": 1 << 16_384},
            {**event(), "future": deep},
            cyclic,
        ):
            with self.assertRaises((TypeError, ValueError)) as caught:
                await self.dispatch(payload)
            self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertFalse(self.path.exists())
        class CustomStore(bt.SQLiteWebhookReceiptStore):
            async def claim(self, update_id):
                raise AssertionError("custom store must not be used")
        custom = CustomStore(self.path, project_key="synthetic")
        with self.assertRaises(TypeError):
            await self.app.dispatch_with_receipt(event(), receipts=custom)
        self.assertFalse(self.path.exists())
        handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_new_and_duplicate_statuses_never_repeat_handler(self):
        seen = []

        @self.app.on_message
        async def handler(message):
            seen.append((message.update_id, message.text))
            if message.text == "fail":
                raise RuntimeError("synthetic original failure")

        self.assertEqual(await self.dispatch(event()), "dispatched")
        self.assertEqual(await self.store.status(17), "completed")
        # A duplicate ID isn't a comparison of the incoming body.
        self.assertEqual(await self.dispatch(event(text="changed body")), "completed")
        with self.assertRaisesRegex(RuntimeError, "synthetic original failure"):
            await self.dispatch(event(18, "fail"))
        self.assertEqual(await self.store.status(18), "uncertain")
        self.assertEqual(await self.dispatch(event(18, "now successful")), "uncertain")
        self.assertEqual((await self.store.claim(19)).outcome, "claimed")
        self.assertEqual(await self.dispatch(event(19)), "processing")
        self.assertEqual(await self.dispatch({"update_id": 20, "future": {"data": True}}), "dispatched")
        self.assertEqual(await self.store.status(20), "completed")
        self.assertEqual(seen, [(17, "synthetic"), (18, "fail")])
        self.assertEqual(self.bot.mock_calls, [])

    async def test_claimed_payload_is_detached_before_awaiting_claim(self):
        original_claim = bt.SQLiteWebhookReceiptStore.claim
        entered, release = asyncio.Event(), asyncio.Event()
        seen = []
        payload = event()
        payload["message"]["nested"] = {"items": ["original"]}

        async def delayed_claim(store, update_id):
            entered.set()
            await release.wait()
            return await original_claim(store, update_id)

        @self.app.on_message
        async def handler(message):
            seen.append((message.update_id, message.text, message.raw["nested"]["items"][:]))

        with patch.object(bt.SQLiteWebhookReceiptStore, "claim", new=delayed_claim):
            task = asyncio.create_task(self.dispatch(payload))
            try:
                await wait(entered)
                payload["update_id"] = 99
                payload["message"]["message_id"] = 99
                payload["message"]["text"] = "mutated"
                payload["message"]["nested"]["items"][0] = "mutated"
                release.set()
                self.assertEqual(await asyncio.wait_for(task, timeout=2), "dispatched")
            finally:
                release.set()
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(seen, [(17, "synthetic", ["original"])])
        self.assertEqual(await self.store.status(17), "completed")
        self.assertIsNone(await self.store.status(99))
        self.assertEqual(self.bot.mock_calls, [])

    async def test_concurrent_duplicate_skips_inflight_dispatch(self):
        entered, release = asyncio.Event(), asyncio.Event()
        seen = []

        @self.app.on_message
        async def handler(message):
            seen.append(message.update_id)
            entered.set()
            await release.wait()

        first = asyncio.create_task(self.dispatch(event()))
        try:
            await wait(entered)
            self.assertEqual(await asyncio.wait_for(self.dispatch(event()), timeout=2), "processing")
            self.assertEqual(seen, [17])
            release.set()
            self.assertEqual(await asyncio.wait_for(first, timeout=2), "dispatched")
            self.assertEqual(await self.dispatch(event()), "completed")
        finally:
            release.set()
            if not first.done():
                first.cancel()
            await asyncio.gather(first, return_exceptions=True)

    async def test_uncertain_mark_failure_preserves_handler_error_and_no_completion(self):
        original = LookupError("original synthetic error")
        handler = AsyncMock(side_effect=original)
        self.app.on_message(handler)
        with patch.object(bt.SQLiteWebhookReceiptStore, "mark_uncertain",
                          new=AsyncMock(side_effect=RuntimeError("PRIVATE-MARKER"))) as mark:
            with patch.object(bt.SQLiteWebhookReceiptStore, "complete", new=AsyncMock()) as complete:
                with self.assertRaises(LookupError) as caught:
                    await self.dispatch(event())
                self.assertIs(caught.exception, original)
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(caught.exception.__notes__, ["Could not mark the webhook receipt uncertain."])
                self.assertNotIn("PRIVATE-MARKER", repr(caught.exception))
                mark.assert_awaited_once()
                complete.assert_not_called()
        self.assertEqual(await self.store.status(17), "processing")
        self.assertEqual(await self.dispatch(event()), "processing")
        handler.assert_awaited_once()

    async def test_completion_failure_never_reports_success_or_rewrites_terminal_state(self):
        original_complete = bt.SQLiteWebhookReceiptStore.complete
        handler = AsyncMock()
        self.app.on_message(handler)
        for update_id, committed in ((17, False), (18, True)):
            error = RuntimeError("synthetic ambiguous completion")

            async def ambiguous(store, handle):
                if committed:
                    await original_complete(store, handle)
                raise error

            with patch.object(bt.SQLiteWebhookReceiptStore, "complete", new=ambiguous):
                with patch.object(bt.SQLiteWebhookReceiptStore, "mark_uncertain", new=AsyncMock()) as mark:
                    with self.assertRaises(RuntimeError) as caught:
                        await self.dispatch(event(update_id))
                    self.assertIs(caught.exception, error)
                    mark.assert_not_called()
            self.assertEqual(await self.store.status(update_id), "completed" if committed else "processing")
            self.assertEqual(await self.dispatch(event(update_id)), "completed" if committed else "processing")
        self.assertEqual(handler.await_count, 2)

    async def test_cancellation_after_claim_dispatch_or_completion_never_retries(self):
        claim = bt.SQLiteWebhookReceiptStore.claim
        complete = bt.SQLiteWebhookReceiptStore.complete
        # Simulate each database operation having committed before the host
        # receives its result, alongside cancellation within the handler.
        for update_id, phase in ((17, "claim"), (18, "handler"), (19, "complete")):
            entered = asyncio.Event()
            seen = []

            async def delayed_claim(store, uid):
                result = await claim(store, uid)
                if phase == "claim":
                    entered.set()
                    await asyncio.Event().wait()
                return result

            async def delayed_complete(store, handle):
                await complete(store, handle)
                if phase == "complete":
                    entered.set()
                    await asyncio.Event().wait()

            @self.app.on_message
            async def handler(message):
                seen.append(message.update_id)
                if phase == "handler":
                    entered.set()
                    await asyncio.Event().wait()

            with patch.object(bt.SQLiteWebhookReceiptStore, "claim", new=delayed_claim):
                with patch.object(bt.SQLiteWebhookReceiptStore, "complete", new=delayed_complete):
                    with patch.object(bt.SQLiteWebhookReceiptStore, "mark_uncertain", new=AsyncMock()) as mark:
                        task = asyncio.create_task(self.dispatch(event(update_id)))
                        try:
                            await wait(entered)
                            task.cancel()
                            with self.assertRaises(asyncio.CancelledError):
                                await asyncio.wait_for(task, timeout=2)
                            mark.assert_not_called()
                        finally:
                            if not task.done():
                                task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
            expected = "completed" if phase == "complete" else "processing"
            self.assertEqual(await self.store.status(update_id), expected)
            self.assertEqual(await self.dispatch(event(update_id)), expected)
            self.assertEqual(seen, [] if phase == "claim" else [update_id])

    async def test_cancellation_during_uncertainty_mark_propagates_even_if_commit_occurred(self):
        original_mark = bt.SQLiteWebhookReceiptStore.mark_uncertain
        entered = asyncio.Event()
        handler = AsyncMock(side_effect=RuntimeError("synthetic original"))
        self.app.on_message(handler)

        async def delayed_mark(store, handle):
            await original_mark(store, handle)
            entered.set()
            await asyncio.Event().wait()

        with patch.object(bt.SQLiteWebhookReceiptStore, "mark_uncertain", new=delayed_mark):
            task = asyncio.create_task(self.dispatch(event()))
            try:
                await wait(entered)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, timeout=2)
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(await self.store.status(17), "uncertain")
        self.assertEqual(await self.dispatch(event()), "uncertain")
        handler.assert_awaited_once()

    async def test_inconsistent_claim_handle_fails_closed_before_dispatch(self):
        handle = (await self.store.claim(88)).handle
        other = bt.SQLiteWebhookReceiptStore(self.path, project_key="other-project")
        foreign = (await other.claim(17)).handle
        handler = AsyncMock()
        self.app.on_message(handler)
        cases = (
            (bt.WebhookClaim("claimed"), RuntimeError),
            (bt.WebhookClaim("completed", handle), RuntimeError),
            (bt.WebhookClaim("PRIVATE-MARKER"), RuntimeError),
            (bt.WebhookClaim(True), RuntimeError),
            (object(), RuntimeError),
            (bt.WebhookClaim("claimed", foreign), ValueError),
            (bt.WebhookClaim("claimed", handle), ValueError),
            (bt.WebhookClaim("claimed", replace(handle, _key=b"\x11", _owner=b"PRIVATE-MARKER")), ValueError),
        )
        for result, error in cases:
            with patch.object(bt.SQLiteWebhookReceiptStore, "claim", new=AsyncMock(return_value=result)):
                with self.assertRaises(error) as caught:
                    await self.dispatch(event())
                self.assertNotIn("PRIVATE-MARKER", str(caught.exception))
        handler.assert_not_called()
        self.assertIsNone(await self.store.status(17))
        self.assertEqual(await self.store.status(88), "processing")
        self.assertEqual(await other.status(17), "processing")

    async def test_username_routing_and_large_supported_integer_remain_ordinary(self):
        handler = AsyncMock()
        self.app.command("help")(handler)
        update_id = 2**80 + 17
        payload = event(update_id, "/help@MyBot")
        self.assertEqual(await self.app.dispatch_with_receipt(
            payload, receipts=self.store, username="mybot",
        ), "dispatched")
        handler.assert_awaited_once()
        self.assertEqual(handler.await_args.args[0].update_id, update_id)
        self.assertEqual(await self.store.status(update_id), "completed")
        self.assertEqual(self.bot.mock_calls, [])

    async def test_invalid_explicit_username_does_not_consume_receipt(self):
        command, fallback = AsyncMock(), AsyncMock()
        self.app.command("help")(command)
        self.app.on_message(fallback)
        payload = event(17, "/help@MyBot")
        for username, error in (("@PRIVATE", ValueError), ("", ValueError), ("my bot", ValueError),
                                ("bad\ud800", ValueError), (123, TypeError)):
            with self.assertRaises(error) as caught:
                await self.app.dispatch_with_receipt(payload, receipts=self.store, username=username)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertFalse(self.path.exists())
        command.assert_not_called()
        fallback.assert_not_called()
        self.assertEqual(await self.app.dispatch_with_receipt(payload, receipts=self.store, username="mybot"), "dispatched")
        self.assertEqual(await self.store.status(17), "completed")
        command.assert_awaited_once()
        fallback.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
